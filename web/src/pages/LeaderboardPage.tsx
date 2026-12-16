import { Fragment, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { getLeaderboard, getOptions, type Harness, type Leaderboard } from "../api";
import { SourceLink } from "../components/SourceLink";

const pct = (rate: number) => `${Math.round(rate * 100)}%`;

export function LeaderboardPage() {
  const [harnesses, setHarnesses] = useState<Harness[]>([]);
  const [harness, setHarness] = useState("");
  const [board, setBoard] = useState<Leaderboard | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const latest = useRef(0);

  useEffect(() => {
    getOptions()
      .then((o) => setHarnesses(o.harnesses))
      .catch(() => setHarnesses([]));
  }, []);

  // biome-ignore lint/correctness/useExhaustiveDependencies: attempt re-runs the fetch for Try again
  useEffect(() => {
    const seq = ++latest.current;
    setFailed(false);
    setBoard(null);
    getLeaderboard(harness)
      .then((b) => {
        if (seq === latest.current) setBoard(b);
      })
      .catch(() => {
        if (seq === latest.current) setFailed(true);
      });
  }, [harness, attempt]);

  const toggles = [{ id: "", label: "All" }, ...harnesses.map((h) => ({ id: h.id, label: h.label }))];
  const firstBelow = board ? board.ranked.findIndex((r) => r.rate < 0.5) : -1;

  return (
    <div className="board">
      <div className="board-head">
        <h1>Skill ratings</h1>
        <p>How often a skill beats the same agent with no skill, in blind votes.</p>
      </div>

      <fieldset className="appearance-toggle">
        <legend className="sr-only">Harness</legend>
        {toggles.map((t) => (
          <button
            key={t.id}
            type="button"
            className={t.id === harness ? "appearance-btn active" : "appearance-btn"}
            aria-pressed={t.id === harness}
            onClick={() => setHarness(t.id)}
          >
            {t.label}
          </button>
        ))}
      </fieldset>

      {failed ? (
        <div className="board-error" role="alert">
          <span>Couldn't load the leaderboard.</span>
          <button type="button" className="btn-outlined" onClick={() => setAttempt((n) => n + 1)}>
            Try again
          </button>
        </div>
      ) : !board ? (
        <p className="muted" role="status">
          Loading…
        </p>
      ) : (
        <>
          {board.ranked.length === 0 ? (
            <p className="muted">
              No skill has 20 votes yet. Start a chat to get things going.{" "}
              <Link to="/test">Start a chat</Link>
            </p>
          ) : (
            <div className="board-scroll">
              <table aria-label="Skill rankings" className="board-table">
                <thead>
                  <tr className="board-header">
                    <th scope="col">#</th>
                    <th scope="col">Skill</th>
                    <th scope="col">Win rate vs no skill</th>
                    <th scope="col" className="num-right">
                      Votes
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {board.ranked.map((r, i) => (
                    <Fragment key={`${r.repo}/${r.name}`}>
                      {i === firstBelow && (
                        <tr className="board-line">
                          <td colSpan={4}>
                            <div className="board-line-inner">
                              <span className="rule" />
                              <span>No skill · 50%</span>
                              <span className="rule" />
                            </div>
                          </td>
                        </tr>
                      )}
                      <tr className="board-skill">
                        <td className="rank">{i + 1}</td>
                        <td>
                          <span className="skill-cell">
                            <span className="skill-name">{r.name}</span>
                            <span className="fine">{r.repo}</span>
                            <SourceLink href={r.source_url} name={r.name} />
                          </span>
                        </td>
                        <td>
                          <span className="rate-cell">
                            <span className="rate">{pct(r.rate)}</span>
                            <span className="bar" aria-hidden="true">
                              <span
                                className={r.rate >= 0.5 ? "bar-fill" : "bar-fill below"}
                                style={{ width: `${Math.min(100, Math.max(0, r.rate * 100))}%` }}
                              />
                              <span className="bar-tick" />
                            </span>
                          </span>
                        </td>
                        <td className="num-right votes">{r.results}</td>
                      </tr>
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {board.provisional.length > 0 && (
            <section className="board-provisional" aria-labelledby="prov-h">
              <h2 id="prov-h">Not enough votes yet</h2>
              <ul>
                {board.provisional.map((p) => (
                  <li key={`${p.repo}/${p.name}`}>
                    <span className="skill-cell">
                      <span className="skill-name">{p.name}</span>
                      <span className="fine">{p.repo}</span>
                      <SourceLink href={p.source_url} name={p.name} />
                    </span>
                    <span className="fine">{p.needed} more votes needed</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <p className="fine">
            A skill is ranked once it has 20 votes. Below 50% means the skill made answers worse. Only skills
            with an open-source licence are listed.
          </p>
        </>
      )}
    </div>
  );
}
