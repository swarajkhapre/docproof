"""HTTP API and static file server."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import PurePath
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import Settings
from .evals import EvalRunner, percentile
from .ollama import Ollama, OllamaError
from .rag import Pipeline
from .store import Store
from .text import ParseError, Piece, parse
from .tools import Router

log = logging.getLogger("docproof")


class AskBody(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    previous: str | None = Field(default=None, max_length=1000)


class RunBody(BaseModel):
    suite: Literal["fast", "standard", "full"] = "standard"
    router: Literal["semantic", "llm"] | None = None


class CaseBody(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    relevant: list[tuple[str, str]] = Field(min_length=1, max_length=10)
    facts: list[str] = Field(default_factory=list, max_length=10)


def create_app(settings: Settings | None = None, ollama: Ollama | None = None) -> FastAPI:
    s = settings or Settings()
    store = Store(s.data_dir / "docproof.db")
    client = ollama or Ollama(s)
    router = Router(s, client)
    pipeline = Pipeline(s, store, client, router)
    runner = EvalRunner(s, store, client, router, pipeline)
    index_lock = asyncio.Lock()
    tasks: set[asyncio.Task] = set()

    def spawn(coroutine) -> None:
        task = asyncio.create_task(coroutine)
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    def index_problem() -> str | None:
        """Vectors from different embedding models can't be compared, so refuse to mix them."""
        used = (store.get("embed_model") or {}).get("name", s.embed_model)
        if used == s.embed_model or not store.documents():
            return None
        return (f"Your documents were indexed with {used}, but EMBED_MODEL is now {s.embed_model}. "
                "Change it back, or delete the documents and add them again.")

    async def warm() -> None:
        try:
            await router.warm()
        except OllamaError as exc:
            log.warning("Router not warmed yet: %s", exc)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        spawn(warm())
        yield
        runner.cancel()
        for task in list(tasks):
            task.cancel()
        await asyncio.gather(*tasks, runner.wait(), return_exceptions=True)
        await client.close()
        store.close()

    app = FastAPI(title="DocProof", version="1.0.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(s.allowed_hosts))

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Another website open in the same browser must not be able to change this library.
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin:
            if urlsplit(origin).netloc != request.headers.get("host"):
                return JSONResponse({"detail": "Cross-site request blocked."}, 403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(OllamaError)
    async def ollama_failed(_: Request, exc: OllamaError):
        return JSONResponse({"detail": str(exc)}, 503)

    # ---- status ------------------------------------------------------------ #

    @app.get("/api/health")
    async def health():
        return {"ok": True}

    @app.get("/api/status")
    async def status():
        wanted = list(dict.fromkeys([s.chat_model, s.embed_model, s.judge_model]))
        problem = None
        try:
            have = await client.models()
            missing = [m for m in wanted if (m if ":" in m else f"{m}:latest") not in have]
            if missing:
                problem = "Missing models. Run: " + " ; ".join(f"ollama pull {m}" for m in missing)
        except OllamaError as exc:
            problem = str(exc)
        problem = problem or index_problem()
        return {
            "ready": problem is None, "problem": problem, "chat_model": s.chat_model, "judge_model": s.judge_model,
            "embed_model": s.embed_model, "router": s.router, "top_k": s.top_k, "chunks": len(pipeline.index.chunks),
        }

    @app.get("/api/usage")
    async def usage():
        traces = store.traces()
        searched = [t for t in traces if t["search_ms"] is not None]
        first = [t["first_token_ms"] for t in traces if t["first_token_ms"] is not None]
        return {
            "questions": len(traces),
            "search_ms_p50": percentile([t["search_ms"] for t in searched], 50),
            "first_token_ms_p50": percentile(first, 50),
            "first_token_ms_p95": percentile(first, 95),
        }

    # ---- documents --------------------------------------------------------- #

    async def index_document(doc_id: int, name: str, pieces: list[Piece]) -> None:
        title = name.rsplit(".", 1)[0]
        async with index_lock:
            try:
                for i in range(0, len(pieces), 16):
                    batch = pieces[i : i + 16]
                    vectors = await client.embed_documents([f"{title} {p.heading}\n{p.text}" for p in batch])
                    store.add_chunks(doc_id, batch, vectors)
                store.finish_document(doc_id)
                pipeline.refresh()
            except OllamaError as exc:
                store.finish_document(doc_id, str(exc))
            except sqlite3.IntegrityError:
                log.info("Document %s was deleted while indexing", doc_id)
            except Exception:
                log.exception("Indexing failed for document %s", doc_id)
                store.finish_document(doc_id, "Indexing failed. See the server log for details.")

    async def ingest(name: str, data: bytes) -> dict:
        if problem := index_problem():
            raise HTTPException(409, problem)
        store.put("embed_model", {"name": s.embed_model})
        try:
            pieces = await asyncio.to_thread(parse, name, data, s.chunk_chars)
        except ParseError as exc:
            raise HTTPException(422, str(exc)) from exc
        try:
            doc_id = store.add_document(name, len(data), len(pieces))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, f"{name} is already in the library. Delete it first to replace it.") from exc
        spawn(index_document(doc_id, name, pieces))
        return {"id": doc_id, "name": name, "chunks": len(pieces)}

    @app.get("/api/documents")
    async def documents():
        return store.documents()

    @app.post("/api/documents", status_code=202)
    async def upload(file: UploadFile):
        name = PurePath((file.filename or "").replace("\\", "/")).name.strip()[:150]
        if not name:
            raise HTTPException(422, "The file has no name.")
        limit = s.max_upload_mb * 1024 * 1024
        data = await file.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(413, f"{name} is larger than the {s.max_upload_mb} MB limit.")
        return await ingest(name, data)

    @app.post("/api/documents/samples", status_code=202)
    async def samples():
        have = {d["name"] for d in store.documents()}
        paths = [p for p in sorted((s.seed_dir / "samples").glob("*.md")) if p.name not in have]
        return [await ingest(p.name, p.read_bytes()) for p in paths]

    @app.delete("/api/documents/{doc_id}", status_code=204)
    async def delete(doc_id: int):
        if not store.delete_document(doc_id):
            raise HTTPException(404, "That document no longer exists.")
        pipeline.refresh()

    # ---- ask --------------------------------------------------------------- #

    @app.post("/api/ask")
    async def ask(body: AskBody):
        async def events() -> AsyncIterator[str]:
            try:
                if problem := index_problem():
                    raise OllamaError(problem)
                async for event in pipeline.ask(body.question.strip(), body.previous):
                    yield json.dumps(event) + "\n"
            except OllamaError as exc:
                yield json.dumps({"type": "error", "message": str(exc)}) + "\n"
            except Exception:
                log.exception("Question failed")
                yield json.dumps({"type": "error", "message": "Something went wrong. See the server log for details."}) + "\n"

        return StreamingResponse(
            events(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
        )

    # ---- evals ------------------------------------------------------------- #

    @app.get("/api/runs")
    async def runs():
        return {"runs": store.runs(), "active": runner.progress()}

    @app.post("/api/runs", status_code=202)
    async def start_run(body: RunBody):
        if runner.busy:
            raise HTTPException(409, "An eval is already running.")
        if problem := index_problem():
            raise HTTPException(409, problem)
        if not pipeline.index.chunks:
            raise HTTPException(409, "Your library is empty. Add documents before running evals.")
        if not runner.has_cases():
            raise HTTPException(409, "No test questions match your documents. The built-in ones are about the sample "
                                     "documents, so load those in Library, or save test cases from your own answers.")
        return {"id": runner.start(body.suite, body.router or s.router)}

    @app.post("/api/runs/cancel", status_code=202)
    async def cancel_run():
        runner.cancel()
        return {"ok": True}

    @app.get("/api/runs/{run_id}")
    async def run(run_id: int):
        found = store.run(run_id)
        if not found:
            raise HTTPException(404, "That run no longer exists.")
        return found

    @app.get("/api/cases")
    async def cases():
        return store.cases()

    @app.post("/api/cases", status_code=201)
    async def add_case(body: CaseBody):
        return {"id": store.add_case({
            "question": body.question.strip(), "relevant": body.relevant, "style": "yours",
            "facts": [[f.strip()] for f in body.facts if f.strip()],
        })}

    @app.delete("/api/cases/{case_id}", status_code=204)
    async def delete_case(case_id: int):
        if not store.delete_case(case_id):
            raise HTTPException(404, "That test case no longer exists.")

    # ---- web app ----------------------------------------------------------- #

    if (s.web_dir / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=s.web_dir / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def web(path: str):
            if path.startswith("api/"):
                raise HTTPException(404, "Not found.")
            if path == "favicon.svg":
                return FileResponse(s.web_dir / "favicon.svg")
            return FileResponse(s.web_dir / "index.html", headers={"Cache-Control": "no-cache"})

    return app
