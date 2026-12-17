import { type CSSProperties, type ReactNode, useEffect, useState } from "react";
import type { Token } from "./highlight";

/** A block of code. Its colors load after it, so a day without code stays light. */
function Code({ code, lang }: { code: string; lang?: string }) {
  const [colored, setColored] = useState<Token[][]>();
  useEffect(() => {
    let gone = false;
    import("./highlight").then(({ codeLines }) => !gone && setColored(codeLines(code, lang))).catch(() => {}); // it reads fine without colors
    return () => {
      gone = true;
    };
  }, [code, lang]);
  const lines: Token[][] = colored ?? code.split("\n").map((text) => [{ text }]);
  return (
    <code className="game-code">
      {lines.map((tokens, i) => {
        const key = `${i}`;
        const indent = tokens
          .map((t) => t.text)
          .join("")
          .search(/\S|$/);
        return [
          i > 0 && "\n",
          <span key={key} className="game-line" style={{ "--indent": `${indent}ch` } as CSSProperties}>
            {tokens.map((t, j) => {
              const at = `${j}`;
              return (
                <span key={at} className={t.className}>
                  {t.text}
                </span>
              );
            })}
          </span>,
        ];
      })}
    </code>
  );
}

/** A sentence's `words` as code, without the marks. */
function withCode(text: string): ReactNode[] {
  return text.split(/`([^`\n]+)`/).map((piece, i) => {
    const key = `${i}`;
    return i % 2 ? <code key={key}>{piece}</code> : piece;
  });
}

/** A round's words. Lines between ``` are code and keep their spaces. */
export function RoundText({ text }: { text: string }) {
  // words, then a fence's language and its code, then words again
  const pieces = text.split(/^```(.*)\n([\s\S]*?)(?:^```.*\n?|$(?![\s\S]))/m);
  return pieces.map((piece, i) => {
    const key = `${i}`;
    const trimmed = piece.replace(/^\n+|\s+$/g, "");
    if (i % 3 === 2) return <Code key={key} code={trimmed} lang={pieces[i - 1].trim() || undefined} />;
    if (i % 3 === 1 || !trimmed) return null;
    return <span key={key}>{withCode(trimmed)}</span>;
  });
}
