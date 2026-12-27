import { motion } from "motion/react";
import { useState } from "react";
import type { Mode } from "./api";
import { CountUp, percent, TOOL_NAMES } from "./ui";

export const MODES: { key: Mode; label: string }[] = [
  { key: "bm25", label: "Keyword (BM25)" },
  { key: "dense", label: "Meaning (vectors)" },
  { key: "hybrid", label: "Hybrid" },
];

/** One headline score, drawn as a ring that fills to the percentage. */
export function Score({ label, score, note, delta }: { label: string; score: number | null | undefined; note: string; delta?: number | null }) {
  const known = score != null;
  const points = delta == null ? 0 : Math.round(delta * 100);
  return (
    <div className="score">
      <div className="ring">
        <svg viewBox="0 0 88 88" aria-hidden>
          <circle cx="44" cy="44" r="38" className="ring-track" />
          {known && score > 0 && (
            <motion.circle cx="44" cy="44" r="38" className="ring-fill" transform="rotate(-90 44 44)"
              initial={{ pathLength: 0 }} animate={{ pathLength: score }} transition={{ duration: 0.9, ease: [0.2, 0.8, 0.2, 1] }} />
          )}
        </svg>
        <p className="score-value">{known ? <CountUp value={score} /> : "–"}</p>
      </div>
      <div>
        <h3>{label}</h3>
        <p className="score-note">
          {note}
          {points !== 0 && <span className="delta">{points > 0 ? "+" : "−"}{Math.abs(points)} pts since last run</span>}
        </p>
      </div>
    </div>
  );
}

export interface Group {
  label: string;
  note?: string;
  values: Record<Mode, number>;
}

/** Grouped columns for the three retrieval modes, with a table view of the same numbers. */
export function ModeChart({ title, subtitle, groups }: { title: string; subtitle: string; groups: Group[] }) {
  const [table, setTable] = useState(false);
  const [active, setActive] = useState<number | null>(null);
  return (
    <figure className="card chart">
      <figcaption>
        <div>
          <h2>{title}</h2>
          <p className="muted">{subtitle}</p>
        </div>
        <button className="quiet" onClick={() => setTable(!table)}>{table ? "Show chart" : "Show table"}</button>
      </figcaption>
      {table ? (
        <table>
          <thead><tr><th></th>{MODES.map((m) => <th key={m.key}>{m.label}</th>)}</tr></thead>
          <tbody>
            {groups.map((g) => (
              <tr key={g.label}><th>{g.label}</th>{MODES.map((m) => <td key={m.key}>{percent(g.values[m.key])}</td>)}</tr>
            ))}
          </tbody>
        </table>
      ) : (
        <>
          <ul className="legend">{MODES.map((m) => <li key={m.key}><i style={{ background: `var(--${m.key})` }} />{m.label}</li>)}</ul>
          <div className="plot">
            {[100, 50, 0].map((t) => <span key={t} className="grid-line" style={{ bottom: `${t}%` }}><small>{t}%</small></span>)}
            <div className="groups">
              {groups.map((g, gi) => (
                <div key={g.label} className="group" tabIndex={0} aria-label={`${g.label}: ${MODES.map((m) => `${m.label} ${percent(g.values[m.key])}`).join(", ")}`}
                  onMouseEnter={() => setActive(gi)} onMouseLeave={() => setActive(null)} onFocus={() => setActive(gi)} onBlur={() => setActive(null)}>
                  {MODES.map((m, mi) => (
                    <div key={m.key} className="col">
                      <motion.i style={{ background: `var(--${m.key})`, height: `${g.values[m.key] * 100}%` }}
                        initial={{ scaleY: 0 }} animate={{ scaleY: 1 }} transition={{ duration: 0.55, delay: 0.05 * gi + 0.04 * mi, ease: [0.2, 0.8, 0.2, 1] }} />
                      {m.key === "hybrid" && active !== gi && <small style={{ bottom: `${g.values[m.key] * 100}%` }}>{Math.round(g.values[m.key] * 100)}</small>}
                    </div>
                  ))}
                  {active === gi && (
                    <div className="tip" role="presentation">
                      <b>{g.label}</b>
                      {MODES.map((m) => <span key={m.key}><i style={{ background: `var(--${m.key})` }} />{m.label}<em>{percent(g.values[m.key])}</em></span>)}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
          <div className="axis">{groups.map((g) => <span key={g.label}>{g.label}{g.note && <small>{g.note}</small>}</span>)}</div>
        </>
      )}
    </figure>
  );
}

/** Expected tool against chosen tool. A perfect router fills only the diagonal. */
export function Confusion({ data }: { data: Record<string, Record<string, number>> }) {
  const tools = Object.keys(TOOL_NAMES);
  return (
    <div className="scroll-x">
      <table className="confusion">
        <thead>
          <tr><th>Should use</th>{tools.map((t) => <th key={t}>{TOOL_NAMES[t]}</th>)}</tr>
        </thead>
        <tbody>
          {tools.filter((t) => data[t]).map((expected) => {
            const total = Object.values(data[expected]).reduce((a, b) => a + b, 0);
            return (
              <tr key={expected}>
                <th>{TOOL_NAMES[expected]}</th>
                {tools.map((got) => {
                  const n = data[expected][got] ?? 0;
                  return (
                    <td key={got} title={`${TOOL_NAMES[expected]} questions sent to ${TOOL_NAMES[got]}: ${n} of ${total}`}>
                      <motion.span className={n ? (n / total > 0.45 ? "cell strong" : "cell") : "cell none"} style={{ "--share": `${Math.round(15 + (n / total) * 85)}%` } as React.CSSProperties}
                        initial={{ opacity: 0, scale: 0.85 }} animate={{ opacity: 1, scale: 1 }} transition={{ duration: 0.25 }}>{n || ""}</motion.span>
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
