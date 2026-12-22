import { useEffect, useState } from "react";
import { clock, getResult, helped, type Problem, type Result, shareText } from "../../rounds";

/** How a solved round went: who helped, each part's submissions and time, and a result to share. */
export function ResultCard({ problem }: { problem: Problem }) {
  const [result, setResult] = useState<Result | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let live = true;
    getResult(problem.slug)
      .then((r) => live && setResult(r))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [problem.slug]);

  if (!result) return null;
  const share = async () => {
    try {
      await navigator.clipboard.writeText(shareText(problem, result, window.location.origin));
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {}
  };

  return (
    <section className="res" aria-label="How it went">
      <p className="res-how">{helped(result)}</p>
      <ol>
        {result.parts.map((p, i) => (
          <li key={p.title}>
            <span>{result.parts.length > 1 ? `Part ${i + 1}` : "Submissions"}</span>
            <span className="res-tries">
              {p.tries.map((ok, n) => (
                <span
                  // biome-ignore lint/suspicious/noArrayIndexKey: tries only ever get added at the end
                  key={n}
                  className={ok ? "ok" : ""}
                  role="img"
                  aria-label={ok ? "Passed" : "Didn't pass"}
                />
              ))}
            </span>
            <span className="res-time">{p.seconds === null ? "" : clock(p.seconds)}</span>
          </li>
        ))}
      </ol>
      {problem.source?.fix && (
        <a className="res-share" href={problem.source.fix} target="_blank" rel="noopener noreferrer">
          See how {problem.source.name} fixed it
        </a>
      )}
      <button type="button" className="res-share" onClick={() => void share()}>
        {copied ? "Copied" : "Copy result to share"}
      </button>
    </section>
  );
}
