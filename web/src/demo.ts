// The public demo: plays back answers and eval runs recorded from the real app.
// Only the demo build includes this file. See scripts/record-demo.mjs.
import type { AskEvent, Doc, Run, Status } from "./api";
import data from "./recording.json";

interface Recording {
  status: Status;
  documents: Doc[];
  runs: Run[];
  answers: { question: string; previous: string | null; events: [number, AskEvent][] }[];
}
const recording = data as unknown as Recording;

export function replay(path: string): unknown {
  if (path === "/status") return recording.status;
  if (path === "/documents") return recording.documents;
  if (path === "/cases") return [];
  if (path === "/usage") return { questions: 0, first_token_ms_p50: null, first_token_ms_p95: null };
  if (path === "/runs") return { runs: recording.runs.map(({ items: _, ...run }) => run), active: null };
  const run = recording.runs.find((r) => path === `/runs/${r.id}`);
  if (run) return run;
  throw new Error("That isn't available in the recorded demo.");
}

export async function* replayAnswer(question: string, signal: AbortSignal): AsyncGenerator<AskEvent> {
  const answer = recording.answers.find((a) => a.question === question);
  if (!answer) throw new Error("That question wasn't recorded.");
  const start = performance.now();
  for (const [at, event] of answer.events) {
    const wait = at - (performance.now() - start);
    if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
    signal.throwIfAborted();
    yield event;
  }
}
