import { useEffect, useRef, useState } from "react";
import { Link, useOutletContext } from "react-router";
import type { ShellContext } from "../App";
import { CompanyLogo } from "../components/rounds/CompanyLogo";
import { COMPANIES, type Company, LATER } from "../components/rounds/companies";
import { TopBar } from "../components/TopBar";
import { clock, DIFFICULTY_LABEL, getRounds, LANGUAGE_LABEL, origin, type ProblemSummary } from "../rounds";

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

function Mine({ round }: { round: ProblemSummary }) {
  if (round.seconds !== null)
    return (
      <span className="rp-mine solved">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M5 12.5l4.5 4.5L19 7.5" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" />
        </svg>
        <span className="sr-only">Solved in </span>
        {clock(round.seconds)}
      </span>
    );
  return <span className="rp-mine">{round.started ? "Started" : ""}</span>;
}

/** A company's card. One round opens it, several show them in the list, and none yet is just the card. */
function CompanyCard({
  company,
  rounds,
  onShow,
}: {
  company: Company;
  rounds: ProblemSummary[] | null;
  onShow: () => void;
}) {
  const reports = (rounds ?? []).reduce((sum, p) => sum + (p.interview?.reports ?? 0), 0);
  const count = !rounds
    ? ""
    : rounds.length === 0
      ? "Next up"
      : plural(rounds.length, "round") + (reports ? `, ${plural(reports, "report")}` : "");
  const card = (
    <>
      <CompanyLogo company={company.name} size="card" />
      <span className="co-body">
        <strong>{company.name}</strong>
        <span className="co-round">{company.round}</span>
        <span className="co-about">{company.about}</span>
        <span className="co-foot">
          <span className="co-time">
            <svg
              width="15"
              height="15"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              aria-hidden="true"
            >
              <circle cx="12" cy="12" r="9" />
              <path d="M12 7v5l3 2" />
            </svg>
            {company.minutes} min
          </span>
          <span className="co-count">{count}</span>
        </span>
      </span>
    </>
  );
  if (!rounds || rounds.length === 0) return <div className="co-card">{card}</div>;
  if (rounds.length === 1)
    return (
      <Link className="co-card" to={`/rounds/${rounds[0].slug}`}>
        {card}
      </Link>
    );
  return (
    <button type="button" className="co-card" onClick={onShow}>
      {card}
    </button>
  );
}

export function RoundsPage() {
  const { me, meReady = true, signOut } = useOutletContext<ShellContext>();
  const [problems, setProblems] = useState<ProblemSummary[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [company, setCompany] = useState<string | null>(null);
  const list = useRef<HTMLElement>(null);
  const signedIn = me !== null;

  // biome-ignore lint/correctness/useExhaustiveDependencies: signing in or out changes which rounds are the visitor's own
  useEffect(() => {
    let live = true;
    setFailed(false);
    getRounds()
      .then((r) => live && setProblems(r.problems))
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [signedIn]);

  const of = (name: string) => problems?.filter((p) => p.interview?.company === name) ?? null;
  // rounds in a real project's code lead
  const shown = (company ? of(company) : problems)?.toSorted(
    (a, b) => Number(a.source === null) - Number(b.source === null) || a.number - b.number,
  );
  const anyMine = problems?.some((p) => p.started) ?? false;

  return (
    <div className="rounds">
      <TopBar me={me} meReady={meReady} onSignOut={signOut} />
      <h1>Repo rounds</h1>

      <section className="co-grid" aria-label="Companies">
        {COMPANIES.map((c) => (
          <CompanyCard
            key={c.name}
            company={c}
            rounds={of(c.name)}
            onShow={() => {
              setCompany(c.name);
              list.current?.scrollIntoView({ block: "start" });
            }}
          />
        ))}
      </section>

      <div className="co-later">
        <span>Coming later</span>
        <ul>
          {LATER.map((name) => (
            <li key={name}>
              <CompanyLogo company={name} />
              {name}
            </li>
          ))}
        </ul>
      </div>

      <section className="rp-list" ref={list} aria-labelledby="rounds-list">
        <div className="rp-list-head">
          <h2 id="rounds-list">{company ? `${company} rounds` : "All rounds"}</h2>
          {company && (
            <button type="button" onClick={() => setCompany(null)}>
              Show all
            </button>
          )}
        </div>
        {failed && (
          <p className="error" role="alert">
            Couldn't load the rounds. Reload to try again.
          </p>
        )}
        {!problems && !failed && <div className="rp-skeleton" aria-hidden="true" />}
        {shown && shown.length === 0 && <p className="muted">No rounds yet.</p>}
        {shown && shown.length > 0 && (
          <ul>
            {shown.map((p) => (
              <li key={p.slug}>
                <Link to={`/rounds/${p.slug}`} className="rp-row">
                  <CompanyLogo company={p.interview?.company ?? "GG Skills"} />
                  <span className="rp-title">
                    <strong>{p.title}</strong>
                    <span>{origin(p)}</span>
                  </span>
                  {anyMine && <Mine round={p} />}
                  <span className="rp-lang">{LANGUAGE_LABEL[p.language]}</span>
                  <span className={`rp-level lvl-${p.difficulty}`}>{DIFFICULTY_LABEL[p.difficulty]}</span>
                  <span className="rp-minutes">{p.interview ? `${p.interview.minutes} min` : ""}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
