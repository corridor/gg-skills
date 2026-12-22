import { lazy, Suspense, useState } from "react";
import {
  clock,
  DIFFICULTY_LABEL,
  helped,
  LANGUAGE_LABEL,
  type Problem,
  type Run,
  type Solve,
} from "../../rounds";
import { CheckIcon } from "./icons";

const Markdown = lazy(() => import("../Markdown").then((m) => ({ default: m.Markdown })));

function Md({ text }: { text: string }) {
  return (
    <Suspense
      fallback={
        <div className="rp-md">
          <p>{text}</p>
        </div>
      }
    >
      <div className="rp-md">
        <Markdown text={text} />
      </div>
    </Suspense>
  );
}

/** What an interviewer asks once a part works, and a strong answer to compare with. */
export function FollowUp({ question, answer }: { question: string; answer: string }) {
  const [shown, setShown] = useState(false);
  return (
    <section className="fu" aria-label="The interviewer asks">
      <h3>The interviewer asks</h3>
      <Md text={question} />
      {shown ? (
        <div className="fu-answer">
          <Md text={answer} />
        </div>
      ) : (
        <button type="button" className="ide-btn small" onClick={() => setShown(true)}>
          Show a strong answer
        </button>
      )}
    </section>
  );
}

type Props = {
  problem: Problem;
  unlocked: number;
  solved: boolean;
  /** The part being read. */
  part: number;
  onPart: (n: number) => void;
  onStartOver: () => void;
};

export function ProblemPane({ problem, unlocked, solved, part, onPart, onStartOver }: Props) {
  const { interview, stages } = problem;
  const stage = stages[part - 1];
  const parts = stages.length > 1;
  const passed = (n: number) => solved || n < unlocked;
  const about = [
    LANGUAGE_LABEL[problem.language],
    DIFFICULTY_LABEL[problem.difficulty].toLowerCase(),
    interview && `${interview.minutes} minutes`,
  ];
  return (
    <div className="pp">
      <h2 className="pp-title">{problem.title}</h2>
      <p className="pp-about">{about.filter(Boolean).join(", ")}</p>
      {interview?.reports && (
        <p className="pp-about">
          {interview.company} {interview.round},{" "}
          <a href={interview.url} target="_blank" rel="noopener noreferrer">
            {interview.reports} candidates reported it
          </a>
        </p>
      )}

      {parts && (
        <>
          <Md text={problem.statement} />
          <nav className="pp-steps" aria-label="Parts">
            {stages.map((s, i) => {
              const n = i + 1;
              const locked = s.body === null;
              return (
                <button
                  key={s.title}
                  type="button"
                  className={passed(n) ? "passed" : ""}
                  aria-current={part === n ? "step" : undefined}
                  aria-label={`Part ${n}: ${s.title}${passed(n) ? ", passed" : locked ? ", locked" : ""}`}
                  disabled={locked}
                  title={locked ? `Opens when Part ${n - 1} passes` : s.title}
                  onClick={() => onPart(n)}
                >
                  {passed(n) && <CheckIcon />}
                  Part {n}
                </button>
              );
            })}
          </nav>
        </>
      )}

      {stage && (
        <section className="pp-part" aria-label={parts ? `Part ${part}` : "The task"}>
          {passed(part) && stage.question && stage.answer && (
            <FollowUp key={part} question={stage.question} answer={stage.answer} />
          )}
          {!solved && part < unlocked && (
            <button type="button" className="ide-btn submit pp-next" onClick={() => onPart(part + 1)}>
              Go to Part {part + 1}
            </button>
          )}
          {parts && <h3>{stage.title}</h3>}
          {stage.body && <Md text={stage.body} />}
        </section>
      )}

      <footer className="pp-foot">
        {!parts && <Md text={problem.statement} />}
        <button type="button" onClick={onStartOver}>
          Start over
        </button>
      </footer>
    </div>
  );
}

/** The quickest solves of a round, and what helped. */
export function Fastest({ solves }: { solves: Solve[] }) {
  if (solves.length === 0) return null;
  return (
    <section className="fast" aria-labelledby="fastest">
      <h3 id="fastest">Fastest solves</h3>
      <ol>
        {solves.map((s, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: names can repeat
          <li key={i}>
            <span className="fast-name">{s.name}</span>
            <span className="fast-how">{helped(s, "their")}</span>
            <span className="fast-time">{clock(s.seconds)}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}

function ago(iso: string | null): string {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString();
}

export function verdict(run: Run): { label: string; tone: "ok" | "bad" | "wait" } {
  if (run.status === "queued" || run.status === "running") return { label: "Running", tone: "wait" };
  if (run.status === "error" || run.error) return { label: "Didn't run", tone: "bad" };
  if (run.kind === "run")
    return run.stages[0] && run.stages[0].passed === run.stages[0].total
      ? { label: "Tests pass", tone: "ok" }
      : { label: "Tests fail", tone: "bad" };
  return run.passed ? { label: "Passed", tone: "ok" } : { label: "Failed", tone: "bad" };
}

export function Submissions({
  runs,
  failed,
  onOpen,
  openId,
}: {
  runs: Run[] | null;
  failed: boolean;
  onOpen: (id: string) => void;
  openId: string | null;
}) {
  if (failed)
    return (
      <p className="error" role="alert">
        Couldn't load your submissions.
      </p>
    );
  if (!runs) return <div className="rp-skeleton small" aria-hidden="true" />;
  if (runs.length === 0)
    return <p className="muted pp-none">Nothing submitted yet. Submit runs the hidden tests.</p>;
  return (
    <ul className="subs">
      {runs.map((r) => {
        const v = verdict(r);
        return (
          <li key={r.id}>
            <button
              type="button"
              className={openId === r.id ? "sub active" : "sub"}
              aria-pressed={openId === r.id}
              onClick={() => onOpen(r.id)}
            >
              <span className={`sub-verdict ${v.tone}`}>{v.label}</span>
              <span className="sub-parts">
                {r.stages
                  .filter((s) => s.stage > 0 && r.stages_total !== 1)
                  .map((s) => (
                    <span
                      key={s.stage}
                      className={s.total > 0 && s.passed === s.total ? "ok" : "bad"}
                      title={`Part ${s.stage}: ${s.passed}/${s.total}`}
                    >
                      {s.stage}
                    </span>
                  ))}
              </span>
              <span className="sub-when">{ago(r.created_at)}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
