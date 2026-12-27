import { ArrowUp, BookmarkPlus, Check, Square } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { api, DEMO, type DoneEvent, type Hit, type RouteEvent, type Status } from "./api";
import { DEMO_QUESTIONS, REPO } from "./demoQuestions";
import { Fusion } from "./Fusion";
import { duration, Notice, percent, TOOL_NAMES } from "./ui";

export interface Turn {
  id: number;
  question: string;
  answer: string;
  hits: Hit[] | null;
  searched?: number;
  keywordWeight?: number;
  route?: RouteEvent;
  timing?: DoneEvent;
  state: "working" | "done";
  stopped?: boolean;
  error?: string;
}

const EXAMPLES = [
  "What does error HX-3107 mean?",
  "Can I get my money back on a yearly plan?",
  "What is 18% of 2,450?",
  "Summarise the security handbook",
];

export function Ask(props: {
  turns: Turn[];
  status: Status | null;
  problem: string | null;
  onSubmit: (question: string) => void;
  onStop: () => void;
  onLibraryChange: () => void;
}) {
  const { turns, status, problem } = props;
  const [draft, setDraft] = useState("");
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const last = useRef<HTMLElement>(null);
  const busy = turns.at(-1)?.state === "working";
  const empty = status?.chunks === 0;

  useEffect(() => {
    // Braces matter: some browsers return a promise here, and React would call it as a cleanup.
    last.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [turns.length]);

  function send(text: string) {
    const question = text.trim();
    if (!question || busy) return;
    setDraft("");
    props.onSubmit(question);
  }

  async function loadSamples() {
    setLoading(true);
    setLoadError(null);
    try {
      await api.loadSamples();
      while ((await api.documents()).some((d) => d.status === "indexing")) await new Promise((r) => setTimeout(r, 700));
    } catch (e) {
      setLoadError((e as Error).message);
    }
    setLoading(false);
    props.onLibraryChange();
  }

  return (
    <>
      {(loadError ?? problem) && <Notice>{loadError ?? problem}</Notice>}
      {turns.length === 0 && (
        <section className="hero">
          <h1>Ask your documents. Check the answer.</h1>
          <p>
            Every question is searched two ways, by exact keyword and by meaning. You see the passages behind each answer and how they were ranked.
          </p>
          {empty ? (
            <div className="hero-actions">
              <button className="primary" onClick={loadSamples} disabled={loading || !status?.ready}>
                {loading ? "Indexing sample documents…" : "Load sample documents"}
              </button>
              <a className="secondary" href="#library">Upload your own</a>
            </div>
          ) : (
            <ul className="examples">
              {(DEMO ? DEMO_QUESTIONS.filter((q) => !q.after).map((q) => q.question) : EXAMPLES).map((text, i) => (
                <motion.li key={text} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.05 * i }}>
                  <button onClick={() => send(text)}>{text}</button>
                </motion.li>
              ))}
            </ul>
          )}
        </section>
      )}

      <div className="turns">
        {turns.map((turn, i) => (
          <TurnView key={turn.id} turn={turn} innerRef={i === turns.length - 1 ? last : undefined} />
        ))}
      </div>

      {DEMO ? turns.length > 0 && <Picker turns={turns} busy={busy} onPick={send} /> : <form className="composer" onSubmit={(e) => { e.preventDefault(); send(draft); }}>
        <input value={draft} onChange={(e) => setDraft(e.target.value)} maxLength={1000} autoFocus
          aria-label="Question" placeholder={turns.length ? "Ask a follow-up or something new" : "Ask a question"} />
        {busy ? (
          <button type="button" className="send" onClick={props.onStop} aria-label="Stop answering"><Square size={15} fill="currentColor" /></button>
        ) : (
          <button className="send" disabled={!draft.trim()} aria-label="Ask"><ArrowUp size={19} /></button>
        )}
      </form>}
    </>
  );
}

/** Takes the place of the question box in the recorded demo. */
function Picker({ turns, busy, onPick }: { turns: Turn[]; busy: boolean; onPick: (question: string) => void }) {
  const asked = new Set(turns.map((t) => t.question));
  const left = DEMO_QUESTIONS.filter((q) => !asked.has(q.question) && (!q.after || q.after === turns.at(-1)?.question));
  const next = left.toSorted((a, b) => Number(!!b.after) - Number(!!a.after)).slice(0, 3);
  return (
    <div className="picker">
      {next.length ? (
        <>
          <p>Ask next</p>
          <div>{next.map((q) => <button key={q.question} disabled={busy} onClick={() => onPick(q.question)}>{q.question}</button>)}</div>
        </>
      ) : (
        <p>That was every recorded question. <a href="#evals">See the eval scores</a> or <a href={REPO}>run DocProof on your own documents</a>.</p>
      )}
    </div>
  );
}

function TurnView({ turn, innerRef }: { turn: Turn; innerRef?: React.Ref<HTMLElement> }) {
  const [active, setActive] = useState<number | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const hits = turn.hits ?? [];
  const waiting = turn.state === "working" && !turn.answer;

  function cite(rank: number) {
    const hit = hits.find((h) => h.rank === rank);
    if (!hit) return;
    setOpen(hit.chunk_id);
    document.getElementById(`source-${turn.id}-${hit.chunk_id}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  return (
    <motion.article className="turn" ref={innerRef} initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.25 }}>
      <div className="turn-main">
        <h2>{turn.question}</h2>
        {waiting && (
          <p className="waiting" role="status">
            {!turn.route ? "Choosing a tool" : turn.route.tool === "search_documents" && !turn.hits ? "Searching"
              : hits.length ? `Reading ${hits.length} passages` : "Writing"}
          </p>
        )}
        {turn.answer && (
          <div className="answer" aria-live="polite" aria-busy={turn.state === "working"}>
            <AnswerText text={turn.answer} known={hits.length} onCite={cite}
              onHover={(rank) => setActive(hits.find((h) => h.rank === rank)?.chunk_id ?? null)} />
            {turn.state === "working" && <span className="caret" aria-hidden />}
          </div>
        )}
        {turn.stopped && <p className="muted">Stopped.</p>}
        {turn.error && <Notice>{turn.error}</Notice>}
        {turn.timing && (
          <p className="timing">
            {turn.timing.search_ms != null && <>Searched {turn.searched} passages in {duration(turn.timing.search_ms)}. </>}
            {turn.timing.first_token_ms != null && <>First word after {duration(turn.timing.first_token_ms)}. </>}
            Finished in {duration(turn.timing.total_ms)}.
          </p>
        )}
        {DEMO && turn.timing && <DemoNote question={turn.question} />}
        {!DEMO && turn.timing && hits.length > 0 && <SaveCase question={turn.question} hits={hits} />}
      </div>

      <aside className="evidence" aria-label="Evidence">
        {turn.route && (
          <motion.p className="tool" initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
            <strong>{TOOL_NAMES[turn.route.tool]}</strong> was picked. {turn.route.reason}.
          </motion.p>
        )}
        {hits.length > 0 && (
          <>
            <Fusion hits={hits} active={active} onActive={setActive} />
            {turn.keywordWeight != null && (
              <p className="tool coverage">
                The best keyword match covers {percent(turn.keywordWeight)} of your question's distinctive words
                {turn.keywordWeight < 0.4 && ", so meaning mostly decides the order"}.
              </p>
            )}
            <ol className={waiting ? "sources reading" : "sources"}>
              {hits.map((h) => (
                <motion.li key={h.chunk_id} id={`source-${turn.id}-${h.chunk_id}`} className={active === h.chunk_id ? "active" : ""}
                  initial={{ opacity: 0, x: 10 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0.3 + 0.07 * h.rank }}
                  onMouseEnter={() => setActive(h.chunk_id)} onMouseLeave={() => setActive(null)}>
                  <button aria-expanded={open === h.chunk_id} onClick={() => setOpen(open === h.chunk_id ? null : h.chunk_id)}>
                    <span className="num">{h.rank}</span>
                    <span>
                      <b>{h.heading || h.doc}</b>
                      {h.heading && <small>{h.doc}</small>}
                    </span>
                  </button>
                  <AnimatePresence initial={false}>
                    {open === h.chunk_id && (
                      <motion.div className="passage" initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.2 }}>
                        <p>{h.text}</p>
                      </motion.div>
                    )}
                  </AnimatePresence>
                </motion.li>
              ))}
            </ol>
          </>
        )}
      </aside>
    </motion.article>
  );
}

function DemoNote({ question }: { question: string }) {
  const note = DEMO_QUESTIONS.find((q) => q.question === question)?.note;
  return note ? <p className="demo-note">{note}</p> : null;
}

/** Renders plain text with lists, bold and clickable citations. Never injects HTML. */
function AnswerText(props: { text: string; known: number; onCite: (rank: number) => void; onHover: (rank: number | null) => void }) {
  const inline = (text: string): ReactNode[] =>
    text.split(/(\[\d+(?:\s*,\s*\d+)*\]|\*\*[^*]+\*\*)/).map((part, i) => {
      if (part.startsWith("**") && part.endsWith("**") && part.length > 4) return <strong key={i}>{part.slice(2, -2)}</strong>;
      if (!/^\[[\d,\s]+\]$/.test(part)) return <Fragment key={i}>{part}</Fragment>;
      const ranks = part.match(/\d+/g)!.map(Number).filter((n) => n >= 1 && n <= props.known);
      return ranks.map((n) => (
        <button key={`${i}-${n}`} className="cite" aria-label={`Show source ${n}`} onClick={() => props.onCite(n)}
          onMouseEnter={() => props.onHover(n)} onMouseLeave={() => props.onHover(null)}>{n}</button>
      ));
    });
  const blocks: ReactNode[] = [];
  let list: ReactNode[] = [];
  const flush = () => {
    if (list.length) blocks.push(<ul key={`l${blocks.length}`}>{list}</ul>);
    list = [];
  };
  props.text.split("\n").forEach((line, i) => {
    const bullet = line.match(/^\s*[-*•]\s+(.*)/);
    if (bullet) return void list.push(<li key={i}>{inline(bullet[1])}</li>);
    flush();
    if (line.trim()) blocks.push(<p key={i}>{inline(line)}</p>);
  });
  flush();
  return <>{blocks}</>;
}

/** Turns a checked answer into an eval case for the user's own documents. */
function SaveCase({ question, hits }: { question: string; hits: Hit[] }) {
  const sections = [...new Map(hits.map((h) => [`${h.doc}\n${h.heading}`, h])).values()];
  const [open, setOpen] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [fact, setFact] = useState("");

  async function save() {
    try {
      const relevant = sections.filter((h) => chosen.has(h.chunk_id)).map((h): [string, string] => [h.doc, h.heading]);
      await api.addCase(question, relevant, fact.trim() ? [fact.trim()] : []);
      setSaved(true);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  if (saved) return <p className="saved" role="status"><Check size={16} aria-hidden /> Saved. It will be scored in the next eval run.</p>;
  if (!open) return <button className="quiet" onClick={() => setOpen(true)}><BookmarkPlus size={16} aria-hidden /> Save as test case</button>;
  return (
    <fieldset className="save-case">
      <legend>Which sources hold the answer?</legend>
      {sections.map((h) => (
        <label key={h.chunk_id}>
          <input type="checkbox" checked={chosen.has(h.chunk_id)} onChange={() => setChosen((s) => {
            const next = new Set(s);
            next.has(h.chunk_id) ? next.delete(h.chunk_id) : next.add(h.chunk_id);
            return next;
          })} />
          {h.heading || h.doc}
        </label>
      ))}
      <label className="fact">
        A correct answer contains (optional)
        <input value={fact} onChange={(e) => setFact(e.target.value)} placeholder="30 days" maxLength={200} />
      </label>
      {error && <Notice>{error}</Notice>}
      <div className="row">
        <button className="primary small" disabled={!chosen.size} onClick={save}>Save test case</button>
        <button className="quiet" onClick={() => setOpen(false)}>Cancel</button>
      </div>
    </fieldset>
  );
}
