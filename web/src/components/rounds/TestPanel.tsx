import { useEffect, useState } from "react";
import {
  byFile,
  clock,
  expected,
  type FileTests,
  type Run,
  type Source,
  type TestResult,
  testName,
} from "../../rounds";
import { CheckIcon, ChevronIcon, CloseIcon } from "./icons";

const failed = (t: TestResult) => t.status === "fail" || t.status === "error";
const Mark = ({ ok }: { ok: boolean }) => (
  <span className={ok ? "tc-mark ok" : "tc-mark bad"}>
    {ok ? <CheckIcon /> : <CloseIcon />}
    <span className="sr-only">{ok ? "Passed" : "Failed"}</span>
  </span>
);

/** One test that failed: what it wanted and what it got, or what it said, with the traceback on request. */
function Failure({ test }: { test: TestResult }) {
  const [open, setOpen] = useState(false);
  const found = expected(test.message);
  return (
    <div className="tc-failure">
      {found ? (
        <dl>
          <dt>Expected</dt>
          <dd>{found.want}</dd>
          <dt>Got</dt>
          <dd className="got">{found.got}</dd>
        </dl>
      ) : (
        <p>{test.message || "It stopped without a message."}</p>
      )}
      {!found && test.details && (
        <>
          <button type="button" className="tc-link" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "Hide the traceback" : "Show the traceback"}
          </button>
          {open && <pre>{test.details}</pre>}
        </>
      )}
    </div>
  );
}

function Test({ test }: { test: TestResult }) {
  return (
    <li className="tc-test">
      <div className="tc-test-name" title={test.name}>
        <Mark ok={!failed(test)} />
        {testName(test.name)}
      </div>
      {failed(test) && <Failure test={test} />}
    </li>
  );
}

const count = (f: FileTests) =>
  [f.failed.length && `${f.failed.length} failed`, f.passed && `${f.passed} passed`]
    .concat(f.skipped && !f.passed ? [`${f.skipped} skipped`] : [])
    .filter(Boolean)
    .join(", ");

/** The repo's own tests: a line per file, and each test that failed. */
function OwnTests({ tests }: { tests: TestResult[] }) {
  const files = byFile(tests);
  return (
    <>
      <ul className="tc-files">
        {files.map((f) => (
          <li key={f.file} title={f.file}>
            <Mark ok={f.failed.length === 0} />
            <span className="tc-file">{f.file.split("/").pop()}</span>
            <span className="tc-count">{count(f)}</span>
          </li>
        ))}
      </ul>
      {files.some((f) => f.failed.length > 0) && (
        <ul className="tc-tests">
          {files
            .flatMap((f) => f.failed)
            .map((t, i) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: a name can repeat across files
              <Test key={`${t.file}-${t.name}-${i}`} test={t} />
            ))}
        </ul>
      )}
    </>
  );
}

/** How a run went, in a line. */
function summary(run: Run, solvedIn: number | null): { text: string; ok: boolean } {
  if (run.status === "error" || run.error) return { text: "The tests didn't run", ok: false };
  const own = run.tests.filter((t) => t.stage === 0);
  const hidden = run.tests.filter((t) => t.stage > 0);
  const ownFailed = own.filter(failed).length;
  if (run.kind === "submit") {
    if (run.passed) {
      const all = run.stages_graded === run.stages_total;
      if (!all)
        return { text: `Part ${run.stages_graded} passed. Part ${run.stages_graded + 1} is open`, ok: true };
      return { text: solvedIn === null ? "Solved" : `Solved in ${clock(solvedIn)}`, ok: true };
    }
    const bad = hidden.filter(failed).length;
    if (bad > 0) return { text: `${bad} of ${hidden.length} hidden tests failed`, ok: false };
    if (run.stages.some((s) => s.stage > 0 && s.total === 0))
      return { text: "The hidden tests didn't load", ok: false };
  }
  const passed = own.filter((t) => t.status === "pass").length;
  const skipped = own.length - passed - ownFailed;
  const parts = [ownFailed && `${ownFailed} failed`, `${passed} passed`, skipped && `${skipped} skipped`];
  return { text: parts.filter(Boolean).join(", "), ok: ownFailed === 0 };
}

function Elapsed({ since }: { since: number }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(t);
  }, []);
  return <>{((now - since) / 1000).toFixed(1)} s</>;
}

type Props = {
  run: Run | null;
  pending: { kind: Run["kind"]; since: number } | null;
  error: string | null;
  solvedIn: number | null;
  source: Source | null;
  open: boolean;
  onOpen: (open: boolean) => void;
};

export function TestPanel({ run, pending, error, solvedIn, source, open, onOpen }: Props) {
  const [output, setOutput] = useState(false);
  const busy = pending !== null || run?.status === "queued" || run?.status === "running";
  const done = run && !busy ? run : null;
  const said = done ? summary(done, solvedIn) : null;

  // a run whose tests never started says why in its output
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new run decides again
  useEffect(() => setOutput(Boolean(run?.error)), [run?.id, run?.error]);

  const hidden = done?.stages.filter((s) => s.stage > 0) ?? [];
  const own = done?.tests.filter((t) => t.stage === 0) ?? [];

  return (
    <section className="tc" aria-label="Tests">
      <div className="tc-head">
        <button type="button" className="tc-toggle" aria-expanded={open} onClick={() => onOpen(!open)}>
          <strong>Tests</strong>
          {error ? (
            <span className="bad" role="alert">
              {error}
            </span>
          ) : busy ? (
            <span role="status">Running {pending && <Elapsed since={pending.since} />}</span>
          ) : said ? (
            <span className={said.ok ? "ok" : "bad"} role="status">
              {said.text}
            </span>
          ) : (
            <span>Submit also runs hidden tests</span>
          )}
          <span className="tc-caret">
            <ChevronIcon />
          </span>
        </button>
        {done && open && (
          <button type="button" className="tc-link" aria-pressed={output} onClick={() => setOutput(!output)}>
            {output ? "Results" : "Output"}
          </button>
        )}
      </div>
      {open && (
        <div className="tc-body">
          {done && output && (
            <>
              {done.error && <p className="tc-error">{done.error}</p>}
              <pre className="tc-output">{done.output || "No output."}</pre>
            </>
          )}
          {done && !output && (
            <>
              {done.passed &&
                done.kind === "submit" &&
                done.stages_graded === done.stages_total &&
                source?.fix && (
                  <a className="tc-fix" href={source.fix} target="_blank" rel="noopener noreferrer">
                    See how {source.name} fixed it
                  </a>
                )}
              {hidden.map((s) => (
                <section key={s.stage} className="tc-part">
                  {hidden.length > 1 && (
                    <h3>
                      Part {s.stage}: {s.title}
                    </h3>
                  )}
                  {s.total === 0 ? (
                    <p className="tc-error">These tests didn't load. The output says why.</p>
                  ) : (
                    <ul className="tc-tests">
                      {done.tests
                        .filter((t) => t.stage === s.stage)
                        .sort((a, b) => Number(failed(b)) - Number(failed(a)))
                        .map((t, i) => (
                          // biome-ignore lint/suspicious/noArrayIndexKey: a name can repeat across files
                          <Test key={`${t.file}-${t.name}-${i}`} test={t} />
                        ))}
                    </ul>
                  )}
                </section>
              ))}
              <OwnTests tests={own} />
            </>
          )}
        </div>
      )}
    </section>
  );
}
