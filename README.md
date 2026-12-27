# DocProof

[![CI](https://github.com/swarajkhapre/docproof/actions/workflows/ci.yml/badge.svg)](https://github.com/swarajkhapre/docproof/actions/workflows/ci.yml)

**[Try the recorded demo](https://swarajkhapre.github.io/docproof/)**: the real interface, playing back answers recorded from the app.

Ask your documents a question, see the evidence behind the answer, and measure how good the answers are. Everything runs on your own computer through [Ollama](https://ollama.com). No API key, no cloud.

- **Hybrid search.** BM25 for exact words and codes, vectors for meaning, merged into one ranking you can see.
- **Tools.** Search, calculator, summarise, list files. A fast router picks one without an extra model call.
- **Evals.** One click scores relevance, faithfulness, tool accuracy and correctness, and tests the judge model too.

![The Ask page: a cited answer on the left, and on the right how keyword and vector search ranked each source](docs/ask.png)

*The question shares almost no words with the document, so vector search finds the answer. This one was asked before, so it ran faster than a new question; typical times are under [Results](#results).*

![The Evals page: scores for relevance, faithfulness, tool accuracy and correct answers, with charts by search type and question type](docs/evals.png)

*A full run on the sample documents.*

## Run it

You need [Ollama](https://ollama.com/download) and two models:

```sh
ollama pull llama3.2
ollama pull nomic-embed-text
```

**With Docker**

```sh
docker compose up -d --build
```

Open http://localhost:8000. Stop it with `docker compose down`. Your documents and eval runs are kept in a Docker volume; `docker compose down -v` deletes them.

To run Ollama in a container as well, which also downloads the models:

```sh
docker compose -f compose.yaml -f compose.ollama.yaml up --build
```

On Linux, Ollama must listen beyond localhost for the first option to reach it: start it with `OLLAMA_HOST=0.0.0.0`.

**Without Docker** (Windows, Python 3.11+, Node.js 22+)

```powershell
.\run.ps1
```

**More reliable faithfulness scores** (recommended, 3.4 GB): run `ollama pull qwen3.5:4b`, then set `JUDGE_MODEL=qwen3.5:4b` in `.env`. It is used only during evals, and never loaded beside the chat model.

Settings are in [.env.example](.env.example). Copy it to `.env` to change models, the port or the router.

## Move it to another computer

1. In the folder that contains `docproof`, make a zip. This leaves out your documents, settings and installed packages:

   ```powershell
   C:\Windows\System32\tar.exe -a -c -f docproof.zip --exclude .venv --exclude node_modules --exclude __pycache__ --exclude .pytest_cache --exclude storage --exclude .env --exclude .git docproof
   ```

2. On the other computer, install Docker Desktop and Ollama, and pull the models listed above.
3. Unzip, open a terminal in the `docproof` folder and run `docker compose up -d --build`.

It starts with an empty library, so upload your documents again. With an NVIDIA graphics card, leave `OLLAMA_NUM_GPU` empty so Ollama can use it.

## How a question is answered

```
question
   │
   ├─ router ──► calculator / list files / direct reply ──► instant answer
   │
   └─► search
         ├─ BM25 ─────────┐
         │                ├─► weighted fusion ─► top 4 passages ─► LLM ─► cited answer
         └─ vectors ──────┘
```

| Part | Where | Notes |
|---|---|---|
| BM25 | [bm25.py](backend/app/bm25.py) | Written from scratch. Scores are computed at index time, so a query is a sum over its own terms. |
| Fusion | [search.py](backend/app/search.py) | Exact cosine search with NumPy. No vector database: thousands of passages fit in memory. |
| Router and tools | [tools.py](backend/app/tools.py) | Embedding router, or native LLM tool calling. The calculator walks a syntax tree and never calls `eval`. |
| Evals | [evals.py](backend/app/evals.py) | Metrics, judge, calibration, background runner. |
| API | [main.py](backend/app/main.py) | FastAPI, streamed answers, SQLite storage. |
| Web app | [web/src](web/src) | React, TypeScript, Motion. |

## What the evals measure

| Score | How | Depends on a model? |
|---|---|---|
| Relevance | nDCG@5, MRR and hit rate against the section that holds the answer | No |
| Tool accuracy | Expected tool, and expected input where the tool takes one | No |
| Correct answers | The answer contains the expected facts | No |
| Declines | It says so when the documents hold no answer | No |
| Faithfulness | A judge model quotes evidence for each statement, then decides | Yes |

Because faithfulness depends on a model, the judge is tested first on statements already known to be true or false. The dashboard shows its accuracy beside the score.

The test set covers eight fictional company documents: 56 answer questions (exact terms, paraphrases, similar facts, two-source questions, unanswerable ones) and 58 tool questions. You can add your own from any answer with **Save as test case**.

## Results

Full run with `llama3.2` (3B) answering, `qwen3.5:4b` judging and `nomic-embed-text` embeddings, on a 4-core laptop CPU (Intel i5-1135G7), no GPU.

| Score | Result |
|---|---|
| Relevance, nDCG@5 | 96.9% over 50 questions |
| Correct answers | 94% of 50 |
| Declined when there was no answer | 5 of 6 |
| Tool accuracy | 95% of 58 |
| Faithfulness | 98% over 49 answers |
| Search | 0.2 ms |
| First word / whole answer, typical | 3.4 s / 4.6 s |

### What the evals changed

**Fusion.** Reciprocal Rank Fusion, the usual way to merge two rankings, scored 86.5% nDCG@5 while vectors alone scored 98.4%. When a question is worded differently from the documents, BM25 still returns weak matches, and RRF gives them an equal vote. Scaling BM25's vote by how much of the question it covers, and merging scores instead of ranks, closed the gap.

| nDCG@5 | BM25 | Vectors | Hybrid |
|---|---|---|---|
| 32 questions used to choose the method | 74.4% | 98.2% | 98.2% |
| 18 held-out questions | 77.4% | 94.4% | 94.4% |

Hybrid ties vector search here. It does not beat it. The sample library is small and easy for the embedding model, so any gain from BM25 would have to show on a larger library.

**Router.** The embedding router gets 95% of tool choices right in 36 ms. Native tool calling with the same 3B model gets 74% in 1.2 s. An early version scored 96% on 26 questions and then misrouted the first question about a new document, so the set grew to 58 and other tools now need a clear lead over search. Some of these questions were used to set that lead: on the 20 that weren't, it got 18 right.

**Judge.** Both judges were tested on 40 statements already known to be true or false: 20 used while choosing the prompt, 20 held out.

| Judge | All 40 | Held-out 20 | Per statement |
|---|---|---|---|
| `llama3.2` (3B) | 32 | 14 | 3 s |
| `qwen3.5:4b` | 39 | 20 | 9 s |

With the weaker judge, faithfulness read 81%. Most of that gap was the judge's own mistakes, such as rejecting a statement it had just quoted word for word. `llama3.2` still writes the answers, because it is faster and fits in memory. A run writes every answer first and judges them all afterwards, so the two models are never loaded together.

**Snapshots.** A run once scored 20% because documents were deleted while it was going. Runs now use the library as it was when they started.

Answer scores vary by a few points between runs, and the questions and labels were written for this project. Treat these as a regression check, not a benchmark.

## Limits

- **No login.** Compose publishes the port on your computer only. Put an authenticating proxy in front before sharing it.
- **One process.** The index lives in memory, so run a single worker.
- **Scanned PDFs need OCR first.** Only text is read.
- **Answer scores skip the router.** Tool choice is scored separately, so a misrouted question lowers tool accuracy, not correctness.
- **One tool per question.** It can't look up a price and then multiply it.

## Development

```sh
cd backend && python -m pytest        # 64 tests, no model needed
cd web && npm install && npm run dev  # proxies /api to port 8000
```

The demo is published from `web/` on every push to `main`. To record new answers for it, start the app with only the sample documents loaded, then run `node scripts/record-demo.mjs http://localhost:8000 <run id>` in `web/`.

## License

[MIT](LICENSE)
