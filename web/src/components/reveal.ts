import { useEffect, useReducer, useRef, useState } from "react";

/** How long one letter takes to go from blurred and coloured to plain ink. It happens once per letter. */
export const SETTLE_MS = 1100;
/** Steady writing speed, in letters a second. */
const RATE = 75;
/** If the text arrives faster than that, write faster so the writing edge stays within this much of it. */
const MAX_LAG_MS = 900;

/** Animation is for people whose computer allows motion; tests and reduced-motion setups get the text at once. */
export function motionAllowed(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  return !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export type Reveal = {
  /** How many letters of the text are on screen. */
  shown: number;
  /** For each letter still settling, oldest first and ending at `shown`, how long it has been on screen (ms). */
  ages: number[];
};

type State = { shown: number; times: number[]; carry: number; last: number; running: boolean };

/**
 * Writes `text` out letter by letter at a steady pace, however unevenly it arrives. Whether it animates is decided
 * once, when the component mounts: text that was already there shows at once, and text that keeps growing keeps
 * being written even after its stream ends.
 */
export function useReveal(text: string, animate: boolean): Reveal {
  const [on] = useState(() => animate && motionAllowed());
  const state = useRef<State>({ shown: on ? 0 : text.length, times: [], carry: 0, last: 0, running: false });
  const textRef = useRef(text);
  textRef.current = text;
  const [, redraw] = useReducer((n: number) => n + 1, 0);

  const s = state.current;
  if (!on) s.shown = text.length;
  if (s.shown > text.length) {
    // The text was replaced by a shorter one: keep only what still exists.
    const gone = s.shown - text.length;
    s.times = s.times.slice(0, Math.max(0, s.times.length - gone));
    s.shown = text.length;
  }

  useEffect(() => {
    if (!on || state.current.running || state.current.shown >= text.length) return;
    const st = state.current;
    st.running = true;
    st.last = 0;
    let frame = 0;
    const tick = (now: number) => {
      const target = textRef.current.length;
      const dt = st.last ? now - st.last : 16;
      st.last = now;
      const backlog = target - st.shown;
      if (backlog > 0) {
        const rate = Math.max(RATE, backlog / (MAX_LAG_MS / 1000));
        st.carry += (rate * dt) / 1000;
        const n = Math.min(backlog, Math.floor(st.carry));
        st.carry -= n;
        // Spread this frame's letters across the frame, so each starts a little after the one before it.
        for (let k = 0; k < n; k++) st.times.push(now - dt + ((k + 1) * dt) / n);
        st.shown += n;
      } else st.carry = 0;
      while (st.times.length > 0 && now - st.times[0] >= SETTLE_MS) st.times.shift();
      redraw();
      if (st.shown < textRef.current.length || st.times.length > 0) frame = requestAnimationFrame(tick);
      else st.running = false;
    };
    frame = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(frame);
      st.running = false;
    };
  }, [on, text]);

  const now = typeof performance !== "undefined" ? performance.now() : 0;
  return { shown: s.shown, ages: s.times.map((t) => Math.max(0, now - t)) };
}

type Stop = [at: number, color: string];

// Accent, amber, plum, then the text's own colour (currentColor is the colour the letter would have anyway).
const STOPS: Stop[] = [
  [0, "var(--prism-1)"],
  [0.22, "var(--prism-1)"],
  [0.48, "var(--prism-2)"],
  [0.72, "var(--prism-3)"],
  [1, "currentColor"],
];

/** The colour a settling letter has at `p` (0 just written, 1 settled): accent, amber, plum, then its own ink. */
export function prismColor(p: number): string {
  if (p >= 1) return "currentColor";
  for (let i = 1; i < STOPS.length; i++) {
    const [at, color] = STOPS[i];
    if (p <= at) {
      const [from, prev] = STOPS[i - 1];
      const mix = Math.round(((p - from) / (at - from)) * 100);
      return `color-mix(in oklab, ${color} ${mix}%, ${prev})`;
    }
  }
  return "currentColor";
}

/** A settling letter's look, `age` ms after it appeared: faintly blurred and coloured, then sharp in its own ink. */
export function prismLook(age: number): { color: string; opacity: number; filter: string } {
  const p = Math.min(1, Math.max(0, age / SETTLE_MS));
  const blur = Math.max(0, 2.5 * (1 - p / 0.3));
  return {
    color: prismColor(p),
    opacity: Math.min(1, p / 0.18),
    filter: blur > 0 ? `blur(${blur.toFixed(2)}px)` : "none",
  };
}

export function prismStyle(age: number): string {
  const look = prismLook(age);
  return `color: ${look.color}; opacity: ${look.opacity.toFixed(3)}; filter: ${look.filter}`;
}
