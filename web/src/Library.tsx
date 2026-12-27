import { FileText, Trash2, Upload } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, DEMO, type Doc, type UserCase } from "./api";
import { Notice } from "./ui";

const size = (bytes: number) => (bytes < 1e6 ? `${Math.max(1, Math.round(bytes / 1e3))} KB` : `${(bytes / 1e6).toFixed(1)} MB`);

export function Library({ onChange }: { onChange: () => void }) {
  const [docs, setDocs] = useState<Doc[] | null>(null);
  const [cases, setCases] = useState<UserCase[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [confirming, setConfirming] = useState<number | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const indexing = docs?.some((d) => d.status === "indexing") ?? false;

  const load = useCallback(async () => {
    try {
      const [d, c] = await Promise.all([api.documents(), api.cases()]);
      setDocs(d);
      setCases(c);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => void load(), [load]);
  useEffect(() => {
    if (!indexing) {
      onChange();
      return;
    }
    const timer = setInterval(load, 700);
    return () => clearInterval(timer);
  }, [indexing, load, onChange]);

  async function act(work: () => Promise<unknown>) {
    setError(null);
    try {
      await work();
    } catch (e) {
      setError((e as Error).message);
    }
    await load();
    onChange();
  }

  const upload = (files: FileList) =>
    act(async () => {
      const failures: string[] = [];
      for (const file of files) await api.upload(file).catch((e: Error) => failures.push(e.message));
      if (failures.length) throw new Error(failures.join(" "));
    });

  return (
    <>
      <div className="page-head">
        <h1>Library</h1>
        {!DEMO && <button className="secondary" onClick={() => act(api.loadSamples)} disabled={indexing}>Load sample documents</button>}
      </div>
      {error && <Notice>{error}</Notice>}
      {DEMO ? <p className="muted">Eight documents about a fictional company. In the app itself, you add your own PDF, Markdown or text files here.</p> : <button className={dragging ? "drop over" : "drop"} onClick={() => input.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); if (e.dataTransfer.files.length) upload(e.dataTransfer.files); }}>
        <Upload size={22} aria-hidden />
        <span>Drop files here or <u>choose files</u></span>
        <small>PDF, Markdown or text. Files stay on this computer.</small>
      </button>}
      <input ref={input} type="file" multiple hidden accept=".pdf,.md,.txt"
        onChange={(e) => { if (e.target.files?.length) upload(e.target.files); e.target.value = ""; }} />

      <ul className="docs">
        <AnimatePresence initial={false}>
          {docs?.map((d) => (
            <motion.li key={d.id} layout initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0, x: -20 }}>
              <FileText size={18} aria-hidden />
              <div className="doc-name">
                <b>{d.name}</b>
                {d.status === "failed" ? <small className="bad-text">Not indexed. {d.error}</small>
                  : d.status === "indexing" ? <small>Indexing {d.done} of {d.total} passages</small>
                  : <small>{d.total} {d.total === 1 ? "passage" : "passages"}, {size(d.bytes)}</small>}
                {d.status === "indexing" && (
                  <div className="progress"><motion.i animate={{ scaleX: d.total ? d.done / d.total : 0 }} transition={{ duration: 0.4 }} /></div>
                )}
              </div>
              {DEMO ? null : confirming === d.id ? (
                <span className="row">
                  <button className="danger small" autoFocus onClick={() => act(() => api.deleteDocument(d.id))}>Delete</button>
                  <button className="quiet" onClick={() => setConfirming(null)}>Keep</button>
                </span>
              ) : (
                <button className="icon-button" aria-label={`Delete ${d.name}`} onClick={() => setConfirming(d.id)}><Trash2 size={17} /></button>
              )}
            </motion.li>
          ))}
        </AnimatePresence>
      </ul>
      {docs?.length === 0 && <p className="muted">No documents yet. Upload some, or load the samples to try things out.</p>}

      {cases.length > 0 && (
        <section>
          <h2>Your test cases</h2>
          <p className="muted">Scored in every eval run while their documents are in the library.</p>
          <ul className="docs">
            {cases.map((c) => (
              <li key={c.id}>
                <div className="doc-name">
                  <b>{c.question}</b>
                  <small>{c.relevant.map(([doc, heading]) => heading || doc).join(", ")}</small>
                </div>
                <button className="icon-button" aria-label={`Delete test case: ${c.question}`} onClick={() => act(() => api.deleteCase(c.id))}><Trash2 size={17} /></button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
