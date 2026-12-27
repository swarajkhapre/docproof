import math

import numpy as np
import pytest

from app.bm25 import BM25
from app.evals import args_match, balanced, has_facts, percentile, ranking_metrics, statements
from app.rag import continues, is_refusal, search_query
from app.search import Chunk, Index, fuse
from app.text import ParseError, parse, tokenize
from app.tools import CalcError, calculate, format_expression, format_number, match_document, parse_arithmetic


# ---- text ------------------------------------------------------------------ #

def test_tokenize_keeps_codes_whole_and_in_parts():
    assert tokenize("Fix the HX-4012 errors") == ["fix", "hx-4012", "hx", "4012", "error"]


def test_markdown_chunks_keep_their_heading_and_stay_in_size():
    body = " ".join(f"Sentence number {i} is here." for i in range(80))
    pieces = parse("a.md", f"# Title\n\nIntro.\n\n## Part\n\n{body}".encode(), 400)
    assert pieces[0].heading == "Title"
    assert {p.heading for p in pieces[1:]} == {"Part"}
    assert all(len(p.text) <= 400 for p in pieces)
    joined = " ".join(p.text for p in pieces)
    assert all(f"number {i} " in joined for i in range(80))


def test_heading_inside_code_block_is_not_a_section():
    pieces = parse("a.md", b"## Setup\n\n```\n# comment\nrun\n```\n", 400)
    assert [p.heading for p in pieces] == ["Setup"]


def test_unbroken_text_is_still_split():
    assert all(len(p.text) <= 100 for p in parse("a.txt", b"x" * 950, 100))


@pytest.mark.parametrize("name,data", [("a.exe", b"x"), ("a.txt", b"  \n"), ("a.pdf", b"not a pdf")])
def test_bad_files_raise_a_readable_error(name, data):
    with pytest.raises(ParseError):
        parse(name, data, 400)


# ---- retrieval ------------------------------------------------------------- #

def test_bm25_matches_the_formula():
    docs = [["cat", "cat", "dog"], ["dog"], ["fish", "bird"]]
    scores = BM25(docs, k1=1.5, b=0.75).scores(["cat"])
    idf = math.log(1 + (3 - 1 + 0.5) / 1.5)
    assert scores[0] == pytest.approx(idf * 2 * 2.5 / (2 + 1.5 * (0.25 + 0.75 * 3 / 2)))
    assert scores[1] == scores[2] == 0


def test_bm25_saturates_and_normalises_length():
    index = BM25([["a"], ["a"] * 10, ["a"] + ["z"] * 9])
    one, ten, diluted = index.scores(["a"])
    assert ten < 10 * one and diluted < one


def test_bm25_leaves_out_chunks_without_a_match():
    assert BM25([["a"], ["b"]]).top(["a"], 10)[0][0] == 0
    assert BM25([["a"], ["b"]]).top(["c"], 10) == []
    assert BM25([]).top(["a"], 10) == []


def test_fusion_adds_scaled_scores():
    merged = dict(fuse({1: 4.0, 3: 2.0}, {1: 0.6, 2: 0.8, 3: 0.4}, keyword_weight=1.0))
    assert merged == pytest.approx({1: 0.5 + 0.5, 2: 1.0, 3: 0.25})
    assert dict(fuse({}, {1: 0.5}, 0.0)) == {1: 0.0}


def test_coverage_is_low_when_the_wording_differs():
    index = BM25([["refund", "annual", "plan"], ["plan", "price"], ["leave"]])
    assert index.coverage(["refund", "annual"], 0) == 1
    assert 0 < index.coverage(["money", "back", "plan"], 0) < 0.3
    assert index.coverage([], 0) == 0


def test_weak_keyword_matches_do_not_outvote_vectors():
    texts = ["refund within thirty days", "money market report", "office plants", "desk lamps"]
    chunks = [Chunk(i, 1, "d.md", "", None, t) for i, t in enumerate(texts)]
    hits = Index(chunks, np.eye(4, dtype=np.float32)).search(
        "get my money back please soon", np.array([1, 0.1, 0.3, 0.2], dtype=np.float32), k=4)
    assert hits[0].chunk.id == 0


def test_hybrid_reports_the_rank_from_each_side():
    chunks = [Chunk(i, 1, "d.md", "", None, t) for i, t in enumerate(["alpha code", "beta", "gamma"])]
    hits = Index(chunks, np.eye(3, dtype=np.float32)).search("alpha", np.array([0, 1, 0], dtype=np.float32), k=3)
    by_id = {h.chunk.id: h for h in hits}
    assert (by_id[0].bm25_rank, by_id[1].dense_rank) == (1, 1)
    assert by_id[1].bm25_rank is None


# ---- tools ----------------------------------------------------------------- #

@pytest.mark.parametrize("question,value", [
    ("What is 18% of 2,450?", 441), ("15% off 960", 816), ("Increase 1,250 by 8 percent", 1350),
    ("What's the square root of 144 plus 6?", 18), ("12 x 4", 48), ("2^10", 1024), ("$40 + $2.50", 42.5),
    ("7 minus -2", 9),
])
def test_arithmetic_questions(question, value):
    assert calculate(parse_arithmetic(question)) == pytest.approx(value)


@pytest.mark.parametrize("question", [
    "What does HX-4012 mean?", "How much is the Team plan for 12 users?", "2026", "What is 24/7 support?", "",
    "How many days are in the 30 day window?",
])
def test_other_questions_are_not_arithmetic(question):
    assert parse_arithmetic(question) is None


@pytest.mark.parametrize("expression", ["__import__('os')", "9**9**9", "1/0", "a+1", "(-8)**0.5", "sqrt(-1)", "1" * 300, "True+1"])
def test_calculator_refuses_unsafe_or_undefined_input(expression):
    with pytest.raises(CalcError):
        calculate(expression)


def test_format_number():
    assert (format_number(4800.0), format_number(0.1 + 0.2)) == ("4,800", "0.3")


def test_format_expression():
    assert format_expression("(18/100*2450)") == "18 ÷ 100 × 2450"
    assert format_expression("(1+2)*(3+4)") == "(1 + 2) × (3 + 4)"


def test_match_document():
    names = ["security-handbook.md", "employee-handbook.md"]
    assert match_document("summarise the employee handbook", names) == "employee-handbook.md"
    assert match_document("summarise the pricing sheet", names) is None
    assert match_document("report a security problem", names) is None


# ---- pipeline helpers ------------------------------------------------------ #

def test_follow_ups_borrow_the_previous_question():
    assert search_query("and for Enterprise?", "How long are logs kept?") == "How long are logs kept? and for Enterprise?"
    assert search_query("What is the hotel limit?", "How long are logs kept?") == "What is the hotel limit?"


def test_only_clear_continuations_skip_the_router():
    assert continues("what about Enterprise?")
    assert not continues("Thanks, that was helpful")


def test_refusal_detection():
    assert is_refusal("I couldn't find that in the documents.")
    assert is_refusal("The passages do not mention a share price.")
    assert not is_refusal("No, it does not run on Windows. I couldn't find that in the documents.")
    assert not is_refusal("")
    assert not is_refusal("You can find it under Devices [1].")


# ---- eval metrics ---------------------------------------------------------- #

def test_ranking_metrics():
    a, b, c = ("d", "a"), ("d", "b"), ("d", "c")
    assert ranking_metrics([a, b], {a}) == {"hit1": 1, "hit4": 1, "mrr": 1, "ndcg5": 1}
    second = ranking_metrics([b, a, a], {a})
    assert second["mrr"] == 0.5 and second["ndcg5"] == pytest.approx(1 / math.log2(3))
    assert ranking_metrics([b], {a})["ndcg5"] == 0
    assert ranking_metrics([a, c, b], {a, b})["ndcg5"] == pytest.approx((1 + 0.5) / (1 + 1 / math.log2(3)))


def test_facts_need_every_group_and_whole_numbers():
    assert has_facts("It costs $1,500 for 30 days.", [["$1500"], ["30 days", "a month"]])
    assert not has_facts("It costs $1,500.", [["$1500"], ["30 days"]])
    assert not has_facts("It takes 130 days.", [["30 days"]])
    assert not has_facts("It takes 14 days.", [["4 days"]])


def test_statements_drop_citations_and_fragments():
    assert statements("Refunds take 5 days [1]. Yes.\n- Ask the billing team [2, 3].") == [
        "Refunds take 5 days.", "Ask the billing team."]


def test_argument_matching():
    assert args_match({"value": 441}, {"expression": "0.18*2450"})
    assert not args_match({"value": 441}, {"expression": "18*2450"})
    assert not args_match({"value": 441}, {})
    assert args_match({"name": "a.md"}, {"name": "a.md"})


def test_balanced_sample_covers_every_style():
    cases = [{"style": s, "i": i} for s in "abc" for i in range(5)]
    assert {c["style"] for c in balanced(cases, 4)} == set("abc")
    assert len(balanced(cases, 4)) == 4 and len(balanced(cases, None)) == 15


def test_percentile():
    assert percentile([1, 2, 3, 4], 50) == 2.5 and percentile([], 50) is None
