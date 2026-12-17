import { useCallback, useEffect, useRef, useState } from "react";

/** The story before a player's first game, and how long each line stays. */
const LINES: [text: string, ms: number][] = [
  ["The year is 2035.", 3000],
  ["AI runs the world, and AI imposters are everywhere.", 4200],
  ["The human race is trusting you to find them.", 4200],
];

/** One line at a time, each fading in and out over the whole screen. A press goes to the next. */
export function Prologue({ onDone }: { onDone: () => void }) {
  const [at, setAt] = useState(0);
  const screen = useRef<HTMLButtonElement>(null);
  const [text, ms] = LINES[at];

  const next = useCallback(() => {
    if (at + 1 < LINES.length) setAt(at + 1);
    else onDone();
  }, [at, onDone]);
  useEffect(() => {
    const timer = setTimeout(next, ms);
    return () => clearTimeout(timer);
  }, [next, ms]);
  useEffect(() => screen.current?.focus(), []);

  return (
    <div className="game">
      <button ref={screen} type="button" className="prologue" onClick={next}>
        <span key={at} aria-live="polite" style={{ animationDuration: `${ms}ms` }}>
          {text}
        </span>
      </button>
    </div>
  );
}
