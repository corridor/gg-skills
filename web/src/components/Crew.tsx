import { STARS_PER_ROUND } from "../game";

/** Imposter's two faces: a round one for a person, a square yellow one for the AI. */
export function Face({ kind }: { kind: "person" | "ai" }) {
  return (
    <svg className={`face face-${kind}`} viewBox="0 0 32 32" aria-hidden="true">
      {kind === "ai" ? (
        <>
          <rect className="face-head" x="2" y="2" width="28" height="28" rx="8" />
          <g className="face-eyes">
            <rect x="9" y="11" width="4" height="4" rx="1" />
            <rect x="19" y="11" width="4" height="4" rx="1" />
          </g>
          <path className="face-mouth" d="M10.5 21.5h11" />
        </>
      ) : (
        <>
          <circle className="face-head" cx="16" cy="16" r="14" />
          <g className="face-eyes">
            <circle cx="11.5" cy="13.5" r="1.8" />
            <circle cx="20.5" cy="13.5" r="1.8" />
          </g>
          <path className="face-mouth" d="M10.5 19.5q5.5 5 11 0" />
        </>
      )}
    </svg>
  );
}

/** Five in a row with the AI among them, for the top of the game. */
export function Crew() {
  return (
    <div className="crew" aria-hidden="true">
      <Face kind="person" />
      <Face kind="person" />
      <Face kind="person" />
      <Face kind="ai" />
      <Face kind="person" />
    </div>
  );
}

export function Flame() {
  return (
    <svg className="flame" width="14" height="16" viewBox="0 0 14 16" aria-hidden="true">
      <path d="M7.4.5c.5 2.6-.5 3.8-1.7 5.2C4.6 7 3.3 8.3 3.3 10.3c-.8-.5-1.2-1.3-1.3-2.3C.8 9.1.5 10.2.5 11 .5 13.8 3.3 15.5 7 15.5s6.5-1.8 6.5-5C13.5 6 9.7 4.8 7.4.5z" />
    </svg>
  );
}

export function Star({ on = true }: { on?: boolean }) {
  return (
    <svg className={on ? "star on" : "star"} viewBox="0 0 24 24" aria-hidden="true">
      <path d="M12 2.6l2.8 5.9 6.4.8-4.7 4.5 1.2 6.4L12 17.1l-5.7 3.1 1.2-6.4L2.8 9.3l6.4-.8z" />
    </svg>
  );
}

/** A round's three stars. */
export function Stars({ stars }: { stars: number }) {
  return (
    <span className="stars" role="img" aria-label={`${stars} of ${STARS_PER_ROUND} stars`}>
      {Array.from({ length: STARS_PER_ROUND }, (_, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: the stars are positions
        <Star key={i} on={i < stars} />
      ))}
    </span>
  );
}

/** One dot per try left. */
export function TriesLeft({ left, of }: { left: number; of: number }) {
  return (
    <span className="tries" role="img" aria-label={`${left} of ${of} tries left`}>
      {Array.from({ length: of }, (_, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: the dots are positions
        <i key={i} className={i < left ? undefined : "used"} />
      ))}
    </span>
  );
}
