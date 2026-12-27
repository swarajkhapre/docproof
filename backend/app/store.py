"""SQLite persistence: documents, chunks with vectors, eval cases, eval runs and query traces."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

import numpy as np

from .search import Chunk, Index
from .text import Piece

_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, bytes INTEGER NOT NULL, added REAL NOT NULL,
  status TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL DEFAULT 0, error TEXT
);
CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  heading TEXT NOT NULL, page INTEGER, text TEXT NOT NULL, vector BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_doc ON chunks(doc_id);
CREATE TABLE IF NOT EXISTS cases (id INTEGER PRIMARY KEY, added REAL NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY, started REAL NOT NULL, finished REAL, status TEXT NOT NULL,
  suite TEXT NOT NULL, config TEXT NOT NULL, metrics TEXT NOT NULL DEFAULT '{}', items TEXT NOT NULL DEFAULT '[]',
  error TEXT
);
CREATE TABLE IF NOT EXISTS traces (
  id INTEGER PRIMARY KEY, at REAL NOT NULL, tool TEXT NOT NULL,
  route_ms REAL NOT NULL, search_ms REAL, first_token_ms REAL, total_ms REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)
            # Work that was in flight when the process stopped can't be resumed.
            self._db.execute("UPDATE runs SET status='interrupted', finished=? WHERE status='running'", (time.time(),))
            self._db.execute("DELETE FROM documents WHERE status='indexing'")

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _all(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _run(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self._lock, self._db:
            return self._db.execute(sql, args)

    # ---- documents --------------------------------------------------------- #

    def add_document(self, name: str, size: int, total: int) -> int:
        """Raises sqlite3.IntegrityError when the name is taken."""
        return self._run(
            "INSERT INTO documents (name, bytes, added, status, total) VALUES (?,?,?,'indexing',?)",
            (name, size, time.time(), total),
        ).lastrowid

    def add_chunks(self, doc_id: int, pieces: list[Piece], vectors: np.ndarray) -> None:
        with self._lock, self._db:
            self._db.executemany(
                "INSERT INTO chunks (doc_id, heading, page, text, vector) VALUES (?,?,?,?,?)",
                [
                    (doc_id, p.heading, p.page, p.text, v.astype(np.float32).tobytes())
                    for p, v in zip(pieces, vectors, strict=True)
                ],
            )
            self._db.execute("UPDATE documents SET done = done + ? WHERE id=?", (len(pieces), doc_id))

    def finish_document(self, doc_id: int, error: str | None = None) -> None:
        with self._lock, self._db:
            if error:
                self._db.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
            self._db.execute(
                "UPDATE documents SET status=?, error=? WHERE id=?", ("failed" if error else "ready", error, doc_id)
            )

    def delete_document(self, doc_id: int) -> bool:
        return self._run("DELETE FROM documents WHERE id=?", (doc_id,)).rowcount > 0

    def documents(self) -> list[dict]:
        return [dict(r) for r in self._all("SELECT * FROM documents ORDER BY name COLLATE NOCASE")]

    def build_index(self) -> Index:
        rows = self._all(
            "SELECT c.*, d.name FROM chunks c JOIN documents d ON d.id=c.doc_id WHERE d.status='ready' ORDER BY c.id"
        )
        chunks = [Chunk(r["id"], r["doc_id"], r["name"], r["heading"], r["page"], r["text"]) for r in rows]
        vectors = (
            np.stack([np.frombuffer(r["vector"], dtype=np.float32) for r in rows])
            if rows else np.zeros((0, 0), dtype=np.float32)
        )
        return Index(chunks, vectors)

    # ---- eval cases -------------------------------------------------------- #

    def cases(self) -> list[dict]:
        return [{**json.loads(r["body"]), "id": f"user-{r['id']}"} for r in self._all("SELECT * FROM cases ORDER BY id")]

    def add_case(self, body: dict) -> str:
        return f"user-{self._run('INSERT INTO cases (added, body) VALUES (?,?)', (time.time(), json.dumps(body))).lastrowid}"

    def delete_case(self, case_id: int) -> bool:
        return self._run("DELETE FROM cases WHERE id=?", (case_id,)).rowcount > 0

    # ---- eval runs --------------------------------------------------------- #

    def start_run(self, suite: str, config: dict) -> int:
        return self._run(
            "INSERT INTO runs (started, status, suite, config) VALUES (?,'running',?,?)",
            (time.time(), suite, json.dumps(config)),
        ).lastrowid

    def save_run(self, run_id: int, metrics: dict, items: list[dict]) -> None:
        self._run("UPDATE runs SET metrics=?, items=? WHERE id=?", (json.dumps(metrics), json.dumps(items), run_id))

    def finish_run(self, run_id: int, status: str, error: str | None = None) -> None:
        self._run("UPDATE runs SET status=?, finished=?, error=? WHERE id=?", (status, time.time(), error, run_id))

    def runs(self, limit: int = 50) -> list[dict]:
        rows = self._all(
            "SELECT id, started, finished, status, suite, config, metrics, error FROM runs ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [self._run_row(r) for r in rows]

    def run(self, run_id: int) -> dict | None:
        rows = self._all("SELECT * FROM runs WHERE id=?", (run_id,))
        return self._run_row(rows[0]) if rows else None

    @staticmethod
    def _run_row(row: sqlite3.Row) -> dict:
        data = dict(row)
        for key in ("config", "metrics", "items"):
            if key in data:
                data[key] = json.loads(data[key])
        return data

    # ---- traces and small cached values ------------------------------------ #

    def add_trace(self, tool: str, route_ms: float, search_ms: float | None,
                  first_token_ms: float | None, total_ms: float) -> None:
        self._run(
            "INSERT INTO traces (at, tool, route_ms, search_ms, first_token_ms, total_ms) VALUES (?,?,?,?,?,?)",
            (time.time(), tool, route_ms, search_ms, first_token_ms, total_ms),
        )

    def traces(self, limit: int = 200) -> list[dict]:
        return [dict(r) for r in self._all("SELECT * FROM traces ORDER BY id DESC LIMIT ?", (limit,))]

    def get(self, key: str) -> dict | None:
        rows = self._all("SELECT value FROM kv WHERE key=?", (key,))
        return json.loads(rows[0]["value"]) if rows else None

    def put(self, key: str, value: dict) -> None:
        self._run("INSERT OR REPLACE INTO kv (key, value) VALUES (?,?)", (key, json.dumps(value)))
