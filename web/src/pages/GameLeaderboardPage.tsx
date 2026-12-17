import { useCallback, useEffect, useState } from "react";
import { Link, useOutletContext } from "react-router";
import type { ShellContext } from "../App";
import { ApiError, type GameBoard, type GameRow, getGameBoard } from "../api";
import { Crew, Flame } from "../components/Crew";
import { Level } from "../components/Level";
import { days } from "../game";

const points = (n: number) => n.toLocaleString("en-US");

const Streak = ({ row }: { row: GameRow }) => (
  <span className="board-streak">
    <Flame /> {row.streak}
    <span className="sr-only"> {row.streak === 1 ? "day" : "days"} in a row</span>
  </span>
);

const Player = ({ row }: { row: GameRow }) => (
  <span className="board-player">
    <span className="board-name">{row.name}</span>
    {row.you && <small>You</small>}
  </span>
);

/** The week's first three, on their steps. */
function Podium({ rows }: { rows: GameRow[] }) {
  return (
    <ol className="podium">
      {rows.map((row) => (
        <li key={row.rank} className={`place-${row.rank}`}>
          <Player row={row} />
          <Level name={row.level} />
          <span className="podium-step">
            <span className="podium-rank">{row.rank}</span>
            <span className="board-points">
              {points(row.points)}
              <span className="sr-only"> points</span>
            </span>
            <Streak row={row} />
          </span>
        </li>
      ))}
    </ol>
  );
}

export function GameLeaderboardPage() {
  const { me, meReady } = useOutletContext<ShellContext>();
  const [board, setBoard] = useState<GameBoard | null>(null);
  const [problem, setProblem] = useState<"none" | "failed" | null>(null);

  const load = useCallback(() => {
    setProblem(null);
    getGameBoard()
      .then(setBoard)
      .catch((e) => setProblem(e instanceof ApiError && e.code === "no_puzzle" ? "none" : "failed"));
  }, []);
  useEffect(load, [load]);

  const rest = board?.rows.slice(3) ?? [];
  return (
    <div className="game game-board">
      <header className="board-head">
        <h1>Leaderboard</h1>
        {board && <p>This week{board.days_left > 0 && <span>{days(board.days_left)} left</span>}</p>}
      </header>
      {problem ? (
        <div className="board-error" role="alert">
          <span>
            {problem === "none" ? "The first rounds are on their way." : "Couldn't load the leaderboard."}
          </span>
          {problem === "failed" && (
            <button type="button" className="btn-outlined" onClick={load}>
              Try again
            </button>
          )}
        </div>
      ) : !board ? (
        <p className="muted" role="status">
          Loading…
        </p>
      ) : (
        <>
          {board.rows.length === 0 ? (
            <div className="game-empty">
              <Crew />
              <p>
                Nobody is on it yet this week. <Link to="/">Be the first</Link>
              </p>
            </div>
          ) : (
            <Podium rows={board.rows.slice(0, 3)} />
          )}
          {rest.length > 0 && (
            <ol className="game-rows" start={4}>
              {rest.map((row, i) => (
                <li
                  key={row.rank}
                  value={row.rank}
                  className={
                    [row.you && "you", i > 0 && row.rank > rest[i - 1].rank + 1 && "after-gap"]
                      .filter(Boolean)
                      .join(" ") || undefined
                  }
                >
                  <span className="board-rank">{row.rank}</span>
                  <span className="board-who">
                    <Player row={row} />
                    <Level name={row.level} />
                  </span>
                  <Streak row={row} />
                  <span className="board-points">
                    {points(row.points)}
                    <span className="sr-only"> points</span>
                  </span>
                </li>
              ))}
            </ol>
          )}
          <ul className="levels" aria-label="Levels, and the points each one takes">
            {board.levels.map((level) => (
              <li key={level.name}>
                <Level name={level.name} />
                {points(level.points)}
              </li>
            ))}
          </ul>
        </>
      )}
      {meReady && !me?.name && (
        <p className="game-signin">
          <Link to="/signin" state={{ from: "/leaderboard" }}>
            {me ? "Choose a name" : "Sign in"}
          </Link>{" "}
          to join the leaderboard.
        </p>
      )}
    </div>
  );
}
