"""The tools the assistant can use, and the two routers that pick between them.

semantic  Compares the question's embedding with example questions for each tool.
          Search needs that embedding anyway, so routing adds almost no time.
llm       Asks the chat model through native tool calling. Costs a full model call.

The eval dashboard scores both, so the default is a measured choice.
"""

from __future__ import annotations

import ast
import json
import math
import operator
import re
from dataclasses import dataclass, field

import numpy as np

from .config import Settings
from .ollama import Ollama
from .text import tokenize

SEARCH, CALCULATE, LIST, SUMMARISE, CHAT = (
    "search_documents", "calculate", "list_documents", "summarise_document", "reply_directly",
)
TOOLS = (SEARCH, CALCULATE, LIST, SUMMARISE, CHAT)

# Search is the default. Another tool has to be closer to the question by this much, because
# a needless search still finds the answer, while a wrong tool can't.
MARGIN = 0.07


@dataclass(frozen=True)
class Route:
    tool: str
    args: dict = field(default_factory=dict)
    reason: str = ""
    scores: dict[str, float] = field(default_factory=dict)


# --------------------------------------------------------------------------- #
# Calculator
# --------------------------------------------------------------------------- #

class CalcError(ValueError):
    """The expression can't be evaluated. The message is shown to the user."""


_BINARY = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv, ast.Pow: operator.pow,
}


def calculate(expression: str) -> float:
    """Evaluate arithmetic by walking the syntax tree. Never uses eval()."""

    def walk(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            value = walk(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Pow) and (abs(right) > 64 or abs(left) > 1e6):
                raise CalcError("That power is too large to calculate.")
            return _BINARY[type(node.op)](left, right)
        if (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "sqrt"
            and len(node.args) == 1 and not node.keywords
        ):
            return math.sqrt(walk(node.args[0]))
        raise CalcError("Only basic arithmetic is supported.")

    if len(expression) > 200:
        raise CalcError("That expression is too long.")
    try:
        result = walk(ast.parse(expression, mode="eval"))
    except ZeroDivisionError:
        raise CalcError("That divides by zero.") from None
    except (SyntaxError, ValueError, OverflowError, RecursionError) as exc:
        if isinstance(exc, CalcError):
            raise
        raise CalcError("That expression can't be calculated.") from None
    if isinstance(result, complex) or not math.isfinite(result):
        raise CalcError("That has no real-number answer.")
    return result


def format_number(value: float) -> str:
    rounded = round(value, 6)
    return f"{int(rounded):,}" if rounded == int(rounded) else f"{rounded:,}"


def format_expression(expression: str) -> str:
    """18/100*2450 becomes 18 ÷ 100 × 2450."""
    if expression.startswith("(") and expression.endswith(")") and expression.count("(") == 1:
        expression = expression[1:-1]
    return expression.replace("**", "^").replace("*", " × ").replace("/", " ÷ ").replace("+", " + ")


_NUM = r"(\d+(?:\.\d+)?)"
_REWRITES = [
    (rf"(?:increase|raise) {_NUM} by {_NUM} ?%", r"\1*(1+\2/100)"),
    (rf"(?:decrease|reduce|discount) {_NUM} by {_NUM} ?%", r"\1*(1-\2/100)"),
    (rf"{_NUM} ?% off (?:of )?{_NUM}", r"\2*(1-\1/100)"),
    (rf"{_NUM} ?% of {_NUM}", r"(\1/100*\2)"),
    (rf"square root of {_NUM}", r"sqrt(\1)"),
    (r"\bto the power of\b", "**"),
    (r"\bsquared\b", "**2"),
    (r"\bcubed\b", "**3"),
    (r"\b(?:multiplied by|times)\b|×", "*"),
    (r"(?<=\d) ?x ?(?=\d)", "*"),
    (r"\bdivided by\b|÷", "/"),
    (r"\bplus\b", "+"),
    (r"\bminus\b|−", "-"),
    (r"\^", "**"),
]
_LEAD = re.compile(
    r"^(?:hey|hi|please|can you|could you|just|quickly|tell me|what is|what's|whats|how much is|"
    r"calculate|compute|work out|evaluate|find|solve|the|result of|[\s,:])+"
)


def parse_arithmetic(question: str) -> str | None:
    """Turn a pure arithmetic question into an expression, or None if it's anything else."""
    text = question.lower().strip().rstrip("?=. !")
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    text = re.sub(r"[$€£₹]", "", text)
    text = re.sub(r"\bper ?cent\b", "%", text)
    text = _LEAD.sub("", text)
    text = re.sub(r"\b(?:please|equal to|equals)$", "", text).strip()
    for pattern, replacement in _REWRITES:
        text = re.sub(pattern, replacement, text)
    if re.search(r"[^\d.+\-*/()% ]", text.replace("sqrt", "")):
        return None
    if not re.search(r"\d\)?\s*(?:[+\-*/%]|\*\*)\s*\(?-?\d|sqrt\(", text):
        return None
    expression = re.sub(r"\s+", "", text)
    try:
        calculate(expression)
    except CalcError as exc:
        # A real calculation with no answer, such as 5/0, still belongs to this tool.
        return expression if "zero" in str(exc) else None
    return expression


# --------------------------------------------------------------------------- #
# Matching a document by name
# --------------------------------------------------------------------------- #

def match_document(query: str, names: list[str]) -> str | None:
    """The document whose title words best overlap the query, or None when it's unclear."""
    words = set(tokenize(query))
    best: tuple[float, str] | None = None
    for name in names:
        title = set(tokenize(re.sub(r"[-_]", " ", name.rsplit(".", 1)[0])))
        overlap = len(title & words) / len(title) if title else 0
        if overlap > 0.5 and (best is None or overlap > best[0]):
            best = (overlap, name)
    return best[1] if best else None


# --------------------------------------------------------------------------- #
# Routers
# --------------------------------------------------------------------------- #

_FUNCTIONS = [
    (SEARCH, "Search the user's documents to answer a question about facts, policies, products, errors or how-to steps.",
     {"query": "What to look for"}),
    (CALCULATE, "Evaluate arithmetic when the question already contains every number needed.",
     {"expression": "Arithmetic using the numbers in the question, in the form 12*(3+4)"}),
    (LIST, "List the documents in the library. Only for questions about which files exist or how many.", {}),
    (SUMMARISE, "Summarise one whole document that the user names.", {"name": "Name of the document"}),
    (CHAT, "Reply to greetings, thanks, or questions about the assistant itself.", {}),
]
TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": name, "description": description,
            "parameters": {
                "type": "object", "required": list(params),
                "properties": {p: {"type": "string", "description": d} for p, d in params.items()},
            },
        },
    }
    for name, description, params in _FUNCTIONS
]
_ROUTER_SYSTEM = "Pick exactly one tool for the user's message. If unsure, use search_documents."


class Router:
    def __init__(self, settings: Settings, ollama: Ollama) -> None:
        self.s = settings
        self.ollama = ollama
        raw = json.loads((settings.seed_dir / "router_examples.json").read_text("utf-8"))
        self.labels = [tool for tool, examples in raw.items() for _ in examples]
        self.examples = [text for examples in raw.values() for text in examples]
        self._vectors: np.ndarray | None = None

    async def warm(self) -> None:
        if self._vectors is None:
            self._vectors = await self.ollama.embed_queries(self.examples)

    async def route(self, question: str, documents: list[str], mode: str | None = None) -> Route:
        if (mode or self.s.router) == "llm":
            return await self._llm(question, documents)
        return await self._semantic(question, documents)

    async def _semantic(self, question: str, documents: list[str]) -> Route:
        if expression := parse_arithmetic(question):
            return Route(CALCULATE, {"expression": expression}, "The question is pure arithmetic")
        await self.warm()
        sims = self._vectors @ await self.ollama.embed_query(question)
        scores = {}
        for tool in TOOLS:
            own = np.sort(sims[[i for i, label in enumerate(self.labels) if label == tool]])[::-1]
            scores[tool] = round(float(own[:3].mean()), 4)
        tool = max(scores, key=scores.get)
        if tool != SEARCH and scores[tool] - scores[SEARCH] < MARGIN:
            return Route(SEARCH, {"query": question}, "No other tool is a clear match", scores)
        reason = "Closest to example questions for this tool"

        # A tool whose argument can't be filled would fail, so fall back to search.
        if tool == SUMMARISE:
            if name := match_document(question, documents):
                return Route(tool, {"name": name}, reason, scores)
            return Route(SEARCH, {"query": question}, "No document matches that name", scores)
        if tool == CALCULATE:
            return Route(SEARCH, {"query": question}, "The numbers have to come from the documents", scores)
        return Route(tool, {"query": question} if tool == SEARCH else {}, reason, scores)

    async def _llm(self, question: str, documents: list[str]) -> Route:
        call = await self.ollama.tool_call(question, TOOL_SCHEMAS, _ROUTER_SYSTEM)
        if call is None or call[0] not in TOOLS:
            return Route(SEARCH, {"query": question}, "The model named no valid tool")
        tool, args = call
        reason = "Chosen by the chat model"
        if tool == CALCULATE:
            return Route(tool, {"expression": str(args.get("expression", ""))}, reason)
        if tool == SUMMARISE:
            name = match_document(str(args.get("name", "")), documents)
            return Route(tool, {"name": name}, reason) if name else Route(
                SEARCH, {"query": question}, "No document matches that name")
        return Route(tool, {"query": question} if tool == SEARCH else {}, reason)
