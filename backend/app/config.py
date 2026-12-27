"""Settings, all read from environment variables so Docker and local runs match."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw else default


def _opt_int(name: str) -> int | None:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw else None


def _str(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default


@dataclass(frozen=True)
class Settings:
    ollama_url: str = field(default_factory=lambda: _str("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"))
    chat_model: str = field(default_factory=lambda: _str("CHAT_MODEL", "llama3.2"))
    # The judge scores faithfulness. A different, stronger model is better when you can afford it.
    judge_model: str = field(default_factory=lambda: _str("JUDGE_MODEL", "") or _str("CHAT_MODEL", "llama3.2"))
    embed_model: str = field(default_factory=lambda: _str("EMBED_MODEL", "nomic-embed-text"))
    # Unset: Ollama decides. 0: force CPU, which can beat a weak integrated GPU.
    num_gpu: int | None = field(default_factory=lambda: _opt_int("OLLAMA_NUM_GPU"))
    num_ctx: int = field(default_factory=lambda: _int("NUM_CTX", 4096))
    max_tokens: int = field(default_factory=lambda: _int("MAX_TOKENS", 220))
    keep_alive: str = field(default_factory=lambda: _str("KEEP_ALIVE", "30m"))

    router: str = field(default_factory=lambda: _str("ROUTER", "semantic"))  # semantic | llm
    top_k: int = field(default_factory=lambda: _int("TOP_K", 4))
    candidates: int = field(default_factory=lambda: _int("CANDIDATES", 20))
    chunk_chars: int = field(default_factory=lambda: _int("CHUNK_CHARS", 800))
    max_upload_mb: int = field(default_factory=lambda: _int("MAX_UPLOAD_MB", 25))

    data_dir: Path = field(default_factory=lambda: Path(_str("DATA_DIR", str(ROOT.parent / "storage"))))
    web_dir: Path = field(default_factory=lambda: Path(_str("WEB_DIR", str(ROOT.parent / "web" / "dist"))))
    seed_dir: Path = ROOT / "data"
    allowed_hosts: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            h.strip() for h in _str("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()
        )
    )
