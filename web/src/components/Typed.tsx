import type { ReactNode } from "react";
import { prismLook, useReveal } from "./reveal";

/**
 * The part of `text` from `start` to `end` as it is being written: letters that have settled as plain text, then
 * the newest letters with their settling look, and nothing yet for letters still to come.
 */
export function typedRange(
  text: string,
  shown: number,
  ages: number[],
  start = 0,
  end = text.length,
): ReactNode[] {
  const settledTo = shown - ages.length;
  const out: ReactNode[] = [];
  const plainEnd = Math.min(end, settledTo);
  if (plainEnd > start) out.push(text.slice(start, plainEnd));
  for (let i = Math.max(start, settledTo); i < Math.min(end, shown); i++) {
    out.push(
      <span key={i} style={prismLook(ages[i - settledTo])}>
        {text[i]}
      </span>,
    );
  }
  return out;
}

/** A line of plain text written out letter by letter, when `animate` is set as it first appears. */
export function Typed({ text, animate }: { text: string; animate: boolean }) {
  const { shown, ages } = useReveal(text, animate);
  return <>{typedRange(text, shown, ages)}</>;
}
