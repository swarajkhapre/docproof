import { Moon, Sun } from "lucide-react";
import { AnimatePresence, motion, MotionConfig } from "motion/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ask, DEMO, type Status } from "./api";
import { Ask, type Turn } from "./Ask";
import { REPO } from "./demoQuestions";
import { Evals } from "./Evals";
import { Library } from "./Library";

const TABS = ["ask", "library", "evals"] as const;
type Tab = (typeof TABS)[number];
const TAB_LABELS: Record<Tab, string> = { ask: "Ask", library: "Library", evals: "Evals" };
const tabFromHash = (): Tab => TABS.find((t) => t === location.hash.slice(1)) ?? "ask";

export function App() {
  const [tab, setTab] = useState<Tab>(tabFromHash);
  const [theme, setTheme] = useState(document.documentElement.dataset.theme!);
  const [status, setStatus] = useState<Status | null>(null);
  const [offline, setOffline] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const abort = useRef<AbortController | null>(null);

  const refresh = useCallback(async () => {
    try {
      setStatus(await api.status());
      setOffline(null);
    } catch (e) {
      setOffline((e as Error).message);
    }
  }, []);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 15_000);
    const onHash = () => {
      setTab(tabFromHash());
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", onHash);
    return () => {
      clearInterval(timer);
      window.removeEventListener("hashchange", onHash);
    };
  }, [refresh]);

  function toggleTheme() {
    const next = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("theme", next);
    setTheme(next);
  }

  // Conversation state lives here, so switching tabs doesn't lose it or stop an answer.
  async function submit(question: string) {
    const id = Date.now();
    const previous = turns.findLast((t) => t.route?.tool === "search_documents")?.question ?? null;
    const update = (change: (t: Turn) => Turn) => setTurns((all) => all.map((t) => (t.id === id ? change(t) : t)));
    const controller = new AbortController();
    abort.current = controller;
    setTurns((all) => [...all, { id, question, answer: "", hits: null, state: "working" }]);
    try {
      for await (const event of ask(question, previous, controller.signal)) {
        if (event.type === "route") update((t) => ({ ...t, route: event }));
        else if (event.type === "sources") update((t) => ({ ...t, hits: event.hits, searched: event.searched, keywordWeight: event.keyword_weight }));
        else if (event.type === "token") update((t) => ({ ...t, answer: t.answer + event.text }));
        else if (event.type === "done") update((t) => ({ ...t, timing: event, state: "done" }));
        else update((t) => ({ ...t, error: event.message, state: "done" }));
      }
      update((t) => (t.state === "working" ? { ...t, state: "done", error: "The connection closed early. Ask again." } : t));
    } catch (e) {
      const stopped = controller.signal.aborted;
      update((t) => ({ ...t, state: "done", stopped, error: stopped ? undefined : (e as Error).message }));
    }
  }

  return (
    <MotionConfig reducedMotion="user">
      <header className="bar">
        <a className="brand" href="#ask" aria-label="DocProof, go to Ask">
          <svg width="30" height="20" viewBox="0 0 30 20" aria-hidden>
            <circle cx="10" cy="10" r="10" fill="var(--bm25)" />
            <circle cx="20" cy="10" r="10" fill="var(--dense)" />
            <path d="M15 1.34a10 10 0 0 1 0 17.32a10 10 0 0 1 0-17.32z" fill="var(--hybrid)" />
          </svg>
          DocProof
        </a>
        <nav aria-label="Main">
          {TABS.map((t) => (
            <a key={t} href={`#${t}`} aria-current={t === tab ? "page" : undefined}>
              {TAB_LABELS[t]}
              {t === tab && <motion.span layoutId="tab" className="tab-line" transition={{ type: "spring", stiffness: 480, damping: 38 }} />}
            </a>
          ))}
        </nav>
        <div className="bar-end">
          {status && !DEMO && (
            <span className="model" title={status.problem ?? "Running locally through Ollama"}>
              <i className={status.ready ? "dot ok" : "dot bad"} aria-hidden />
              {status.ready ? status.chat_model : "Model not ready"}
            </span>
          )}
          <button className="icon-button" onClick={toggleTheme} aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}>
            {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
          </button>
        </div>
      </header>
      {DEMO && (
        <p className="demo-bar">
          <span><b>Recorded demo.</b> Real answers from DocProof running on a laptop, played back at their original speed.</span>
          <a href={REPO}>Get the code</a>
        </p>
      )}
      <AnimatePresence mode="wait" initial={false}>
        <motion.main
          key={tab}
          className={`page page-${tab}`}
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.16 }}
        >
          {tab === "ask" && (
            <Ask turns={turns} status={status} problem={offline ?? status?.problem ?? null} onSubmit={submit}
              onStop={() => abort.current?.abort()} onLibraryChange={refresh} />
          )}
          {tab === "library" && <Library onChange={refresh} />}
          {tab === "evals" && <Evals status={status} />}
        </motion.main>
      </AnimatePresence>
    </MotionConfig>
  );
}
