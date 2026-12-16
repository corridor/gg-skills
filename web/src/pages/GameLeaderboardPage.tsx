import { useCallback, useEffect, useState } from "react";
import { Link, useOutletContext } from "react-router";
import type { ShellContext } from "../App";
import { ApiError, type GameBoard, type GameRow, GITHUB_LOGIN_URL, getGameBoard } from "../api";
import { Crew, Flame, Star } from "../components/Crew";
import { clock, days } from "../game";

type BoardRow = Pick<GameRow, "rank" | "login" | "streak" | "you"> & Partial<GameRow>;

export function GameLeaderboardPage() {
  const { me, meReady } = useOutletContext<ShellContext>();
  const [board, setBoard] = useState<GameBoard | null>(null);
  const [problem, setProblem] = useState<"none" | "failed" | null>(null);
  const [tab, setTab] = useState<"today" | "streaks">("today");

  const load = useCallback(() => {
    setProblem(null);
    getGameBoard()
      .then(setBoard)
      .catch((e) => setProblem(e instanceof ApiError && e.code === "no_puzzle" ? "none" : "failed"));
  }, []);
  useEffect(load, [load]);

  const rows: BoardRow[] = board ? (tab === "today" ? board.today : board.streaks) : [];
  return (
    <div className="game game-board">
      <div className="game-question">
        <h1>Leaderboard</h1>
        <p>
          {tab === "today"
            ? `${board ? `Imposter #${board.number}. ` : ""}Most stars first, then the fastest time.`
            : "Most days in a row with all five rounds played."}
        </p>
      </div>
      <fieldset className="appearance-toggle">
        <legend className="sr-only">Show</legend>
        {(["today", "streaks"] as const).map((t) => (
          <button
            key={t}
            type="button"
            className={t === tab ? "appearance-btn active" : "appearance-btn"}
            aria-pressed={t === tab}
            onClick={() => setTab(t)}
          >
            {t === "today" ? "Today" : "Streaks"}
          </button>
        ))}
      </fieldset>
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
      ) : rows.length === 0 ? (
        <div className="game-empty">
          <Crew />
          <p>
            {tab === "today" ? "Nobody has finished today's rounds yet." : "No streaks yet."}{" "}
            <Link to="/">Be the first</Link>
          </p>
        </div>
      ) : (
        <ol className="game-rows">
          {rows.map((row) => (
            <li key={row.login} className={row.you ? "you" : undefined}>
              <span className="game-rank">{row.rank}</span>
              <span className="game-player">
                {row.login}
                {row.you && <small> You</small>}
                {row.rounds && (
                  <span className="game-row-streak">
                    <span className="round-dots" aria-hidden="true">
                      {row.rounds.map((stars, i) => (
                        // biome-ignore lint/suspicious/noArrayIndexKey: the dots are rounds
                        <i key={i} className={`dot-${stars}`} />
                      ))}
                    </span>
                    <Flame /> {days(row.streak)}
                  </span>
                )}
              </span>
              {row.stars === undefined ? (
                <span className="game-time">
                  <Flame /> {days(row.streak)}
                </span>
              ) : (
                <>
                  <span className="game-row-stars">
                    <Star />
                    {row.stars}
                    <span className="sr-only"> stars</span>
                  </span>
                  <span className="game-time">{clock(row.time_ms ?? 0)}</span>
                </>
              )}
            </li>
          ))}
        </ol>
      )}
      {meReady && !me && (
        <p className="game-signin">
          <a href={GITHUB_LOGIN_URL}>Sign in with GitHub</a> to appear here under your GitHub name. What
          you've already played in this browser comes with you.
        </p>
      )}
    </div>
  );
}
