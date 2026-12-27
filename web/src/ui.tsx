import { CircleAlert } from "lucide-react";
import { animate, motion, useReducedMotion } from "motion/react";
import { useEffect, useState, type ReactNode } from "react";

export const TOOL_NAMES: Record<string, string> = {
  search_documents: "Search",
  calculate: "Calculator",
  list_documents: "List files",
  summarise_document: "Summarise",
  reply_directly: "Direct reply",
};

export const percent = (value: number | null | undefined) => (value == null ? "–" : `${Math.round(value * 100)}%`);

export function duration(ms: number | null | undefined): string {
  if (ms == null) return "–";
  if (ms < 10) return `${ms.toFixed(1)} ms`;
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  return `${Math.floor(ms / 60_000)} min ${Math.round((ms % 60_000) / 1000)} s`;
}

export function Notice({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <motion.div className="notice" role="alert" initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }}>
      <CircleAlert size={18} aria-hidden />
      <span>{children}</span>
      {action}
    </motion.div>
  );
}

export function Segmented<T extends string>(props: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
  disabled?: boolean;
}) {
  return (
    <div className="segmented" role="radiogroup" aria-label={props.label}>
      {props.options.map((o) => (
        <button
          key={o.value}
          role="radio"
          aria-checked={o.value === props.value}
          disabled={props.disabled}
          onClick={() => props.onChange(o.value)}
        >
          {o.value === props.value && (
            <motion.span layoutId={`seg-${props.label}`} className="segmented-thumb" transition={{ type: "spring", stiffness: 500, damping: 40 }} />
          )}
          <span>{o.label}</span>
        </button>
      ))}
    </div>
  );
}

/** Counts up to a percentage once, then follows changes. */
export function CountUp({ value }: { value: number }) {
  const reduced = useReducedMotion();
  const [shown, setShown] = useState(reduced ? value : 0);
  useEffect(() => {
    if (reduced) return setShown(value);
    const controls = animate(0, value, { duration: 0.9, ease: [0.2, 0.8, 0.2, 1], onUpdate: setShown });
    return () => controls.stop();
  }, [value, reduced]);
  return <>{Math.round(shown * 100)}%</>;
}
