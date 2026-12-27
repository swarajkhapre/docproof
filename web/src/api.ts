export type Mode = "bm25" | "dense" | "hybrid";
export type Suite = "fast" | "standard" | "full";
export type RouterMode = "semantic" | "llm";

export interface Hit {
  chunk_id: number;
  doc: string;
  heading: string;
  page: number | null;
  text: string;
  rank: number;
  bm25_rank: number | null;
  dense_rank: number | null;
  bm25_score: number | null;
  similarity: number | null;
}

export interface RouteEvent {
  type: "route";
  tool: string;
  args: Record<string, string>;
  reason: string;
  scores: Record<string, number>;
  ms: number;
}
export interface DoneEvent {
  type: "done";
  route_ms: number;
  search_ms: number | null;
  first_token_ms: number | null;
  total_ms: number;
}
export type AskEvent =
  | RouteEvent
  | { type: "sources"; hits: Hit[]; ms: number; searched: number; keyword_weight: number }
  | { type: "token"; text: string }
  | DoneEvent
  | { type: "error"; message: string };

export interface Status {
  ready: boolean;
  problem: string | null;
  chat_model: string;
  judge_model: string;
  embed_model: string;
  router: RouterMode;
  chunks: number;
}

export interface Usage {
  questions: number;
  first_token_ms_p50: number | null;
  first_token_ms_p95: number | null;
}

export interface Doc {
  id: number;
  name: string;
  bytes: number;
  status: "indexing" | "ready" | "failed";
  done: number;
  total: number;
  error: string | null;
}

export interface UserCase {
  id: string;
  question: string;
  relevant: [string, string][];
  facts: string[][];
}

type Ranking = { hit1: number; hit4: number; mrr: number; ndcg5: number };

export interface Metrics {
  retrieval?: {
    n: number;
    modes: Record<Mode, Ranking>;
    styles: Record<string, { n: number } & Record<Mode, number>>;
    search_ms_p50: number;
  };
  tools?: {
    n: number;
    accuracy: number;
    args_accuracy: number | null;
    confusion: Record<string, Record<string, number>>;
    route_ms_p50: number;
  };
  judge?: { n: number; accuracy: number; accepts_true: number; catches_false: number };
  answers?: {
    n: number;
    faithfulness: number | null;
    faithfulness_n: number;
    correctness: number | null;
    correctness_n: number;
    refusal: number | null;
    refusal_n: number;
    first_token_ms_p50: number;
    total_ms_p50: number;
  };
}

export type Item = { id: string; question: string; passed: boolean } & (
  | { kind: "retrieval"; style: string; expected: string[]; scores: Record<Mode, Ranking> }
  | { kind: "tool"; expected: string; got: string; args: Record<string, string>; args_ok: boolean | null }
  | {
      kind: "answer";
      style: string;
      answer: string;
      refused: boolean;
      faithfulness: number | null;
      claims: { text: string; supported: boolean; evidence: string }[];
    }
);

export interface Run {
  id: number;
  started: number;
  finished: number | null;
  status: "running" | "done" | "failed" | "cancelled" | "interrupted";
  suite: Suite;
  config: { chat_model: string; judge_model: string; router: RouterMode; top_k: number; chunks: number };
  metrics: Metrics;
  items?: Item[];
  error: string | null;
}

export interface Progress {
  id: number;
  suite: Suite;
  stage: string;
  done: number;
  total: number;
  stage_started?: number;
}

/** True in the build for GitHub Pages, which has no server and plays back recorded answers. */
export const DEMO = import.meta.env.MODE === "demo";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (DEMO) return (await import("./demo")).replay(path) as T;
  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch {
    throw new Error("Can't reach the DocProof server. Check that it's still running.");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === "string" ? body.detail : `The request failed (${response.status}).`);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

const post = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  status: () => request<Status>("/status"),
  usage: () => request<Usage>("/usage"),
  documents: () => request<Doc[]>("/documents"),
  upload: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request("/documents", { method: "POST", body });
  },
  loadSamples: () => request("/documents/samples", { method: "POST" }),
  deleteDocument: (id: number) => request(`/documents/${id}`, { method: "DELETE" }),
  runs: () => request<{ runs: Run[]; active: Progress | null }>("/runs"),
  run: (id: number) => request<Run>(`/runs/${id}`),
  startRun: (suite: Suite, router: RouterMode) => request<{ id: number }>("/runs", post({ suite, router })),
  cancelRun: () => request("/runs/cancel", { method: "POST" }),
  cases: () => request<UserCase[]>("/cases"),
  addCase: (question: string, relevant: [string, string][], facts: string[]) =>
    request("/cases", post({ question, relevant, facts })),
  deleteCase: (id: string) => request(`/cases/${id.replace("user-", "")}`, { method: "DELETE" }),
};

export async function* ask(question: string, previous: string | null, signal: AbortSignal): AsyncGenerator<AskEvent> {
  if (DEMO) {
    yield* (await import("./demo")).replayAnswer(question, signal);
    return;
  }
  const response = await fetch("/api/ask", { ...post({ question, previous }), signal });
  if (!response.ok || !response.body) throw new Error(`The request failed (${response.status}).`);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    const lines = buffer.split("\n");
    buffer = lines.pop()!;
    for (const line of lines) if (line) yield JSON.parse(line);
  }
}
