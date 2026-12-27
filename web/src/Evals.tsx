import { Check, ChevronRight, Play, X } from "lucide-react";
import { motion } from "motion/react";
import { useCallback, useEffect, useState } from "react";
import { api, DEMO, type Item, type Metrics, type Progress, type RouterMode, type Run, type Status, type Suite, type Usage } from "./api";
import { Confusion, ModeChart, MODES, Score } from "./charts";
import { duration, Notice, percent, Segmented, TOOL_NAMES } from "./ui";

const SUITE_NOTES: Record<Suite, string> = {
  fast: "Search and tool choice only. Usually seconds.",
  standard: "Adds the judge check and 12 generated answers. Takes minutes on a CPU.",
  full: "Generates and judges an answer for every test question. The slowest and most reliable.",
};
const STYLE_NAMES: Record<string, [string, string]> = {
  exact: ["Exact terms", "codes and names"],
  paraphrase: ["Paraphrased", "different wording"],
  detail: ["Fine detail", "similar facts nearby"],
  multi: ["Two sources", "needs both"],
  yours: ["Your cases", "saved by you"],
};
const KIND_NAMES = { answer: "Answers", retrieval: "Search", tool: "Tools" } as const;

const relevance = (m?: Metrics) => m?.retrieval?.modes.hybrid.ndcg5;
const when = (seconds: number) =>
  new Date(seconds * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

export function Evals({ status }: { status: Status | null }) {
  const [runs, setRuns] = useState<Run[] | null>(null);
  const [active, setActive] = useState<Progress | null>(null);
  const [picked, setPicked] = useState<number | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [suite, setSuite] = useState<Suite>("standard");
  const [router, setRouter] = useState<RouterMode>("semantic");
  const [usage, setUsage] = useState<Usage | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => void api.usage().then(setUsage, () => null), []);

  const load = useCallback(async () => {
    try {
      const data = await api.runs();
      setRuns(data.runs);
      setActive(data.active);
      const id = picked ?? data.active?.id ?? data.runs.find((r) => r.metrics.retrieval)?.id;
      if (id) setRun(await api.run(id));
    } catch (e) {
      setError((e as Error).message);
    }
  }, [picked]);

  useEffect(() => void load(), [load]);
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(load, 1000);
    return () => clearInterval(timer);
  }, [active !== null, load]);

  async function start() {
    setError(null);
    try {
      const { id } = await api.startRun(suite, router);
      setPicked(id);
      setActive({ id, suite, stage: "Starting", done: 0, total: 0 });
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const m = run?.metrics;
  // Compare only with a run of the same kind, or the change would mean nothing.
  const beforeRun = run && runs?.find((r) => r.id < run.id && r.status === "done" && r.suite === run.suite);
  const before = beforeRun?.metrics;
  const sameJudge = beforeRun?.config.judge_model === run?.config.judge_model;
  const delta = (now?: number | null, then?: number | null) => (now == null || then == null ? null : now - then);
  const unmeasured = run?.status === "running" && run.suite !== "fast" ? "Coming up in this run" : "Needs a standard or full run";
  const perItem = active?.stage_started && active.done ? (Date.now() / 1000 - active.stage_started) / active.done : null;

  return (
    <>
      <div className="page-head">
        <h1>Evals</h1>
        {!DEMO && <div className="run-controls">
          <Segmented label="How much to test" value={suite} onChange={setSuite} disabled={!!active}
            options={[{ value: "fast", label: "Fast" }, { value: "standard", label: "Standard" }, { value: "full", label: "Full" }]} />
          <Segmented label="Router" value={router} onChange={setRouter} disabled={!!active}
            options={[{ value: "semantic", label: "Semantic router" }, { value: "llm", label: "LLM router" }]} />
          {active ? (
            <button className="secondary" onClick={() => api.cancelRun().then(load)}>Stop run</button>
          ) : (
            <button className="primary" onClick={start} disabled={!status?.ready}><Play size={15} fill="currentColor" aria-hidden /> Run evals</button>
          )}
        </div>}
      </div>
      {!active && <p className="muted suite-note">{DEMO ? "Two recorded runs, listed at the bottom. In the app itself, one click runs them again." : SUITE_NOTES[suite]}</p>}
      {error && <Notice>{error}</Notice>}

      {active && (
        <div className="card running" role="status">
          <div>
            <b>{active.stage}</b>
            <span>{active.total > 0 && `${active.done} of ${active.total}`}
              {perItem != null && active.done < active.total && perItem * (active.total - active.done) > 5 && `, about ${duration(perItem * (active.total - active.done) * 1000)} left in this step`}</span>
          </div>
          <div className="progress"><motion.i animate={{ scaleX: active.total ? active.done / active.total : 0 }} /></div>
        </div>
      )}

      {runs?.length === 0 && !active && (
        <div className="blank">
          <h2>No runs yet</h2>
          <p>A run asks a set of questions with known answers, then scores the search, the tool choices and the answers.</p>
        </div>
      )}

      {run && m?.retrieval && (
        <motion.div key={run.id} initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
          {run.error && <Notice>{run.error}</Notice>}
          <p className="run-title">
            Run {run.id}, {when(run.started)}. {run.config.chat_model}, judged by {run.config.judge_model}, {run.config.router === "llm" ? "LLM" : "semantic"} router, {run.config.chunks} passages.
            {run.status !== "done" && run.status !== "running" && <> This run was {run.status} before it finished.</>}
          </p>

          <section className="scores card" aria-label="Main scores">
            <Score label="Relevance" score={relevance(m)} note={`${m.retrieval.n} searches, nDCG@5`} delta={delta(relevance(m), relevance(before))} />
            <Score label="Faithfulness" score={m.answers?.faithfulness}
              note={m.answers?.faithfulness_n ? `${m.answers.faithfulness_n} answers. ${m.judge ? `The judge got ${Math.round(m.judge.accuracy * m.judge.n)} of ${m.judge.n} test statements right` : ""}` : unmeasured}
              delta={delta(m.answers?.faithfulness, sameJudge ? before?.answers?.faithfulness : null)} />
            <Score label="Tool accuracy" score={m.tools?.accuracy} note={m.tools ? `${m.tools.n} questions` : "Not measured yet"}
              delta={delta(m.tools?.accuracy, before ? before.tools?.accuracy : null)} />
            <Score label="Correct answers" score={m.answers?.correctness}
              note={m.answers ? `${m.answers.correctness_n} answers, checked for facts` : unmeasured}
              delta={delta(m.answers?.correctness, before ? before.answers?.correctness : null)} />
          </section>

          <div className="two">
            <ModeChart title="Which search finds the answer?" subtitle="Share of questions, or ranking score out of 100"
              groups={([["hit1", "Ranked first"], ["hit4", "In the top 4"], ["mrr", "MRR"], ["ndcg5", "nDCG@5"]] as const).map(([key, label]) => ({
                label, values: Object.fromEntries(MODES.map(({ key: mode }) => [mode, m.retrieval!.modes[mode][key]])) as Record<"bm25" | "dense" | "hybrid", number>,
              }))} />
            <ModeChart title="Where does each search struggle?" subtitle="nDCG@5 by kind of question"
              groups={Object.entries(m.retrieval.styles).map(([style, v]) => ({ label: STYLE_NAMES[style]?.[0] ?? style, note: `${v.n} questions`, values: v }))} />
          </div>

          <div className="two">
            {m.tools && (
              <section className="card">
                <h2>Did it pick the right tool?</h2>
                <p className="muted">Counts on the diagonal are correct. The tool's input was right in {percent(m.tools.args_accuracy)} of the cases that need one.</p>
                <Confusion data={m.tools.confusion} />
              </section>
            )}
            <section className="card facts">
              <h2>Can the faithfulness score be trusted?</h2>
              {m.judge ? (
                <>
                  <p className="muted">The judge model was tested on {m.judge.n} statements already known to be true or false. Read faithfulness in light of these results.</p>
                  <dl>
                    <div><dt>Judged correctly overall</dt><dd>{percent(m.judge.accuracy)}</dd></div>
                    <div><dt>True statements accepted</dt><dd>{percent(m.judge.accepts_true)}</dd></div>
                    <div><dt>False statements caught</dt><dd>{percent(m.judge.catches_false)}</dd></div>
                    {m.answers && <div><dt>Declined when there was no answer</dt><dd>{percent(m.answers.refusal)}</dd></div>}
                  </dl>
                </>
              ) : <p className="muted">Standard and full runs test the judge model on statements already known to be true or false.</p>}
              <h2>Speed</h2>
              <dl>
                <div><dt>Search, typical</dt><dd>{duration(m.retrieval.search_ms_p50)}</dd></div>
                {m.tools && <div><dt>Choosing a tool, typical</dt><dd>{duration(m.tools.route_ms_p50)}</dd></div>}
                {m.answers && <div><dt>First word, typical</dt><dd>{duration(m.answers.first_token_ms_p50)}</dd></div>}
                {m.answers && <div><dt>Whole answer, typical</dt><dd>{duration(m.answers.total_ms_p50)}</dd></div>}
              </dl>
              {usage?.first_token_ms_p50 != null && usage.questions >= 5 && (
                <p className="muted live">
                  In real use: over your last {usage.questions} questions, the first word typically took {duration(usage.first_token_ms_p50)}, and {duration(usage.first_token_ms_p95)} at the slow end.
                </p>
              )}
            </section>
          </div>
          <Items items={run.items ?? []} />
        </motion.div>
      )}

      {runs && runs.length > 0 && (
        <section className="card">
          <h2>All runs</h2>
          <div className="scroll-x">
            <table className="history">
              <thead><tr><th>Run</th><th>Setup</th><th>Relevance</th><th>Faithfulness</th><th>Tools</th><th>Correct</th></tr></thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.id} className={r.id === run?.id ? "current" : ""}>
                    <th><button className="link" onClick={() => { setPicked(r.id); window.scrollTo({ top: 0, behavior: "smooth" }); }}>Run {r.id}</button><small>{when(r.started)}</small></th>
                    <td>{r.suite}, {r.config.router === "llm" ? "LLM router" : "semantic router"}<small>{r.config.chat_model}{r.status !== "done" && `, ${r.status}`}</small></td>
                    <td>{percent(relevance(r.metrics))}</td>
                    <td>{percent(r.metrics.answers?.faithfulness)}</td>
                    <td>{percent(r.metrics.tools?.accuracy)}</td>
                    <td>{percent(r.metrics.answers?.correctness)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  );
}

function Items({ items }: { items: Item[] }) {
  const kinds = (["answer", "retrieval", "tool"] as const).filter((k) => items.some((i) => i.kind === k));
  const [chosen, setKind] = useState<Item["kind"]>("answer");
  const [show, setShow] = useState<"failed" | "all">("failed");
  const kind = kinds.includes(chosen) ? chosen : kinds[0];
  const ofKind = items.filter((i) => i.kind === kind);
  const needsReview = (i: Item) => !i.passed || (i.kind === "answer" && i.claims.some((c) => !c.supported));
  const shown = show === "all" ? ofKind : ofKind.filter(needsReview);
  if (!kind) return null;

  return (
    <section className="card">
      <div className="page-head">
        <h2>Every question</h2>
        <div className="run-controls">
          <Segmented label="Kind" value={kind} onChange={setKind} options={kinds.map((k) => ({ value: k, label: KIND_NAMES[k] }))} />
          <Segmented label="Show" value={show} onChange={setShow} options={[{ value: "failed", label: "To review" }, { value: "all", label: "All" }]} />
        </div>
      </div>
      {shown.length === 0 && <p className="muted">Nothing to review here. All {ofKind.length} passed.</p>}
      <ul className="items">
        {shown.map((item) => (
          <li key={`${item.kind}-${item.id}`}>
            <details>
              <summary>
                <ChevronRight size={16} aria-hidden className="chevron" />
                <span>{item.question}</span>
                <span className={item.passed ? "verdict good" : "verdict bad"}>
                  {item.passed ? <Check size={15} aria-hidden /> : <X size={15} aria-hidden />}{item.passed ? "Passed" : "Failed"}
                </span>
              </summary>
              <ItemBody item={item} />
            </details>
          </li>
        ))}
      </ul>
    </section>
  );
}

function ItemBody({ item }: { item: Item }) {
  if (item.kind === "tool")
    return <p>Expected {TOOL_NAMES[item.expected]}, got {TOOL_NAMES[item.got]}.{item.args_ok === false && " The tool's input was wrong."} Input: <code>{JSON.stringify(item.args)}</code></p>;
  if (item.kind === "retrieval")
    return (
      <div>
        <p>The answer is in {item.expected.join(" and ")}.</p>
        <p>{MODES.map((m) => `${m.label}: ${item.scores[m.key].mrr ? `first found at rank ${Math.round(1 / item.scores[m.key].mrr)}` : "not in the top 10"}`).join(". ")}.</p>
      </div>
    );
  return (
    <div>
      <blockquote>{item.answer}</blockquote>
      {item.claims.length > 0 && (
        <ul className="claims">
          {item.claims.map((c, i) => (
            <li key={i}><span className={c.supported ? "verdict good" : "verdict bad"}>{c.supported ? <Check size={15} aria-hidden /> : <X size={15} aria-hidden />}{c.supported ? "Supported" : "Not supported"}</span><span>{c.text}{c.evidence && <small>Judge's evidence: “{c.evidence}”</small>}</span></li>
          ))}
        </ul>
      )}
      {item.refused && <p className="muted">It declined to answer.</p>}
    </div>
  );
}
