"""File parsing, chunking and tokenising."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import PurePath

from pypdf import PdfReader

SUPPORTED = {".pdf", ".md", ".txt"}


@dataclass(frozen=True)
class Piece:
    text: str
    heading: str
    page: int | None = None


class ParseError(ValueError):
    """The file could not be turned into text. The message is shown to the user."""


# --------------------------------------------------------------------------- #
# Tokenising for BM25
# --------------------------------------------------------------------------- #

_WORD = re.compile(r"\w+(?:[-_.]\w+)*")
_STOP = frozenset(
    "a an and are as at be been but by can could did do does for from had has have how i if in into is it "
    "its me my of on or our should so than that the their them then there these they this to us was we were "
    "what when where which who whom why will with would you your".split()
)


def _stem(word: str) -> str:
    """Fold plurals only. Anything more aggressive starts merging unrelated terms."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("sses", "shes", "ches", "xes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    """Lowercase terms. Codes such as HX-4012 are kept whole and also split into parts."""
    out: list[str] = []
    for match in _WORD.findall(text.lower()):
        parts = re.split(r"[-_.]", match)
        if len(parts) > 1:
            out.append(match)
        for part in parts:
            if part and part not in _STOP:
                out.append(_stem(part))
    return out


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #

def _clean(text: str) -> str:
    text = text.replace("\x00", " ").replace("\r\n", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])|\n+", text)
    return [p.strip() for p in parts if p.strip()]


def _pack(text: str, limit: int) -> list[str]:
    """Pack sentences into chunks of at most `limit` chars, repeating one sentence as overlap."""
    if len(text) <= limit:
        return [text] if text else []
    units: list[str] = []
    for sentence in split_sentences(text):
        units.extend(sentence[i : i + limit] for i in range(0, len(sentence), limit))

    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for unit in units:
        if current and size + len(unit) + 1 > limit:
            chunks.append(" ".join(current))
            tail = current[-1]
            # Overlap only when it leaves room for the new sentence.
            current = [tail] if len(tail) + len(unit) + 1 <= limit else []
            size = sum(len(c) + 1 for c in current)
        current.append(unit)
        size += len(unit) + 1
    if current:
        chunks.append(" ".join(current))
    return chunks


def _markdown_sections(text: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, list[str]]] = [("", [])]
    fenced = False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        match = None if fenced else re.match(r"^#{1,6}\s+(.+?)\s*#*$", line)
        if match:
            sections.append((match.group(1), []))
        else:
            sections[-1][1].append(line)
    return [(h, _clean("\n".join(body))) for h, body in sections if "".join(body).strip()]


def parse(name: str, data: bytes, chunk_chars: int) -> list[Piece]:
    """Turn an uploaded file into chunks. Raises ParseError with a readable reason."""
    ext = PurePath(name).suffix.lower()
    if ext not in SUPPORTED:
        raise ParseError(f"{ext or 'This file type'} isn't supported. Upload a PDF, Markdown or text file.")

    pieces: list[Piece] = []
    if ext == ".pdf":
        try:
            pages = [_clean(page.extract_text() or "") for page in PdfReader(io.BytesIO(data)).pages]
        except Exception as exc:  # pypdf raises many types on damaged or encrypted files
            raise ParseError("This PDF couldn't be read. It may be damaged or password-protected.") from exc
        for number, body in enumerate(pages, start=1):
            pieces += [Piece(c, f"Page {number}", number) for c in _pack(body, chunk_chars)]
        if not pieces:
            raise ParseError("No text found in this PDF. Scanned pages need OCR first.")
        return pieces

    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    sections = _markdown_sections(text) if ext == ".md" else [("", _clean(text))]
    for heading, body in sections:
        pieces += [Piece(c, heading) for c in _pack(body, chunk_chars)]
    if not pieces:
        raise ParseError("This file is empty.")
    return pieces
