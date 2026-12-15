/**
 * A PDF viewer for the file canvas: pages drawn by pdf.js with selectable text, a page counter to jump with, and
 * zoom (fit to width, or a set size). Pages are drawn only near the view, so long documents open quickly.
 * Scripts and forms in the PDF never run.
 */
import type { PDFDocumentProxy, PDFPageProxy, RenderTask } from "pdfjs-dist";
import { type KeyboardEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";

type PdfJs = typeof import("pdfjs-dist");
type Size = { w: number; h: number };

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];
const GAP = 16;
const PAD = 24;
// The most pixels one page's canvas may have, so a large page at a high zoom can't exhaust the GPU.
const MAX_PIXELS = 16_000_000;

let loading: Promise<PdfJs> | null = null;
function loadPdfJs(): Promise<PdfJs> {
  loading ??= (async () => {
    const pdfjs = await import("pdfjs-dist");
    const worker = await import("pdfjs-dist/build/pdf.worker.min.mjs?url");
    pdfjs.GlobalWorkerOptions.workerSrc = worker.default;
    return pdfjs;
  })();
  return loading;
}

function useWidth(el: React.RefObject<HTMLElement | null>): number {
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const node = el.current;
    if (!node) return;
    setWidth(node.clientWidth);
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => setWidth(node.clientWidth));
    ro.observe(node);
    return () => ro.disconnect();
  }, [el]);
  return width;
}

function PdfPage({
  pdfjs,
  doc,
  n,
  size,
  scale,
  root,
}: {
  pdfjs: PdfJs;
  doc: PDFDocumentProxy;
  n: number;
  size: Size;
  scale: number;
  root: HTMLElement | null;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(false);
  const [drawn, setDrawn] = useState(false);

  useEffect(() => {
    const node = box.current;
    if (!node || typeof IntersectionObserver === "undefined") {
      setNear(true);
      return;
    }
    const io = new IntersectionObserver(([entry]) => setNear(entry.isIntersecting), {
      root,
      rootMargin: "800px 0px",
    });
    io.observe(node);
    return () => io.disconnect();
  }, [root]);

  useEffect(() => {
    const node = box.current;
    if (!near || !node) return;
    let cancelled = false;
    let task: RenderTask | null = null;
    let text: { cancel: () => void } | null = null;
    // a quick zoom only draws once it settles
    const timer = window.setTimeout(async () => {
      try {
        const page: PDFPageProxy = await doc.getPage(n);
        if (cancelled) return;
        const viewport = page.getViewport({ scale });
        const ratio = Math.min(
          window.devicePixelRatio || 1,
          Math.sqrt(MAX_PIXELS / (viewport.width * viewport.height)),
        );
        const canvas = document.createElement("canvas");
        canvas.width = Math.floor(viewport.width * ratio);
        canvas.height = Math.floor(viewport.height * ratio);
        canvas.style.width = `${viewport.width}px`;
        canvas.style.height = `${viewport.height}px`;
        task = page.render({
          canvas,
          viewport,
          transform: ratio === 1 ? undefined : [ratio, 0, 0, ratio, 0, 0],
          // form fields and their filled-in values are painted onto the page; there is no live form to type in
          annotationMode: pdfjs.AnnotationMode.ENABLE,
        });
        await task.promise;
        if (cancelled) return;
        const layer = document.createElement("div");
        layer.className = "textLayer";
        const textLayer = new pdfjs.TextLayer({
          textContentSource: page.streamTextContent(),
          container: layer,
          viewport,
        });
        text = textLayer;
        node.style.setProperty("--total-scale-factor", String(scale));
        node.replaceChildren(canvas, layer);
        setDrawn(true);
        await textLayer.render().catch(() => {});
      } catch {
        // a cancelled render rejects; the next one draws the page
      }
    }, 120);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      task?.cancel();
      text?.cancel();
    };
  }, [near, doc, n, scale, pdfjs]);

  return (
    <div
      ref={box}
      className={drawn ? "pdf-page" : "pdf-page blank"}
      role="img"
      aria-label={`Page ${n}`}
      data-page={n}
      style={{ width: size.w * scale, height: size.h * scale }}
    />
  );
}

export function PdfViewer({ data }: { data: ArrayBuffer }) {
  const [state, setState] = useState<
    | { kind: "loading" }
    | { kind: "error" }
    | { kind: "ok"; pdfjs: PdfJs; doc: PDFDocumentProxy; sizes: Size[] }
  >({ kind: "loading" });
  const [zoom, setZoom] = useState<"fit" | number>("fit");
  const [page, setPage] = useState(1);
  const [typed, setTyped] = useState<string | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const [root, setRoot] = useState<HTMLDivElement | null>(null);
  const width = useWidth(scroller);

  useEffect(() => {
    let live = true;
    let destroy: (() => void) | undefined;
    (async () => {
      const pdfjs = await loadPdfJs();
      const task = pdfjs.getDocument({ data: new Uint8Array(data.slice(0)), enableXfa: false });
      destroy = () => void task.destroy();
      const doc = await task.promise;
      const sizes: Size[] = [];
      for (let n = 1; n <= doc.numPages; n++) {
        const vp = (await doc.getPage(n)).getViewport({ scale: 1 });
        sizes.push({ w: vp.width, h: vp.height });
        if (!live) return;
      }
      if (live) setState({ kind: "ok", pdfjs, doc, sizes });
    })().catch(() => live && setState({ kind: "error" }));
    return () => {
      live = false;
      destroy?.();
    };
  }, [data]);

  const sizes = state.kind === "ok" ? state.sizes : [];
  const widest = useMemo(() => Math.max(1, ...sizes.map((s) => s.w)), [sizes]);
  const fit = width > 0 ? Math.max(0.25, (width - PAD * 2) / widest) : 1;
  const scale = zoom === "fit" ? fit : zoom;
  const total = sizes.length;

  // The page counter follows the page that fills the middle of the view.
  const onScroll = useCallback(() => {
    const el = scroller.current;
    if (!el) return;
    const middle = el.scrollTop + el.clientHeight / 3;
    let top = PAD;
    for (let i = 0; i < sizes.length; i++) {
      const h = sizes[i].h * scale;
      if (middle < top + h + GAP) {
        setPage(i + 1);
        return;
      }
      top += h + GAP;
    }
    setPage(sizes.length);
  }, [sizes, scale]);

  const goTo = (n: number) => {
    const el = scroller.current;
    if (!el || total === 0) return;
    const target = Math.min(total, Math.max(1, n));
    const node = el.querySelector<HTMLElement>(`[data-page="${target}"]`);
    if (node) el.scrollTo({ top: node.offsetTop - PAD, behavior: "smooth" });
    setPage(target);
  };

  // Zooming keeps the same place in the document in view.
  const setScale = (next: "fit" | number) => {
    const el = scroller.current;
    if (el) {
      const at = el.scrollTop / Math.max(1, el.scrollHeight);
      requestAnimationFrame(() => {
        el.scrollTop = at * el.scrollHeight;
      });
    }
    setZoom(next);
  };
  const zoomBy = (dir: 1 | -1) => {
    const next =
      dir > 0
        ? (ZOOMS.find((z) => z > scale + 0.01) ?? ZOOMS[ZOOMS.length - 1])
        : ([...ZOOMS].reverse().find((z) => z < scale - 0.01) ?? ZOOMS[0]);
    setScale(next);
  };

  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if ((e.target as HTMLElement).tagName === "INPUT") return;
    if (e.key === "ArrowRight") {
      e.preventDefault();
      goTo(page + 1);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      goTo(page - 1);
    } else if ((e.key === "=" || e.key === "+") && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      zoomBy(1);
    } else if (e.key === "-" && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      zoomBy(-1);
    }
  };

  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: the arrow keys page through the document
    <div className="pdf-viewer" onKeyDown={onKey}>
      <div className="viewer-bar" role="toolbar" aria-label="PDF">
        <div className="viewer-group">
          <button
            type="button"
            className="viewer-btn"
            aria-label="Previous page"
            disabled={page <= 1}
            onClick={() => goTo(page - 1)}
          >
            <Chevron dir="up" />
          </button>
          <button
            type="button"
            className="viewer-btn"
            aria-label="Next page"
            disabled={page >= total}
            onClick={() => goTo(page + 1)}
          >
            <Chevron dir="down" />
          </button>
          <label className="viewer-page">
            <span className="sr-only">Page</span>
            <input
              inputMode="numeric"
              value={typed ?? String(page)}
              onFocus={(e) => e.target.select()}
              onChange={(e) => setTyped(e.target.value.replace(/\D/g, ""))}
              onBlur={() => setTyped(null)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  goTo(Number(typed || page));
                  setTyped(null);
                  (e.target as HTMLInputElement).blur();
                }
              }}
              size={Math.max(2, String(total).length)}
            />
            <span className="muted">/ {total || "–"}</span>
          </label>
        </div>
        <div className="viewer-group">
          <button type="button" className="viewer-btn" aria-label="Zoom out" onClick={() => zoomBy(-1)}>
            <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
              <path d="M5 12h14" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
            </svg>
          </button>
          <span className="viewer-zoom" aria-live="polite">
            {Math.round(scale * 100)}%
          </span>
          <button type="button" className="viewer-btn" aria-label="Zoom in" onClick={() => zoomBy(1)}>
            <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
              <path d="M5 12h14M12 5v14" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
            </svg>
          </button>
          <button
            type="button"
            className="viewer-btn text"
            aria-pressed={zoom === "fit"}
            onClick={() => setScale("fit")}
          >
            Fit width
          </button>
        </div>
      </div>
      <div
        className="pdf-scroll"
        ref={(el) => {
          scroller.current = el;
          setRoot(el);
        }}
        onScroll={onScroll}
        // biome-ignore lint/a11y/noNoninteractiveTabindex: the pages scroll with the keyboard
        tabIndex={0}
      >
        {state.kind === "loading" && <p className="muted canvas-note">Loading…</p>}
        {state.kind === "error" && (
          <p className="muted canvas-note" role="alert">
            Couldn't read this PDF. Download it to open it elsewhere.
          </p>
        )}
        {state.kind === "ok" && (
          <div className="pdf-pages" style={{ padding: PAD, gap: GAP }}>
            {state.sizes.map((size, i) => (
              <PdfPage
                // biome-ignore lint/suspicious/noArrayIndexKey: a page is its number
                key={i}
                pdfjs={state.pdfjs}
                doc={state.doc}
                n={i + 1}
                size={size}
                scale={scale}
                root={root}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

export function Chevron({ dir }: { dir: "up" | "down" | "left" | "right" }) {
  const d = { up: "m6 15 6-6 6 6", down: "m6 9 6 6 6-6", left: "m15 6-6 6 6 6", right: "m9 6 6 6-6 6" }[dir];
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={d} />
    </svg>
  );
}
