import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { Link, Navigate, useLocation, useOutletContext } from "react-router";
import type { ShellContext } from "../App";
import {
  ApiError,
  type Game,
  type GameAnswer,
  type GamePlay,
  GITHUB_LOGIN_URL,
  getGame,
  guessGame,
  startRound,
} from "../api";
import { Crew, Face, Flame, Star, Stars, TriesLeft } from "../components/Crew";
import { returnedDraft } from "../draft";
import { clock, days, reducedMotion, STARS_PER_ROUND, shareText, wait } from "../game";

/** The front page: the game, unless the visitor is back from a sign-in they began on Test a skill. */
export function HomePage() {
  const { search } = useLocation();
  const [elsewhere] = useState(() => returnedDraft() !== null || new URLSearchParams(search).has("chatgpt"));
  return elsewhere ? <Navigate to={`/test${search}`} replace /> : <GamePage />;
}

/** The running time. It counts on from what the server measured, so a reload can't reset it. */
function Clock({ play }: { play: GamePlay }) {
  const [now, setNow] = useState(() => performance.now());
  const from = useRef({ play, at: now });
  if (from.current.play !== play) from.current = { play, at: performance.now() };
  useEffect(() => {
    if (play.done) return;
    const timer = setInterval(() => setNow(performance.now()), 250);
    return () => clearInterval(timer);
  }, [play]);
  const ms = play.done ? play.elapsed_ms : play.elapsed_ms + Math.max(0, now - from.current.at);
  return (
    <span className="game-clock" role="timer">
      {clock(ms)}
    </span>
  );
}

function NextGame({ nextAt, onReady }: { nextAt: string | null; onReady: () => void }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 10000);
    return () => clearInterval(timer);
  }, []);
  if (!nextAt) return <p className="game-next">More rounds soon</p>;
  const left = wait(nextAt, now);
  return left ? (
    <p className="game-next">
      Five new rounds in <b>{left}</b>
    </p>
  ) : (
    <button type="button" className="game-btn game-btn-plain" onClick={onReady}>
      Five new rounds are here
    </button>
  );
}

function Share({ game }: { game: Game }) {
  const [said, setSaid] = useState<string | null>(null);
  const share = async () => {
    const text = shareText(game, window.location.origin);
    // a phone's own share sheet; everywhere else, copying is quicker
    if (navigator.share && window.matchMedia?.("(pointer: coarse)").matches) {
      try {
        await navigator.share({ text });
        return;
      } catch (e) {
        if (e instanceof DOMException && e.name === "AbortError") return;
      }
    }
    try {
      await navigator.clipboard.writeText(text);
      setSaid("Copied");
    } catch {
      setSaid("Couldn't copy");
    }
    setTimeout(() => setSaid(null), 2000);
  };
  return (
    <button type="button" className="game-btn" onClick={share} aria-live="polite">
      {said ?? "Share"}
    </button>
  );
}

/** The day's rounds as stops on a path: done with their stars, the next one lit, the rest to come. */
function Path({ game, onOpen }: { game: Game; onOpen?: (round: number) => void }) {
  const next = game.rounds.findIndex((r) => !r.play?.done);
  return (
    <ol className="game-path" aria-label="Today's rounds">
      {game.rounds.map(({ category, play }, i) => {
        const done = play?.done;
        const stop = (
          <>
            <span className="stop">{i + 1}</span>
            <span className="stop-name">{category}</span>
            {done && <Stars stars={play.stars ?? 0} />}
          </>
        );
        return (
          <li key={category} className={done ? "done" : i === next ? "next" : undefined}>
            {done && onOpen ? (
              <button type="button" onClick={() => onOpen(i)} aria-label={`See round ${i + 1}, ${category}`}>
                {stop}
              </button>
            ) : (
              stop
            )}
          </li>
        );
      })}
    </ol>
  );
}

function Answer({
  answer,
  chosen,
  onChoose,
  turning,
  model,
}: {
  answer: GameAnswer;
  chosen: boolean;
  onChoose: () => void;
  turning: boolean;
  model?: string;
}) {
  if (answer.by === null) {
    return (
      <li>
        <button type="button" className="game-answer" aria-pressed={chosen} onClick={onChoose}>
          {answer.text}
        </button>
      </li>
    );
  }
  const { credit } = answer;
  let by: ReactNode = "A person wrote this";
  if (answer.by === "ai") by = model ? `AI wrote this (${model})` : "AI wrote this";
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
    <li>
      <div className={`game-answer is-${answer.by}${turning ? " turning" : ""}`}>
        {answer.text}
        <p className="game-by">
          <Face kind={answer.by} /> <span>{by}</span>
        </p>
      </div>
    </li>
  );
}

const VERDICTS = ["The AI fooled you", "Got it, just in time", "Nice catch", "First try!"];

/** How a round ended, and which skill the AI had. */
function Verdict({ play }: { play: GamePlay }) {
  const heading = useRef<HTMLHeadingElement>(null);
  // it appears above the answers, so take the player to it
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0 });
  }, []);
  const { reveal } = play;
  if (!reveal) return null;
  const skill = (
    <a href={reveal.skill.url} target="_blank" rel="noreferrer">
      {reveal.skill.name}
    </a>
  );
  return (
    <section className={play.found ? "game-verdict found" : "game-verdict"} aria-label="How this round ended">
      <div className="game-verdict-top">
        <h2 ref={heading} tabIndex={-1}>
          {VERDICTS[play.stars ?? 0]}
        </h2>
        <Stars stars={play.stars ?? 0} />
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
      <details>
        <summary>See what it wrote {reveal.with_skill ? "without" : "with"} the skill</summary>
        <blockquote>{reveal.other_text}</blockquote>
      </details>
    </section>
  );
}

const TITLES: [least: number, title: string][] = [
  [15, "Perfect score!"],
  [12, "Sharp eye"],
  [8, "Well played"],
  [4, "Not bad"],
  [0, "The AI wins today"],
];

/** The end of the day: the score, where it stands, and a way back into each round. */
function DayResult({
  game,
  onOpen,
  onReady,
}: {
  game: Game;
  onOpen: (round: number) => void;
  onReady: () => void;
}) {
  const { me, meReady } = useOutletContext<ShellContext>();
  const { result } = game;
  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, []);
  if (!result) return null;
  const most = game.rounds.length * STARS_PER_ROUND;
  return (
    <div className="game game-day">
      <section className="game-score" aria-label="Your score today">
        <p className="game-kicker">Imposter #{game.number}</p>
        <h1>{TITLES.find(([least]) => result.stars >= least)?.[1]}</h1>
        <p className="game-total">
          <b>{result.stars}</b>
          <span>/ {most}</span>
          <Star />
        </p>
        <dl className="game-stats">
          <div>
            <dt>Time</dt>
            <dd>{clock(result.time_ms)}</dd>
          </div>
          <div>
            <dt>Streak</dt>
            <dd>
              <Flame /> {game.streak}
            </dd>
          </div>
          <div>
            <dt>Rank</dt>
            <dd>#{result.rank}</dd>
          </div>
        </dl>
      </section>
      <Path game={game} onOpen={onOpen} />
      <p className="game-note">Tap a round to see its answers again.</p>
      <div className="game-actions">
        <Share game={game} />
        <Link className="game-btn game-btn-plain" to="/leaderboard">
          Leaderboard
        </Link>
      </div>
      {meReady && !me && (
        <p className="game-signin">
          You'd be #{result.rank} today. <a href={GITHUB_LOGIN_URL}>Sign in with GitHub</a> to join the
          leaderboard and keep your streak.
        </p>
      )}
      <NextGame nextAt={game.next_at} onReady={onReady} />
    </div>
  );
}

/** Where a visit picks up: in a round left open, else at the path, or the score once all are done. */
const openRound = (game: Game): number | null => {
  const open = game.rounds.findIndex((r) => r.play && !r.play.done);
  return open < 0 ? null : open;
};

export function GamePage() {
  const [game, setGame] = useState<Game | null>(null);
  const [problem, setProblem] = useState<"none" | "failed" | null>(null);
  // the round on screen, from 0; null is the path or the day's score
  const [round, setRound] = useState<number | null>(null);
  const [chosen, setChosen] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  // the answers that turned over in this visit, so only those play their turn
  const [turned, setTurned] = useState<"all" | number | null>(null);

  const load = useCallback(() => {
    setProblem(null);
    setChosen(null);
    setTurned(null);
    getGame()
      .then((g) => {
        setGame(g);
        setRound(openRound(g));
      })
      .catch((e) => setProblem(e instanceof ApiError && e.code === "no_puzzle" ? "none" : "failed"));
  }, []);
  useEffect(load, [load]);

  const show = (i: number | null) => {
    setChosen(null);
    setTurned(null);
    setFailed(false);
    setRound(i);
    window.scrollTo({ top: 0 });
  };

  const begin = async (i: number) => {
    if (!game) return;
    setBusy(true);
    setFailed(false);
    try {
      setGame(await startRound(game.number, i + 1));
      show(i);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  };

  const guess = async () => {
    if (!game || chosen === null || round === null) return;
    setBusy(true);
    setFailed(false);
    try {
      const next = await guessGame(game.number, round + 1, chosen);
      const after = next.rounds[round].play;
      if (!reducedMotion()) navigator.vibrate?.(after?.found ? [30, 40, 30] : 60);
      setTurned(after?.done ? "all" : chosen);
      setGame(next);
      setChosen(null);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  };

  if (problem) {
    return (
      <div className="game game-intro">
        <Crew />
        <h1>Imposter</h1>
        <p role="alert">
          {problem === "none"
            ? "The first rounds are on their way."
            : "Couldn't load the game. Please try again."}
        </p>
        {problem === "failed" && (
          <button type="button" className="game-btn" onClick={load}>
            Try again
          </button>
        )}
      </div>
    );
  }
  if (!game) {
    return (
      <p className="muted" role="status">
        Loading…
      </p>
    );
  }

  const trouble = failed && (
    <p className="game-trouble" role="alert">
      That didn't go through. Try again.
    </p>
  );
  const play = round === null ? null : game.rounds[round].play;
  if (round === null || !play) {
    if (game.result) return <DayResult game={game} onOpen={show} onReady={load} />;
    const next = game.rounds.findIndex((r) => !r.play?.done);
    return (
      <div className="game game-intro">
        <Crew />
        <h1>Imposter</h1>
        <p>Five answers. Four people, one AI. Find the AI in three tries.</p>
        <Path game={game} onOpen={show} />
        {game.streak > 0 && (
          <p className="game-streak">
            <Flame /> {days(game.streak)} in a row. Keep it going.
          </p>
        )}
        <div className="game-go">
          {trouble}
          <button type="button" className="game-btn" onClick={() => begin(next)} disabled={busy}>
            {next === 0 ? "Play" : `Play round ${next + 1}`}
          </button>
          <p className="game-note">
            Each round's clock starts when you press play. <Link to="/leaderboard">Today's leaderboard</Link>
          </p>
        </div>
      </div>
    );
  }

  const last = round === game.rounds.length - 1;
  return (
    <div className="game">
      <header className="game-head">
        <span className="game-pips" role="img" aria-label={`Round ${round + 1} of ${game.rounds.length}`}>
          {game.rounds.map((r, i) => (
            <i key={r.category} className={i === round ? "now" : r.play?.done ? "done" : undefined} />
          ))}
        </span>
        <TriesLeft
          left={play.found ? play.max_tries - play.tries + 1 : play.max_tries - play.tries}
          of={play.max_tries}
        />
        <Clock play={play} />
      </header>
      <div className="game-question" key={`question-${round}`}>
        <p>
          <span className="game-chip">{game.rounds[round].category}</span> Asked in {play.year}
        </p>
        <h1>{play.question}</h1>
      </div>
      {play.done && <Verdict play={play} />}
      <ol className="game-answers" aria-label="Answers" key={`answers-${round}`}>
        {play.answers.map((answer, i) => (
          <Answer
            // biome-ignore lint/suspicious/noArrayIndexKey: an answer's place never changes
            key={i}
            answer={answer}
            chosen={chosen === i}
            onChoose={() => setChosen(i)}
            turning={turned === "all" || turned === i}
            model={play.reveal?.model}
          />
        ))}
      </ol>
      <div className="game-bar">
        {trouble ||
          (!play.done && play.tries > 0 && chosen === null && (
            <p role="status">A person wrote that. Try again.</p>
          ))}
        {!play.done ? (
          <button type="button" className="game-btn" onClick={guess} disabled={chosen === null || busy}>
            {chosen === null ? "Tap the one AI wrote" : "This is the AI"}
          </button>
        ) : game.result ? (
          <button type="button" className="game-btn" onClick={() => show(null)}>
            {turned === "all" && last ? "See your score" : "Back to your score"}
          </button>
        ) : game.rounds[round + 1]?.play ? (
          <button type="button" className="game-btn" onClick={() => show(null)}>
            Back to the rounds
          </button>
        ) : (
          <button type="button" className="game-btn" onClick={() => begin(round + 1)} disabled={busy}>
            Next round
          </button>
        )}
      </div>
    </div>
  );
}
