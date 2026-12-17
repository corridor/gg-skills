import type { BetterPlay } from "../api";
import { RoundText } from "./RoundText";
import { useArrival } from "./useArrival";

/** The two answers. Once one has the vote, each says how it was made. */
export function BetterAnswers({
  play,
  chosen,
  onChoose,
}: {
  play: BetterPlay;
  chosen: number | null;
  onChoose: (position: number) => void;
}) {
  return (
    <ol className="game-answers game-pair" aria-label="Answers">
      {play.answers.map((answer, i) => {
        const text = (
          <>
            <span className="game-key" aria-hidden="true">
              {i + 1}
            </span>
            {answer.by && (
              <span className="game-made">
                {answer.by === "skill" ? `With ${play.reveal?.skill.name}` : "Without a skill"}
              </span>
            )}
            <RoundText text={answer.text} />
            {play.favorite === i && <span className="game-badge">Your pick</span>}
          </>
        );
        return (
          // biome-ignore lint/suspicious/noArrayIndexKey: an answer's place never changes
          <li key={i}>
            {answer.by ? (
              <div className={`game-answer is-${answer.by}`}>{text}</div>
            ) : (
              <button
                type="button"
                className="game-answer"
                aria-pressed={chosen === i}
                onClick={() => onChoose(i)}
              >
                {text}
              </button>
            )}
          </li>
        );
      })}
    </ol>
  );
}

/** Which answer the skill wrote, what the skill is, and what everyone preferred. */
export function BetterVerdict({ play }: { play: BetterPlay }) {
  const heading = useArrival<HTMLHeadingElement>();
  const { reveal } = play;
  if (!reveal) return null;
  const { skill, liked_rate } = reveal;
  const liked = liked_rate === null ? null : Math.round(liked_rate * 100);
  const pickedSkill = play.favorite !== null && play.answers[play.favorite].by === "skill";
  return (
    <section className="game-verdict" aria-label="How this round ended">
      <h2 ref={heading} tabIndex={-1}>
        You picked the one {pickedSkill ? "with" : "without"} a skill
      </h2>
      <p>
        <a href={skill.url} target="_blank" rel="noreferrer">
          {skill.name}
        </a>{" "}
        is a skill that {skill.does}. Both answers are by {reveal.model}.
      </p>
      {liked !== null && (
        <>
          <p>{liked}% of players picked the one with the skill.</p>
          <span className="game-split" aria-hidden="true">
            <i style={{ width: `${liked}%` }} />
          </span>
        </>
      )}
    </section>
  );
}
