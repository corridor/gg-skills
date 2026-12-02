import type { Choice } from "../api";

type Props = { onVote: (choice: Choice) => void; disabled: boolean };

const OPTIONS: [Choice, string][] = [
  ["a", "A is better"],
  ["tie", "Tie"],
  ["bad", "Both bad"],
  ["b", "B is better"],
];

export function VoteBar({ onVote, disabled }: Props) {
  return (
    <div className="vote-bar">
      <span className="vote-prompt">Which is better?</span>
      {OPTIONS.map(([choice, label]) => (
        <button
          key={choice}
          type="button"
          className="vote-btn"
          disabled={disabled}
          onClick={() => onVote(choice)}
        >
          {label}
        </button>
      ))}
    </div>
  );
}
