"""Small async client for the Ollama HTTP API."""

from __future__ import annotations

import json
from collections import OrderedDict
from collections.abc import AsyncIterator

import httpx
import numpy as np

from .config import Settings
from .search import normalise


class OllamaError(RuntimeError):
    """Ollama failed. The message is safe to show to the user."""


class Ollama:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.s = settings
        # Reads are slow on CPU: the first token can take a while after a cold start.
        self.http = httpx.AsyncClient(
            base_url=settings.ollama_url, timeout=httpx.Timeout(300, connect=5), transport=transport
        )
        self._query_cache: OrderedDict[str, np.ndarray] = OrderedDict()

    async def close(self) -> None:
        await self.http.aclose()

    # ---- helpers ----------------------------------------------------------- #

    def _options(self, **extra) -> dict:
        # Some models ship with a presence penalty, which works against quoting the passages.
        options = {"num_ctx": self.s.num_ctx, "temperature": 0, "seed": 7, "presence_penalty": 0, **extra}
        if self.s.num_gpu is not None:
            options["num_gpu"] = self.s.num_gpu
        return options

    @staticmethod
    def _explain(status: int, body: str, model: str) -> OllamaError:
        try:
            detail = json.loads(body).get("error", body)
        except (ValueError, AttributeError):
            detail = body
        if status == 404:
            return OllamaError(f"The model {model} isn't installed. Run: ollama pull {model}")
        return OllamaError(f"Ollama returned an error: {str(detail)[:200]}")

    def _unreachable(self) -> OllamaError:
        return OllamaError(f"Can't reach Ollama at {self.s.ollama_url}. Check that it's running.")

    async def _post(self, path: str, payload: dict) -> dict:
        try:
            response = await self.http.post(path, json=payload)
        except httpx.TimeoutException as exc:
            raise OllamaError("Ollama took too long to respond. The machine may be out of memory.") from exc
        except httpx.HTTPError as exc:
            raise self._unreachable() from exc
        if response.status_code != 200:
            raise self._explain(response.status_code, response.text, payload["model"])
        return response.json()

    # ---- API --------------------------------------------------------------- #

    async def models(self) -> list[str]:
        try:
            response = await self.http.get("/api/tags", timeout=5)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise self._unreachable() from exc
        return [m["name"] for m in response.json().get("models", [])]

    async def _embed(self, inputs: list[str]) -> np.ndarray:
        options = {} if self.s.num_gpu is None else {"num_gpu": self.s.num_gpu}
        data = await self._post(
            "/api/embed",
            {"model": self.s.embed_model, "input": inputs, "keep_alive": self.s.keep_alive, "options": options},
        )
        return normalise(np.array(data["embeddings"], dtype=np.float32))

    async def embed_documents(self, texts: list[str]) -> np.ndarray:
        """Batched. nomic-embed-text is trained with these task prefixes."""
        batches = [
            await self._embed([f"search_document: {t}" for t in texts[i : i + 16]])
            for i in range(0, len(texts), 16)
        ]
        return np.concatenate(batches)

    async def embed_query(self, text: str) -> np.ndarray:
        if text in self._query_cache:
            self._query_cache.move_to_end(text)
            return self._query_cache[text]
        vector = (await self._embed([f"search_query: {text}"]))[0]
        self._query_cache[text] = vector
        if len(self._query_cache) > 512:
            self._query_cache.popitem(last=False)
        return vector

    async def embed_queries(self, texts: list[str]) -> np.ndarray:
        return await self._embed([f"search_query: {t}" for t in texts])

    async def stream(self, messages: list[dict]) -> AsyncIterator[str]:
        payload = {
            "model": self.s.chat_model, "messages": messages, "stream": True, "think": False,
            "keep_alive": self.s.keep_alive, "options": self._options(num_predict=self.s.max_tokens),
        }
        try:
            async with self.http.stream("POST", "/api/chat", json=payload) as response:
                if response.status_code != 200:
                    body = (await response.aread()).decode(errors="replace")
                    raise self._explain(response.status_code, body, self.s.chat_model)
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    part = json.loads(line)
                    if part.get("error"):
                        raise OllamaError(f"Ollama returned an error: {part['error'][:200]}")
                    if token := part.get("message", {}).get("content"):
                        yield token
        except httpx.TimeoutException as exc:
            raise OllamaError("Ollama took too long to respond. The machine may be out of memory.") from exc
        except httpx.HTTPError as exc:
            raise self._unreachable() from exc

    async def structured(self, prompt: str, schema: dict) -> dict:
        """One judge call whose output is constrained to a JSON schema."""
        data = await self._post(
            "/api/chat",
            {
                "model": self.s.judge_model, "messages": [{"role": "user", "content": prompt}],
                "format": schema, "stream": False, "think": False,
                "keep_alive": self.s.keep_alive, "options": self._options(num_predict=300),
            },
        )
        try:
            return json.loads(data["message"]["content"])
        except ValueError as exc:
            raise OllamaError("The judge model returned invalid JSON.") from exc

    async def unload(self, model: str) -> None:
        """Free a model's memory now, so the next one doesn't push the computer into swapping."""
        await self._post("/api/generate", {"model": model, "keep_alive": 0})

    async def tool_call(self, question: str, tools: list[dict], system: str) -> tuple[str, dict] | None:
        data = await self._post(
            "/api/chat",
            {
                "model": self.s.chat_model, "tools": tools, "stream": False, "think": False,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": question}],
                "keep_alive": self.s.keep_alive, "options": self._options(num_predict=80),
            },
        )
        calls = data["message"].get("tool_calls") or []
        if not calls:
            return None
        fn = calls[0]["function"]
        return fn["name"], fn.get("arguments") or {}
