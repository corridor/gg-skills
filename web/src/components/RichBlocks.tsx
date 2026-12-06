/**
 * Code blocks that answers often mean as pictures or pages: Mermaid diagrams, SVG drawings, and HTML.
 *
 * Answers are untrusted. Diagrams and drawings are shown as <img> of an SVG data URL, where nothing in them can
 * run. HTML runs only in a frame sandboxed without an origin, so it can't read the site's cookies or call its API.
 */
import { type ReactNode, useEffect, useState } from "react";

export type RichKind = "mermaid" | "svg" | "html";

export const richKind = (lang: string | undefined): RichKind | null =>
  lang === "mermaid" || lang === "svg" || lang === "html" ? lang : null;

const svgDataUrl = (svg: string) => `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;

type Mermaid = typeof import("mermaid").default;
let mermaidLoad: Promise<Mermaid> | null = null;
const loadMermaid = () => {
  mermaidLoad ??= import("mermaid").then(({ default: mermaid }) => {
    // Plain SVG text labels: HTML labels would need foreignObject, which an <img> may not draw.
    mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: "neutral", htmlLabels: false });
    return mermaid;
  });
  return mermaidLoad;
};
let diagramSeq = 0;

type Drawn = { state: "drawing" } | { state: "failed" } | { state: "ok"; src: string };

/** A Mermaid diagram, drawn once its code stops changing (an answer streams in). */
function MermaidDiagram({ code, fallback }: { code: string; fallback: ReactNode }) {
  const [drawn, setDrawn] = useState<Drawn>({ state: "drawing" });
  useEffect(() => {
    let live = true;
    const timer = setTimeout(async () => {
      try {
        const mermaid = await loadMermaid();
        if (!(await mermaid.parse(code, { suppressErrors: true }))) throw new Error("not a diagram");
        diagramSeq += 1;
        const { svg } = await mermaid.render(`answer-diagram-${diagramSeq}`, code);
        if (live) setDrawn({ state: "ok", src: svgDataUrl(svg) });
      } catch {
        if (live) setDrawn({ state: "failed" });
      }
    }, 250);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [code]);
  if (drawn.state === "failed") return <>{fallback}</>;
  if (drawn.state === "drawing") return <p className="muted md-rich-note">Drawing diagram…</p>;
  return (
    <div className="md-picture">
      <img src={drawn.src} alt="Diagram" />
    </div>
  );
}

export const VIEW_LABEL: Record<RichKind, string> = { mermaid: "Diagram", svg: "Drawing", html: "Preview" };

/** Diagrams and drawings open rendered; HTML opens as code, so a page doesn't reload on every streamed character. */
export const opensRendered = (kind: RichKind) => kind !== "html";

/** The rendered form of a rich code block. */
export function RichView({ kind, code, codeView }: { kind: RichKind; code: string; codeView: ReactNode }) {
  if (kind === "svg")
    return (
      <div className="md-picture">
        <img src={svgDataUrl(code)} alt="SVG drawing" />
      </div>
    );
  if (kind === "mermaid") return <MermaidDiagram code={code} fallback={codeView} />;
  // Never allow-same-origin: the page is untrusted.
  return <iframe className="md-html-frame" sandbox="allow-scripts" title="HTML preview" srcDoc={code} />;
}
