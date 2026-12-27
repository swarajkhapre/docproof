import hashlib
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings  # noqa: E402
from app.ollama import Ollama, OllamaError  # noqa: E402
from app.search import normalise  # noqa: E402
from app.text import tokenize  # noqa: E402


class FakeOllama(Ollama):
    """Hashes words into vectors and quotes the first passage, so tests need no model."""

    down = False

    async def models(self):
        if self.down:
            raise self._unreachable()
        return ["llama3.2:latest", "nomic-embed-text:latest"]

    async def _embed(self, inputs):
        if self.down:
            raise self._unreachable()
        out = np.zeros((len(inputs), 256), dtype=np.float32)
        for row, text in zip(out, inputs):
            for token in tokenize(text.split(": ", 1)[1]):
                row[int(hashlib.md5(token.encode()).hexdigest(), 16) % 256] += 1
        return normalise(out)

    async def stream(self, messages):
        if self.down:
            raise OllamaError("Ollama is down")
        prompt = messages[-1]["content"]
        body = prompt.split("\n")[3] if prompt.startswith("Passages:") else "A summary."
        for word in body.split(" "):
            yield word + " "

    async def structured(self, prompt, schema):
        return {"sentence": "A quote.", "true": "yes"}

    async def unload(self, model):
        self.unloaded = [*getattr(self, "unloaded", []), model]

    async def tool_call(self, question, tools, system):
        return "search_documents", {"query": question}


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path, web_dir=tmp_path / "none", allowed_hosts=("testserver",))


@pytest.fixture
def fake(settings):
    return FakeOllama(settings)
