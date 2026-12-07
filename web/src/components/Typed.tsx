import { type ReactNode, useEffect, useState } from "react";
import { motionAllowed, prismLook, SETTLE_MS, useReveal } from "./reveal";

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

/** How long a looping line stays fully written, then how long it takes to fade before it is written again. */
const HOLD_MS = 500;
const FADE_MS = 250;
/** Matches the writing speed in `useReveal`, to know when a short line has finished. */
const LETTERS_PER_S = 75;

/**
 * A short status line ("Thinking") that keeps writing itself the same way answers are written: letters appear one by
 * one in prism colours and settle into plain ink, hold, fade, and the line is written again. Screen readers hear the
 * line once; with reduced motion it is plain text.
 */
export function PrismLoop({ text }: { text: string }) {
  const [moving] = useState(motionAllowed);
  const [round, setRound] = useState(0);
  const [fading, setFading] = useState(false);
  // biome-ignore lint/correctness/useExhaustiveDependencies: each round schedules the next one
  useEffect(() => {
    if (!moving) return;
    const written = (text.length / LETTERS_PER_S) * 1000 + SETTLE_MS + HOLD_MS;
    const fade = setTimeout(() => setFading(true), written);
    const again = setTimeout(() => {
      setFading(false);
      setRound((n) => n + 1);
    }, written + FADE_MS);
    return () => {
      clearTimeout(fade);
      clearTimeout(again);
    };
  }, [moving, text, round]);
  return (
    <>
      <span className="sr-only">{text}</span>
      <span aria-hidden="true" className={fading ? "prism-loop fading" : "prism-loop"}>
        <Typed key={round} text={text} animate={moving} />
      </span>
    </>
  );
}

/** One slow breath of the line, how long the colours take to drift round once, and how long the colours ease in. */
const BREATH_MS = 2600;
const DRIFT_MS = 6000;
const EASE_IN_MS = 700;
const HUES = ["var(--prism-1)", "var(--prism-2)", "var(--prism-3)"];

/** A point `x` (0 to 1, wrapping) on the loop accent → amber → plum → accent. */
function prismHue(x: number): string {
  const at = (((x % 1) + 1) % 1) * HUES.length;
  const i = Math.floor(at);
  const mix = Math.round((at - i) * 100);
  return `color-mix(in oklab, ${HUES[(i + 1) % HUES.length]} ${mix}%, ${HUES[i]})`;
}

export type BreathLook = { color: string; opacity: number; filter: string };

/**
 * Each letter's look `t` ms after a line of `length` letters was written: the line wears a soft prism gradient that
 * slowly drifts, and a gentle wave runs along it, each letter fading to a whisper and coming back.
 */
export function breathLooks(length: number, t: number): BreathLook[] {
  const ease = Math.min(1, t / EASE_IN_MS);
  return Array.from({ length }, (_, i) => {
    const along = length > 1 ? i / (length - 1) : 0;
    // 1 at full ink, 0 at the bottom of the breath; the wave reaches later letters a little later
    const breath = 0.5 + 0.5 * Math.cos(2 * Math.PI * (t / BREATH_MS - along * 0.45));
    const low = (1 - breath) * ease;
    const tint = Math.round(ease * 85);
    return {
      color: `color-mix(in oklab, ${prismHue(along * 0.55 + t / DRIFT_MS)} ${tint}%, currentColor)`,
      opacity: 1 - 0.6 * low,
      filter: low > 0.5 ? `blur(${((low - 0.5) * 1.2).toFixed(2)}px)` : "none",
    };
  });
}

/**
 * A short status line ("Thinking") that is written once the way answers are written, letter by letter in prism
 * colours, and then stays and breathes: a drifting prism gradient, letters softly fading and coming back. Screen
 * readers hear the line once; with reduced motion it is plain text.
 */
export function PrismSweep({ text }: { text: string }) {
  const [moving] = useState(motionAllowed);
  const [written, setWritten] = useState(!moving);
  const [t, setT] = useState(0);
  useEffect(() => {
    if (!moving) return;
    const done = setTimeout(() => setWritten(true), (text.length / LETTERS_PER_S) * 1000 + SETTLE_MS);
    return () => clearTimeout(done);
  }, [moving, text]);
  useEffect(() => {
    if (!moving || !written) return;
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      setT(now - start);
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [moving, written]);
  const looks = moving && written ? breathLooks(text.length, t) : [];
  return (
    <>
      <span className="sr-only">{text}</span>
      <span aria-hidden="true">
        {!written ? (
          <Typed text={text} animate />
        ) : moving ? (
          [...text].map((ch, i) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: letters of a fixed line
            <span key={i} style={looks[i]}>
              {ch}
            </span>
          ))
        ) : (
          text
        )}
      </span>
    </>
  );
}
