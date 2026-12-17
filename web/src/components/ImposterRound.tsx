import type { ReactNode } from "react";
import type { GameAnswer, ImposterPlay } from "../api";
import { Face, Stars } from "./Crew";
import { RoundText } from "./RoundText";
import { useArrival } from "./useArrival";

/** Who made an answer, once the round is over. */
function By({ answer, model }: { answer: GameAnswer; model?: string }) {
  const { credit } = answer;
  let by: ReactNode = "Person";
  if (answer.by === "ai") by = model ? `AI made this (${model})` : "AI made this";
  else if (credit) {
    by = (
      <>
        <a href={credit.url} target="_blank" rel="noreferrer">
          {credit.author}, {credit.year}
        </a>{" "}
        <a className="game-license" href={credit.license_url} target="_blank" rel="noreferrer">
          {credit.license}
        </a>
      </>
    );
  }
  return (
    <p className="game-by">
      <Face kind={answer.by ?? "person"} /> <span>{by}</span>
    </p>
  );
}

/** The five answers. One that was guessed wrong is turned over; at the end all of them are. */
export function ImposterAnswers({
  play,
  chosen,
  onChoose,
  turned,
}: {
  play: ImposterPlay;
  chosen: number | null;
  onChoose: (position: number) => void;
  /** The answers that turned over in this visit, so only those play their turn. */
  turned: "all" | number | null;
}) {
  return (
    <ol className="game-answers" aria-label="Answers">
      {play.answers.map((answer, i) => {
        const turning = turned === "all" || turned === i ? " turning" : "";
        const text = (
          <>
            <span className="game-key" aria-hidden="true">
              {i + 1}
            </span>
            <RoundText text={answer.text} />
          </>
        );
        return (
          // biome-ignore lint/suspicious/noArrayIndexKey: an answer's place never changes
          <li key={i}>
            {answer.by === null ? (
              <button
                type="button"
                className="game-answer"
                aria-pressed={chosen === i}
                onClick={() => onChoose(i)}
              >
                {text}
              </button>
            ) : play.done ? (
              <div className={`game-answer is-${answer.by}${turning}`}>
                {text}
                <By answer={answer} model={play.reveal?.model} />
              </div>
            ) : (
              // the badge sits on the card's edge, so turning it over moves nothing
              <div className="game-answer is-person">
                {text}
                <span className={`game-badge${turning}`}>
                  <Face kind="person" /> Person
                </span>
              </div>
            )}
          </li>
        );
      })}
    </ol>
  );
}

const VERDICTS = ["The AI fooled you", "Got it, just in time", "First try!"];

/** How the round ended, and which skill the AI had. */
export function ImposterVerdict({ play }: { play: ImposterPlay }) {
  const heading = useArrival<HTMLHeadingElement>();
  const { reveal } = play;
  if (!reveal) return null;
  const skill = (
    <a href={reveal.skill.url} target="_blank" rel="noreferrer">
      {reveal.skill.name}
    </a>
  );
  return (
    <section className="game-verdict" aria-label="How this round ended">
      <div className="game-verdict-top">
        <h2 ref={heading} tabIndex={-1}>
          {VERDICTS[play.stars ?? 0]}
        </h2>
        <Stars stars={play.stars ?? 0} of={play.max_stars} />
      </div>
      {reveal.first_try_rate !== null && (
        <p>
          {Math.round(reveal.first_try_rate * 100)}% of players caught it first try. Pure luck would be 20%.
        </p>
      )}
      <p>
        {reveal.with_skill ? (
          <>
            This AI had help from {skill}, a skill that {reveal.skill.does}.
          </>
        ) : (
          <>
            This AI had no help. Some players got one that used {skill}, a skill that {reveal.skill.does}.
          </>
        )}
      </p>
    </section>
  );
}
