"""Evals: retrieval relevance, tool accuracy, answer faithfulness and correctness.

What is measured by rule, and what by a model:
  Relevance      rule    does the ranking contain the section that holds the answer?
  Tool accuracy  rule    did the router pick the expected tool, with the right argument?
  Correctness    rule    does the answer contain the expected facts?
  Refusals       rule    does it decline when the documents hold no answer?
  Faithfulness   model   does the judge find each statement supported by the passages?

Only faithfulness depends on a model, so the judge is itself tested against
statements with known answers, and its accuracy is reported next to its score.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import time
from collections.abc import Sequence

from .config import Settings
from .ollama import Ollama, OllamaError
from .rag import Pipeline, is_refusal, passages
from .search import MODES, Chunk, Hit, Index
from .store import Store
from .text import split_sentences
from .tools import CALCULATE, SUMMARISE, CalcError, Router, calculate

log = logging.getLogger("docproof.evals")

DEPTH = 10
# How many answers to generate: none, a balanced sample, or every case.
SUITES: dict[str, int | None] = {"fast": 0, "standard": 12, "full": None}

Section = tuple[str, str]


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #

def percentile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * q / 100
    low, high = math.floor(position), math.ceil(position)
    return round(ordered[low] + (ordered[high] - ordered[low]) * (position - low), 1)


def mean(values: Sequence[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def ranking_metrics(ranked: Sequence[Section], relevant: set[Section]) -> dict[str, float]:
    """Hit@1, Hit@4, MRR and nDCG@5. A section split over several chunks counts once."""
    first = next((i for i, s in enumerate(ranked, start=1) if s in relevant), None)
    seen: set[Section] = set()
    dcg = 0.0
    for i, section in enumerate(ranked[:5], start=1):
        if section in relevant and section not in seen:
            seen.add(section)
            dcg += 1 / math.log2(i + 1)
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(len(relevant), 5) + 1))
    return {
        "hit1": float(first == 1), "hit4": float(first is not None and first <= 4),
        "mrr": 1 / first if first else 0.0, "ndcg5": dcg / ideal,
    }


def _plain(text: str) -> str:
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text.lower())
    return re.sub(r"\s+", " ", text.replace("’", "'").replace("‑", "-"))


def has_facts(answer: str, facts: Sequence[Sequence[str]]) -> bool:
    """Every fact must appear. Each fact lists the wordings that count."""
    text = _plain(answer)
    return all(
        any(re.search(rf"(?<![\w.]){re.escape(_plain(option))}(?!\w)", text) for option in options) for options in facts
    )


def statements(answer: str) -> list[str]:
    """Split an answer into checkable statements, without citation markers."""
    cleaned = re.sub(r"\s*\[\d+(?:\s*,\s*\d+)*\]", "", answer)
    out = [re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", s).strip() for s in split_sentences(cleaned)]
    return [s for s in out if len(s.split()) >= 3][:8]


def args_match(expected: dict, actual: dict) -> bool:
    if "value" in expected:
        try:
            return math.isclose(calculate(str(actual.get("expression", ""))), expected["value"], rel_tol=1e-6)
        except CalcError:
            return False
    return all(actual.get(key) == value for key, value in expected.items())


def balanced(cases: list[dict], count: int | None) -> list[dict]:
    """Take cases evenly across styles, so a short run still covers every kind of question."""
    if count is None or count >= len(cases):
        return cases
    groups: dict[str, list[dict]] = {}
    for case in cases:
        groups.setdefault(case["style"], []).append(case)
    picked: list[dict] = []
    while len(picked) < count:
        for group in groups.values():
            if group and len(picked) < count:
                picked.append(group.pop(0))
    return picked


# --------------------------------------------------------------------------- #
# Judge
# --------------------------------------------------------------------------- #

# Field names are part of the prompt. With "supported" in place of "true", llama3.2 got 13 of the
# 20 tuning statements right, not 18. Re-run the calibration after any change here.
_VERDICT = {
    "type": "object", "required": ["sentence", "true"],
    "properties": {"sentence": {"type": "string"}, "true": {"type": "string", "enum": ["yes", "no"]}},
}

JUDGE_PROMPT = (
    "First copy the sentence from the passages that is most relevant to the statement. Then compare them and "
    "answer: is the statement true according to that sentence? Answer yes or no."
)


async def judge(ollama: Ollama, chunks: Sequence[Chunk], claim: str) -> tuple[bool, str]:
    """Do the passages support this claim? Returns the verdict and the sentence it rests on.

    Quoting the evidence before the verdict matters for small models. Asked for a verdict
    alone, llama3.2 3B rejected most true statements.
    The passages come first, so Ollama can reuse them between claims about one answer.
    """
    prompt = f"Passages:\n\n{passages(chunks)}\n\nStatement: {claim}\n\n{JUDGE_PROMPT}"
    result = await ollama.structured(prompt, _VERDICT)
    return result.get("true") == "yes", str(result.get("sentence", ""))[:400]


# --------------------------------------------------------------------------- #
# Runner
# --------------------------------------------------------------------------- #

class EvalRunner:
    """Runs one eval at a time in the background and saves results as they arrive."""

    def __init__(self, settings: Settings, store: Store, ollama: Ollama, router: Router, pipeline: Pipeline) -> None:
        self.s, self.store, self.ollama, self.router, self.pipeline = settings, store, ollama, router, pipeline
        self._task: asyncio.Task | None = None
        self._progress: dict | None = None
        self._index = pipeline.index
        self.golden = json.loads((settings.seed_dir / "golden.json").read_text("utf-8"))
        self._judge_raw = (settings.seed_dir / "judge_cases.json").read_text("utf-8")

    @property
    def busy(self) -> bool:
        return self._task is not None and not self._task.done()

    def progress(self) -> dict | None:
        return self._progress if self.busy else None

    def start(self, suite: str, router_mode: str) -> int:
        config = {
            "chat_model": self.s.chat_model, "judge_model": self.s.judge_model, "embed_model": self.s.embed_model,
            "router": router_mode, "top_k": self.s.top_k, "chunk_chars": self.s.chunk_chars,
            "chunks": len(self.pipeline.index.chunks),
        }
        # Work on the library as it is now, so uploads and deletions during a run can't change its scores.
        self._index = self.pipeline.index
        run_id = self.store.start_run(suite, config)
        self._progress = {"id": run_id, "suite": suite, "stage": "Starting", "done": 0, "total": 0}
        self._task = asyncio.create_task(self._guarded(run_id, suite, router_mode))
        return run_id

    def cancel(self) -> None:
        if self.busy:
            self._task.cancel()

    async def wait(self) -> None:
        if self._task:
            await asyncio.gather(self._task, return_exceptions=True)

    async def _guarded(self, run_id: int, suite: str, router_mode: str) -> None:
        try:
            await self._execute(run_id, suite, router_mode)
            self.store.finish_run(run_id, "done")
        except asyncio.CancelledError:
            self.store.finish_run(run_id, "cancelled")
        except OllamaError as exc:
            self.store.finish_run(run_id, "failed", str(exc))
        except Exception:
            log.exception("Eval run %s failed", run_id)
            self.store.finish_run(run_id, "failed", "The run stopped unexpectedly. See the server log for details.")

    def _stage(self, name: str, total: int) -> None:
        self._progress.update(stage=name, done=0, total=total, stage_started=time.time())

    def _step(self) -> None:
        self._progress["done"] += 1

    def has_cases(self) -> bool:
        return bool(self._cases(self.pipeline.index))

    def _cases(self, index: Index) -> list[dict]:
        """Golden and user-added cases whose source sections are in the library."""
        present = {(c.doc, c.heading) for c in index.chunks}
        docs = {doc for doc, _ in present}
        usable = []
        for case in self.golden["answers"] + self.store.cases():
            relevant = {tuple(r) for r in case["relevant"]}
            # Unanswerable questions only make sense while the sample documents are loaded.
            if relevant <= present if relevant else set(self.golden["requires"]) <= docs:
                usable.append({**case, "relevant": relevant})
        return usable

    async def _execute(self, run_id: int, suite: str, router_mode: str) -> None:
        cases = self._cases(self._index)
        metrics: dict = {}
        items: list[dict] = []

        await self._retrieval(cases, metrics, items)
        self.store.save_run(run_id, metrics, items)
        await self._tools(router_mode, metrics, items)
        self.store.save_run(run_id, metrics, items)
        if suite == "fast":
            return
        # All answers first, then all judging: at most one switch between the two models.
        switch = self.s.judge_model != self.s.chat_model
        if switch:
            await self.ollama.unload(self.s.judge_model)
        pending = await self._answers(run_id, balanced(cases, SUITES[suite]), metrics, items)
        if switch:
            await self.ollama.unload(self.s.chat_model)
        await self._calibrate(metrics)
        self.store.save_run(run_id, metrics, items)
        await self._judge(run_id, pending, metrics, items)
        if switch:
            await self.ollama.unload(self.s.judge_model)

    # ---- relevance --------------------------------------------------------- #

    async def _retrieval(self, cases: list[dict], metrics: dict, items: list[dict]) -> None:
        answerable = [c for c in cases if c["relevant"]]
        self._stage("Scoring retrieval", len(answerable))
        rows: list[dict] = []
        timings: list[float] = []
        for case in answerable:
            by_mode = {}
            await self.ollama.embed_query(case["question"])  # Cached, so timings below cover search alone.
            for mode in MODES:
                began = time.perf_counter()
                hits = await self.pipeline.retrieve(case["question"], mode=mode, k=DEPTH, index=self._index)
                if mode == "hybrid":
                    timings.append((time.perf_counter() - began) * 1000)
                by_mode[mode] = ranking_metrics([(h.chunk.doc, h.chunk.heading) for h in hits], case["relevant"])
            rows.append({"style": case["style"], "modes": by_mode})
            items.append({
                "kind": "retrieval", "id": case["id"], "question": case["question"], "style": case["style"],
                "expected": [f"{d} › {h}" for d, h in sorted(case["relevant"])],
                "scores": {m: {k: round(v, 4) for k, v in by_mode[m].items()} for m in MODES},
                "passed": by_mode["hybrid"]["hit4"] == 1,
            })
            self._step()

        def average(subset: list[dict], mode: str) -> dict:
            return {key: mean([r["modes"][mode][key] for r in subset]) for key in ("hit1", "hit4", "mrr", "ndcg5")}

        styles = list(dict.fromkeys(r["style"] for r in rows))
        metrics["retrieval"] = {
            "n": len(rows), "modes": {mode: average(rows, mode) for mode in MODES},
            "styles": {
                style: {
                    "n": sum(r["style"] == style for r in rows),
                    **{mode: average([r for r in rows if r["style"] == style], mode)["ndcg5"] for mode in MODES},
                }
                for style in styles
            },
            "search_ms_p50": percentile(timings, 50),
        }

    # ---- tool accuracy ----------------------------------------------------- #

    async def _tools(self, mode: str, metrics: dict, items: list[dict]) -> None:
        names = sorted({c.doc for c in self._index.chunks})
        cases = [
            c for c in self.golden["tools"]
            if c["tool"] != SUMMARISE or c["args"]["name"] in names
        ]
        self._stage("Checking tool choices", len(cases))
        confusion: dict[str, dict[str, int]] = {}
        timings, right, with_args = [], 0, []
        for case in cases:
            began = time.perf_counter()
            route = await self.router.route(case["question"], names, mode)
            timings.append((time.perf_counter() - began) * 1000)
            chosen = route.tool == case["tool"]
            right += chosen
            args_ok = None
            if case["tool"] in (CALCULATE, SUMMARISE):
                args_ok = chosen and args_match(case["args"], route.args)
                with_args.append(float(args_ok))
            row = confusion.setdefault(case["tool"], {})
            row[route.tool] = row.get(route.tool, 0) + 1
            items.append({
                "kind": "tool", "id": case["id"], "question": case["question"], "expected": case["tool"],
                "got": route.tool, "args": route.args, "args_ok": args_ok, "passed": chosen and args_ok is not False,
            })
            self._step()
        metrics["tools"] = {
            "n": len(cases), "accuracy": round(right / len(cases), 4), "args_accuracy": mean(with_args),
            "confusion": confusion, "route_ms_p50": percentile(timings, 50),
        }

    # ---- judge calibration ------------------------------------------------- #

    async def _calibrate(self, metrics: dict) -> None:
        """Score the judge on labelled statements. Cached until the model, the prompt or the labels change."""
        digest = hashlib.sha256((self._judge_raw + JUDGE_PROMPT + json.dumps(_VERDICT)).encode()).hexdigest()[:12]
        key = f"judge:{self.s.judge_model}:{digest}"
        if cached := self.store.get(key):
            metrics["judge"] = cached
            return
        # The "tune" cases were used to choose the prompt, so only the others give a fair score.
        groups = [g for g in json.loads(self._judge_raw) if g["split"] == "test"]
        self._stage("Testing the judge", sum(len(g["statements"]) for g in groups))
        good = {True: 0, False: 0}
        total = {True: 0, False: 0}
        for group in groups:
            chunks = [Chunk(0, 0, p["doc"], p["heading"], None, p["text"]) for p in group["passages"]]
            for statement in group["statements"]:
                verdict, _ = await judge(self.ollama, chunks, statement["text"])
                total[statement["supported"]] += 1
                good[statement["supported"]] += verdict == statement["supported"]
                self._step()
        metrics["judge"] = {
            "n": sum(total.values()), "accuracy": round(sum(good.values()) / sum(total.values()), 4),
            "accepts_true": round(good[True] / total[True], 4), "catches_false": round(good[False] / total[False], 4),
        }
        self.store.put(key, metrics["judge"])

    # ---- answers ----------------------------------------------------------- #

    async def _answers(
        self, run_id: int, cases: list[dict], metrics: dict, items: list[dict]
    ) -> list[tuple[dict, list[Chunk]]]:
        """Write and rule-check every answer. Returns those with something for the judge to check."""
        self._stage("Writing answers", len(cases))
        correct, refused, first_ms, total_ms, pending = [], [], [], [], []
        for case in cases:
            hits: list[Hit] = await self.pipeline.retrieve(case["question"], index=self._index)
            chunks = [h.chunk for h in hits]
            began, first, parts = time.perf_counter(), None, []
            async for token in self.pipeline.generate(case["question"], chunks):
                first = first or (time.perf_counter() - began) * 1000
                parts.append(token)
            answer = "".join(parts).strip()
            first_ms.append(first or 0)
            total_ms.append((time.perf_counter() - began) * 1000)

            item = {"kind": "answer", "id": case["id"], "question": case["question"], "style": case["style"],
                    "answer": answer, "refused": is_refusal(answer), "claims": [], "faithfulness": None}
            if not case["relevant"]:
                refused.append(float(item["refused"]))
                item["passed"] = item["refused"]
            else:
                item["correct"] = not item["refused"] and has_facts(answer, case["facts"])
                correct.append(float(item["correct"]))
                item["passed"] = item["correct"]
            # A refusal makes no claims, so there is nothing to judge.
            if not item["refused"] and statements(answer):
                pending.append((item, chunks))
            items.append(item)
            metrics["answers"] = {
                "n": len(correct) + len(refused), "faithfulness": None, "faithfulness_n": 0,
                "correctness": mean(correct), "correctness_n": len(correct),
                "refusal": mean(refused), "refusal_n": len(refused),
                "first_token_ms_p50": percentile(first_ms, 50), "total_ms_p50": percentile(total_ms, 50),
            }
            self.store.save_run(run_id, metrics, items)
            self._step()
        return pending

    async def _judge(
        self, run_id: int, pending: list[tuple[dict, list[Chunk]]], metrics: dict, items: list[dict]
    ) -> None:
        self._stage("Judging answers", len(pending))
        scores: list[float] = []
        for item, chunks in pending:
            for claim in statements(item["answer"]):
                supported, evidence = await judge(self.ollama, chunks, claim)
                item["claims"].append({"text": claim, "supported": supported, "evidence": evidence})
            item["faithfulness"] = mean([float(c["supported"]) for c in item["claims"]])
            scores.append(item["faithfulness"])
            metrics["answers"].update(faithfulness=mean(scores), faithfulness_n=len(scores))
            self.store.save_run(run_id, metrics, items)
            self._step()
