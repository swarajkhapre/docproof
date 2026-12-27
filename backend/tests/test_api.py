import json
import time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


def wait(check, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if result := check():
            return result
        time.sleep(0.05)
    raise AssertionError("Timed out")


@pytest.fixture
def client(settings, fake):
    with TestClient(create_app(settings, fake)) as c:
        yield c


@pytest.fixture
def loaded(client):
    client.post("/api/documents/samples")
    wait(lambda: all(d["status"] == "ready" for d in client.get("/api/documents").json()))
    return client


def ask(client, question, **extra):
    lines = client.post("/api/ask", json={"question": question, **extra}).text.splitlines()
    return [json.loads(line) for line in lines]


def test_search_answer_streams_in_order(loaded):
    events = ask(loaded, "What does HX-5200 mean?")
    kinds = [e["type"] for e in events]
    assert kinds[:2] == ["route", "sources"] and kinds[-1] == "done"
    best_keyword = next(h for h in events[1]["hits"] if h["bm25_rank"] == 1)
    assert best_keyword["heading"].startswith("HX-5200")
    assert loaded.get("/api/usage").json()["questions"] == 1


def test_calculator_answers_without_searching(loaded):
    events = ask(loaded, "What is 18% of 2450?")
    assert [e["type"] for e in events] == ["route", "token", "done"]
    assert events[1]["text"].endswith("= 441")


def test_empty_library_says_so(client):
    assert "library is empty" in ask(client, "What is the refund policy?")[2]["text"]


def test_upload_index_and_delete(client):
    made = client.post("/api/documents", files={"file": ("../../notes.txt", b"The zebra code is 7741.")})
    assert made.status_code == 202 and made.json()["name"] == "notes.txt"
    wait(lambda: client.get("/api/status").json()["chunks"] == 1)
    assert client.post("/api/documents", files={"file": ("notes.txt", b"again")}).status_code == 409
    assert client.delete(f"/api/documents/{made.json()['id']}").status_code == 204
    assert client.get("/api/status").json()["chunks"] == 0
    assert client.delete("/api/documents/999").status_code == 404


def test_upload_limits(settings, fake):
    object.__setattr__(settings, "max_upload_mb", 0)
    with TestClient(create_app(settings, fake)) as c:
        assert c.post("/api/documents", files={"file": ("a.txt", b"x")}).status_code == 413
        assert c.post("/api/documents", files={"file": ("a.exe", b"")}).status_code == 422


def test_other_sites_and_hosts_are_blocked(client):
    assert client.post("/api/documents/samples", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/health", headers={"Host": "evil.example"}).status_code == 400
    assert client.post("/api/documents/samples", headers={"Origin": "http://testserver"}).status_code == 202


def test_ollama_down_is_explained(loaded, fake):
    fake.down = True
    assert loaded.get("/api/status").json()["ready"] is False
    last = ask(loaded, "How are keys rotated?")[-1]
    assert last["type"] == "error" and "Can't reach Ollama" in last["message"]


def test_follow_up_is_searched_with_its_context(loaded):
    events = ask(loaded, "and on Enterprise?", previous="How long are audit logs kept?")
    assert events[0]["args"]["query"] == "How long are audit logs kept? and on Enterprise?"


def test_changing_the_embedding_model_is_explained(loaded, settings):
    object.__setattr__(settings, "embed_model", "other-model")
    assert loaded.get("/api/status").json()["ready"] is False
    assert "indexed with nomic-embed-text" in ask(loaded, "How are keys rotated?")[-1]["message"]
    assert loaded.post("/api/documents", files={"file": ("a.txt", b"x")}).status_code == 409
    for doc in loaded.get("/api/documents").json():
        loaded.delete(f"/api/documents/{doc['id']}")
    assert loaded.post("/api/documents", files={"file": ("a.txt", b"x")}).status_code == 202


def test_full_eval_run(loaded):
    loaded.post("/api/cases", json={
        "question": "How often do keys rotate?", "relevant": [["security-handbook.md", "Encryption"]], "facts": ["90 days"]})
    run_id = loaded.post("/api/runs", json={"suite": "full"}).json()["id"]
    run = wait(lambda: (r := loaded.get(f"/api/runs/{run_id}").json())["status"] != "running" and r, 60)
    assert run["status"] == "done", run["error"]
    m = run["metrics"]
    assert set(m) == {"retrieval", "tools", "judge", "answers"}
    assert m["retrieval"]["styles"]["yours"]["n"] == 1
    assert m["answers"]["n"] == 57
    # The fake judge approves everything, which calibration must expose.
    assert m["judge"]["accepts_true"] == 1 and m["judge"]["catches_false"] == 0


def test_a_separate_judge_is_never_loaded_beside_the_chat_model(loaded, settings, fake):
    object.__setattr__(settings, "judge_model", "big-judge")
    run_id = loaded.post("/api/runs", json={"suite": "standard"}).json()["id"]
    run = wait(lambda: (r := loaded.get(f"/api/runs/{run_id}").json())["status"] != "running" and r, 60)
    assert run["status"] == "done" and run["metrics"]["answers"]["faithfulness_n"] > 0
    assert fake.unloaded == ["big-judge", settings.chat_model, "big-judge"]


def test_runs_do_not_overlap_and_can_be_cancelled(loaded, fake, monkeypatch):
    import asyncio

    async def slow(*_):
        await asyncio.sleep(30)

    monkeypatch.setattr(fake, "structured", slow)
    run_id = loaded.post("/api/runs", json={"suite": "standard"}).json()["id"]
    assert loaded.post("/api/runs", json={"suite": "fast"}).status_code == 409
    wait(lambda: loaded.get("/api/runs").json()["active"]["stage"] == "Testing the judge")
    loaded.post("/api/runs/cancel")
    wait(lambda: loaded.get(f"/api/runs/{run_id}").json()["status"] == "cancelled")


def test_changing_the_library_during_a_run_does_not_change_its_scores(loaded, fake, monkeypatch):
    import asyncio

    gate = asyncio.Event()
    stream = fake.stream

    async def held(messages):
        await gate.wait()
        async for token in stream(messages):
            yield token

    monkeypatch.setattr(fake, "stream", held)
    run_id = loaded.post("/api/runs", json={"suite": "standard"}).json()["id"]
    wait(lambda: loaded.get("/api/runs").json()["active"]["stage"] == "Writing answers")
    for doc in loaded.get("/api/documents").json():
        loaded.delete(f"/api/documents/{doc['id']}")
    loaded.portal.call(gate.set)
    run = wait(lambda: (r := loaded.get(f"/api/runs/{run_id}").json())["status"] != "running" and r, 60)
    assert run["status"] == "done", run["error"]
    assert all(i["answer"] for i in run["items"] if i["kind"] == "answer")


def test_eval_without_matching_questions_is_explained(client):
    client.post("/api/documents", files={"file": ("mine.txt", b"The zebra code is 7741.")})
    wait(lambda: client.get("/api/status").json()["chunks"] == 1)
    refused = client.post("/api/runs", json={"suite": "fast"})
    assert refused.status_code == 409 and "sample documents" in refused.json()["detail"]


def test_eval_needs_documents(client):
    assert client.post("/api/runs", json={}).status_code == 409


def test_unfinished_work_is_cleaned_up_on_restart(settings, fake):
    from app.store import Store

    store = Store(settings.data_dir / "docproof.db")
    store.add_document("half.md", 1, 1)
    run_id = store.start_run("fast", {})
    store.close()
    again = Store(settings.data_dir / "docproof.db")
    assert again.documents() == [] and again.run(run_id)["status"] == "interrupted"
