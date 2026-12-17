import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, Navigate, useLocation, useOutletContext } from "react-router";
import type { ShellContext } from "../App";
import { ApiError, type Game, type GamePlay, getGame, guessGame, pauseRound, startRound } from "../api";
import { BetterAnswers, BetterVerdict } from "../components/BetterRound";
import { Crew, Duo, Flame, Star, Stars } from "../components/Crew";
import { ImposterAnswers, ImposterVerdict } from "../components/ImposterRound";
import { Prologue } from "../components/Prologue";
import { RoundText } from "../components/RoundText";
import { SignInCard } from "../components/SignInCard";
import { returnedDraft } from "../draft";
import { clock, reducedMotion, shareText, wait } from "../game";

/**
 * The front page: the game, unless the visitor is back from a sign-in they began on Test a skill. Google and GitHub
 * bring them back as a new visit ("default"); someone who gave up on signing in and pressed Play wants the game.
 */
export function HomePage() {
  const { search, key } = useLocation();
  const [elsewhere] = useState(
    () => (key === "default" && returnedDraft() !== null) || new URLSearchParams(search).has("chatgpt"),
  );
  return elsewhere ? <Navigate to={`/test${search}`} replace /> : <GamePage />;
}

const GAMES = { imposter: "Imposter", better: "Pick your partner" };

/** The running time. It counts on from what the server measured, so a reload can't reset it. */
function Clock({ play }: { play: GamePlay }) {
  const [now, setNow] = useState(() => performance.now());
  const from = useRef({ play, at: now });
  if (from.current.play !== play) from.current = { play, at: performance.now() };
  useEffect(() => {
    if (play.done || play.paused) return;
    const timer = setInterval(() => setNow(performance.now()), 250);
    return () => clearInterval(timer);
  }, [play]);
  const ms =
    play.done || play.paused ? play.elapsed_ms : play.elapsed_ms + Math.max(0, now - from.current.at);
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
      New rounds in <b>{left}</b>
    </p>
  ) : (
    <button type="button" className="game-btn game-btn-plain" onClick={onReady}>
      New rounds are here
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

/** The finished day's rounds with their stars, each a way back into it. */
function Path({ game, onOpen }: { game: Game; onOpen: (round: number) => void }) {
  return (
    <ol className="game-path" aria-label="Today's rounds">
      {game.rounds.map(({ kind, category, play }, i) => (
        <li key={category}>
          <button type="button" onClick={() => onOpen(i)} aria-label={`See round ${i + 1}, ${category}`}>
            <span className="stop">{i + 1}</span>
            <span className="stop-name">
              <span className="stop-game">{GAMES[kind]}</span> {category}
            </span>
            {play && play.max_stars > 0 && <Stars stars={play.stars ?? 0} of={play.max_stars} />}
          </button>
        </li>
      ))}
    </ol>
  );
}

/** What the day's stars earn, by their share of the most there were. */
const TITLES: [least: number, title: string][] = [
  [1, "Perfect score!"],
  [0.75, "Sharp eye"],
  [0.5, "Well played"],
  [0.25, "Not bad"],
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
  return (
    <div className="game game-day">
      <section className="game-score" aria-label="Your score today">
        <p className="game-kicker">Day #{game.number}</p>
        <h1>{TITLES.find(([least]) => result.stars / result.max_stars >= least)?.[1]}</h1>
        <p className="game-total">
          <b>{result.stars}</b>
          <span>/ {result.max_stars}</span>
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
      <div className="game-after">
        {meReady && !me?.name && (
          <SignInCard
            title={`You'd be #${result.rank} this week`}
            why="Sign in to join the leaderboard and keep your streak."
            onChange={onReady}
          />
        )}
        <Path game={game} onOpen={onOpen} />
        <div className="game-actions">
          <Share game={game} />
          <Link className="game-btn game-btn-plain" to="/leaderboard">
            Leaderboard
          </Link>
        </div>
        <NextGame nextAt={game.next_at} onReady={onReady} />
      </div>
    </div>
  );
}

const SMALLEST_TEXT = 0.84;

/** Shrinks a long round's text a little so that it fits the screen without scrolling, where it can. */
function useFit(round: number | null, play: GamePlay | null) {
  const box = useRef<HTMLDivElement>(null);
  const playing = play !== null && !play.done && !play.paused;
  // biome-ignore lint/correctness/useExhaustiveDependencies: each round has its own text to fit
  useLayoutEffect(() => {
    const el = box.current;
    if (!el || !playing) return;
    const shrink = () => {
      // beside the question, only the answers scroll
      const scrolls = (el.clientHeight ? el : el.querySelector(".game-answers")) ?? el;
      let size = 1;
      do {
        el.style.setProperty("--fit", String(size));
        size -= 0.04;
      } while (scrolls.scrollHeight > scrolls.clientHeight && size >= SMALLEST_TEXT - 0.001);
    };
    shrink();
    document.fonts?.ready.then(shrink);
    window.addEventListener("resize", shrink);
    return () => window.removeEventListener("resize", shrink);
  }, [round, playing]);
  return box;
}

const LOGOS = { imposter: Crew, better: Duo };
/** Said once, the first time a player opens each game. */
const HINTS = {
  imposter: "One of the five answers was written by AI. Find it.",
  better: "Choose the answer you think is better.",
};

/** What this browser has already been told, so the story and each hint come once. */
function told(what: string): boolean {
  try {
    return localStorage.getItem(`ggskills.${what}`) !== null;
  } catch {
    return false;
  }
}

function keepTold(what: string) {
  try {
    localStorage.setItem(`ggskills.${what}`, "1");
  } catch {
    // without storage they see it again next time
  }
}

/** The round to play next: the first unfinished one from `from` on, then around. Of one game only, with `kind`. */
function nextRound(game: Game, from: number, kind?: GamePlay["kind"]): number | null {
  const count = game.rounds.length;
  for (let n = 0; n < count; n++) {
    const i = (from + n) % count;
    const r = game.rounds[i];
    if (!r.play?.done && (!kind || r.kind === kind)) return i;
  }
  return null;
}

/** The day's games, each a way to start with it. */
function Games({ game, busy, onOpen }: { game: Game; busy: boolean; onOpen: (round: number) => void }) {
  const kinds = (["imposter", "better"] as const).filter((kind) => game.rounds.some((r) => r.kind === kind));
  const begun = game.rounds.some((r) => r.play);
  return (
    <ul className="game-menu">
      {kinds.map((kind) => {
        const Logo = LOGOS[kind];
        const next = nextRound(game, 0, kind);
        const rounds = game.rounds.filter((r) => r.kind === kind);
        const done = rounds.filter((r) => r.play?.done).length;
        return (
          <li key={kind}>
            <button
              type="button"
              onClick={() => next !== null && onOpen(next)}
              disabled={busy || next === null}
              aria-label={begun ? `${GAMES[kind]}, ${done} of ${rounds.length} rounds done` : GAMES[kind]}
            >
              <Logo />
              <span className="game-name">{GAMES[kind]}</span>
              {begun && (
                <span className="game-pips">
                  {rounds.map((_, i) => (
                    // biome-ignore lint/suspicious/noArrayIndexKey: the pips are positions
                    <i key={i} className={i < done ? "done" : undefined} />
                  ))}
                </span>
              )}
            </button>
          </li>
        );
      })}
    </ul>
  );
}

/** What to do in a game, before its first round. The clock hasn't started. */
function Hint({
  kind,
  busy,
  failed,
  onStart,
}: {
  kind: GamePlay["kind"];
  busy: boolean;
  failed: boolean;
  onStart: () => void;
}) {
  const start = useRef<HTMLButtonElement>(null);
  useEffect(() => start.current?.focus(), []);
  const Logo = LOGOS[kind];
  return (
    <div className="game game-intro game-hint">
      <Logo />
      <h1>{GAMES[kind]}</h1>
      <p id="game-hint">{HINTS[kind]}</p>
      <div className="game-go">
        <button
          ref={start}
          type="button"
          className="game-btn"
          aria-describedby="game-hint"
          onClick={onStart}
          disabled={busy}
        >
          {failed ? <span role="alert">Didn't go through. Try again</span> : "Start"}
        </button>
      </div>
    </div>
  );
}

/** What the player is asked to do, above the answers. */
function Question({ play }: { play: GamePlay }) {
  // code in a question comes last, so it goes under the headline
  const at = play.question.indexOf("\n```");
  const [words, code] =
    at < 0 ? [play.question, ""] : [play.question.slice(0, at), play.question.slice(at + 1)];
  return (
    <div className="game-question" aria-live="polite">
      <p className="game-task">{GAMES[play.kind]}</p>
      <h1>
        {words} {play.kind === "imposter" && <small>asked in {play.year}</small>}
      </h1>
      {code && <RoundText text={code} />}
    </div>
  );
}

/** What the button under the answers says until the round is over. */
function ask(play: GamePlay, ready: boolean): string {
  if (play.kind === "imposter") {
    if (ready) return "This is the AI";
    return play.tries > 0 ? "That was a person. Try again" : "Pick the one by AI";
  }
  return ready ? "This one is better" : "Pick the better one";
}

/** Where a visit picks up: in a round left running, else at the start, or the score once all are done. */
const openRound = (game: Game): number | null => {
  const open = game.rounds.findIndex((r) => r.play && !r.play.done && !r.play.paused);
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

  // the round waiting behind its game's hint
  const [waiting, setWaiting] = useState<number | null>(null);
  const [story, setStory] = useState(() => !told("prologue"));
  const endStory = useCallback(() => {
    keepTold("prologue");
    setStory(false);
  }, []);

  const current = game && round !== null ? game.rounds[round].play : null;
  const box = useFit(round, current);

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

  const choose = useCallback((position: number) => {
    setFailed(false);
    setChosen(position);
  }, []);

  // on a keyboard, a number picks an answer and Enter presses the button under them
  useEffect(() => {
    if (!current) return;
    const press = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || e.repeat) return;
      const focused = document.activeElement as HTMLElement | null;
      if (e.key === "Enter" && !focused?.closest("button, a, input"))
        document.querySelector<HTMLElement>(".game-bar .game-btn")?.click();
      const position = Number(e.key) - 1;
      if (!current.done && current.answers[position]?.by === null) {
        focused?.blur();
        choose(position);
      }
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [current, choose]);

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
      setWaiting(null);
      show(i);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  };

  /** Goes to a round, by way of its game's hint if this player hasn't had it. */
  const open = (i: number) => {
    if (!game) return;
    const { kind, play } = game.rounds[i];
    if (play || told(`hint.${kind}`)) return begin(i);
    show(null);
    setWaiting(i);
  };

  /** Stops for now. A round still being played keeps its place, with its clock stopped. */
  const pause = async () => {
    if (!game || round === null) return;
    if (game.rounds[round].play?.done) return show(null);
    setBusy(true);
    setFailed(false);
    try {
      setGame(await pauseRound(game.number, round + 1));
      show(null);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  };

  const guess = async () => {
    if (!game || !current || chosen === null || round === null) return;
    setBusy(true);
    setFailed(false);
    try {
      const next = await guessGame(game.number, round + 1, chosen, current.tries);
      const after = next.rounds[round].play;
      const buzz = after?.kind === "better" ? 20 : after?.found ? [30, 40, 30] : 60;
      if (!reducedMotion()) navigator.vibrate?.(buzz);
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
        <h1>GG Skills</h1>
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

  if (waiting !== null) {
    const { kind } = game.rounds[waiting];
    return (
      <Hint
        kind={kind}
        busy={busy}
        failed={failed}
        onStart={() => {
          keepTold(`hint.${kind}`);
          begin(waiting);
        }}
      />
    );
  }

  const play = current;
  if (round === null || !play || play.paused) {
    if (game.result) return <DayResult game={game} onOpen={show} onReady={load} />;
    if (story && !game.rounds.some((r) => r.play)) return <Prologue onDone={endStory} />;
    const aside = game.rounds.findIndex((r) => r.play && !r.play.done);
    const next = nextRound(game, Math.max(0, aside)) ?? 0;
    return (
      <div className="game game-intro">
        <h1 className="sr-only">GG Skills</h1>
        <Games game={game} busy={busy} onOpen={open} />
        <div className="game-go">
          <button type="button" className="game-btn" onClick={() => open(next)} disabled={busy}>
            {failed ? (
              <span role="alert">Didn't go through. Try again</span>
            ) : game.rounds.some((r) => r.play) ? (
              "Continue"
            ) : (
              "Play"
            )}
          </button>
          <Link className="game-quiet" to="/leaderboard">
            Leaderboard
          </Link>
        </div>
      </div>
    );
  }

  const next = nextRound(game, round + 1);
  const left = play.kind === "imposter" ? play.max_tries - play.tries : 0;
  return (
    <div className={`game game-round is-${play.kind}`}>
      <header className="game-head">
        <span className="game-pips" role="img" aria-label={`Round ${round + 1} of ${game.rounds.length}`}>
          {game.rounds.map((r, i) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: the pips are positions
            <i key={i} className={i === round ? "now" : r.play?.done ? "done" : undefined} />
          ))}
        </span>
        {play.kind === "imposter" && (
          <>
            {!play.done && (
              <span className="game-left">
                {left} {left === 1 ? "try" : "tries"} left
              </span>
            )}
            <Clock play={play} />
          </>
        )}
        {!game.result && (
          <button
            type="button"
            className="game-pause"
            aria-label="Pause and continue later"
            onClick={pause}
            disabled={busy}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M8.5 6v12M15.5 6v12" />
            </svg>
          </button>
        )}
      </header>
      <div className={play.done ? "game-scroll" : "game-scroll playing"} ref={box} key={round}>
        <Question play={play} />
        {play.kind === "imposter" ? (
          <>
            {play.done && <ImposterVerdict play={play} />}
            <ImposterAnswers play={play} chosen={chosen} onChoose={choose} turned={turned} />
          </>
        ) : (
          <>
            {play.done && <BetterVerdict play={play} />}
            <BetterAnswers play={play} chosen={chosen} onChoose={choose} />
          </>
        )}
      </div>
      <div className="game-bar">
        {!play.done ? (
          <button type="button" className="game-btn" onClick={guess} disabled={chosen === null || busy}>
            {failed ? (
              <span role="alert">Didn't go through. Try again</span>
            ) : (
              <span role="status">{ask(play, chosen !== null)}</span>
            )}
          </button>
        ) : next === null ? (
          <button type="button" className="game-btn" onClick={() => show(null)}>
            {turned === "all" ? "See your score" : "Back to your score"}
          </button>
        ) : (
          <button type="button" className="game-btn" onClick={() => open(next)} disabled={busy}>
            {failed ? <span role="alert">Didn't go through. Try again</span> : "Next round"}
          </button>
        )}
      </div>
    </div>
  );
}
