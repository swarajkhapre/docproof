import { motion } from "motion/react";
import type { Hit } from "./api";

const W = 340;
const ROW = 26;
const TOP = 30;
const DEPTH = 8; // Ranks below this share the last row.

const row = (rank: number) => TOP + (Math.min(rank, DEPTH) - 1) * ROW * 0.72;

/** Shows how each passage's keyword rank and vector rank combine into its final rank. */
export function Fusion({ hits, active, onActive }: { hits: Hit[]; active: number | null; onActive: (id: number | null) => void }) {
  const height = TOP + (DEPTH - 1) * ROW * 0.72 + 16;
  const center = (rank: number) => TOP + (rank - 1) * ((height - TOP - 16) / Math.max(hits.length - 1, 1));
  const describe = (r: number | null) => (r == null ? "not found" : `rank ${r}`);

  return (
    <svg className="fusion" viewBox={`0 0 ${W} ${height}`} role="img"
      aria-label={hits.map((h) => `Source ${h.rank}: keyword ${describe(h.bm25_rank)}, meaning ${describe(h.dense_rank)}`).join(". ")}>
      <text x="0" y="12">Keyword</text>
      <text x={W / 2} y="12" textAnchor="middle">Merged</text>
      <text x={W} y="12" textAnchor="end">Meaning</text>
      {hits.map((h, i) => {
        const y = center(h.rank);
        const dim = active !== null && active !== h.chunk_id;
        const sides = [
          { key: "bm25", rank: h.bm25_rank, x: 26, end: W / 2 - 13 },
          { key: "dense", rank: h.dense_rank, x: W - 26, end: W / 2 + 13 },
        ];
        return (
          <motion.g key={h.chunk_id} animate={{ opacity: dim ? 0.18 : 1 }} transition={{ duration: 0.15 }}
            onMouseEnter={() => onActive(h.chunk_id)} onMouseLeave={() => onActive(null)}>
            {sides.map(({ key, rank, x, end }) => {
              if (rank == null) return null;
              const from = row(rank);
              const mid = (x + end) / 2;
              const label = rank > DEPTH ? `${DEPTH}+` : rank;
              return (
                <g key={key}>
                  <motion.path d={`M${x} ${from} C${mid} ${from} ${mid} ${y} ${end} ${y}`} fill="none" stroke={`var(--${key})`} strokeWidth="2" strokeLinecap="round"
                    initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.55, delay: 0.08 * i, ease: "easeInOut" }} />
                  <circle cx={x} cy={from} r="4" fill={`var(--${key})`} stroke="var(--page)" strokeWidth="2" />
                  <text className="rank" x={key === "bm25" ? x - 9 : x + 9} y={from + 4} textAnchor={key === "bm25" ? "end" : "start"}>{label}</text>
                </g>
              );
            })}
            <motion.g initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.08 * i + 0.4 }}>
              <circle cx={W / 2} cy={y} r="11" fill="var(--hybrid)" />
              <text className="merged" x={W / 2} y={y + 4} textAnchor="middle">{h.rank}</text>
            </motion.g>
          </motion.g>
        );
      })}
    </svg>
  );
}
