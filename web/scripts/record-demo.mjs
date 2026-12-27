// Records real answers for the public demo, with their real timing.
// Start DocProof with only the sample documents loaded, then:
//   node scripts/record-demo.mjs http://localhost:8000 <run id> [more run ids]
import { writeFileSync } from "node:fs";

const [base, ...runIds] = process.argv.slice(2);
if (!base || !runIds.length) throw new Error("Usage: node scripts/record-demo.mjs <url> <run id> [run id...]");

const QUESTIONS = [
  { question: "What does error HX-3107 mean?" },
  { question: "Can I get my money back if I change my mind about a yearly subscription?" },
  { question: "What are the monthly price and the single-file upload limit on the Team plan?" },
  { question: "How long are audit logs kept on Business?" },
  { question: "and on Enterprise?", previous: "How long are audit logs kept on Business?" },
  { question: "What is Halden's share price?" },
  { question: "What is 18% of 2,450?" },
  { question: "Summarise the security handbook" },
  { question: "What's in my library right now?" },
  { question: "I'm quitting. How far ahead do I have to say so?" },
];

const get = async (path) => {
  const response = await fetch(`${base}/api${path}`);
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
};

async function record({ question, previous = null }) {
  const start = performance.now();
  const response = await fetch(`${base}/api/ask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, previous }),
  });
  const events = [];
  let buffer = "";
  for await (const text of response.body.pipeThrough(new TextDecoderStream())) {
    buffer += text;
    const lines = buffer.split("\n");
    buffer = lines.pop();
    for (const line of lines) if (line) events.push([Math.round(performance.now() - start), JSON.parse(line)]);
  }
  const failure = events.find(([, e]) => e.type === "error");
  if (failure) throw new Error(`${question}: ${failure[1].message}`);
  console.log(`${question}\n  ${events.filter(([, e]) => e.type === "token").map(([, e]) => e.text).join("").trim()}`);
  return { question, previous, events };
}

const documents = await get("/documents");
const unexpected = documents.filter((d) => !d.name.endsWith(".md"));
if (unexpected.length) throw new Error(`Only sample documents may be recorded. Remove: ${unexpected.map((d) => d.name).join(", ")}`);

const answers = [];
for (const q of QUESTIONS) answers.push(await record(q));
const runs = await Promise.all(runIds.map((id) => get(`/runs/${id}`)));
const recorded = new Date().toISOString().slice(0, 10);
writeFileSync(new URL("../src/recording.json", import.meta.url), JSON.stringify({ recorded, status: await get("/status"), documents, runs, answers }) + "\n");
