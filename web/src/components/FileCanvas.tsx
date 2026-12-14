import { lazy, type ReactNode, Suspense, useEffect, useRef, useState } from "react";
import { chatFileUrl, type Side } from "../api";
import { bundlePage } from "./bundle";
import { fence, fileKind, hasSourceView, langOf } from "./files";

const Markdown = lazy(() => import("./Markdown").then((m) => ({ default: m.Markdown })));
const FileView = lazy(() => import("./FileViews").then((m) => ({ default: m.FileView })));

const MAX_TEXT_CHARS = 400_000;

type Props = {
  chatId: string;
  side: Side;
  /** What the answer is called on the page; by default "Answer A" or "Answer B". */
  label?: string;
  path: string;
  files: string[];
  /** Signed base URL for the side's files; without it, previews fall back to the cookie URL. */
  previewBase?: string;
  onSelect: (path: string) => void;
  onClose: () => void;
};

type Text = { state: "loading" } | { state: "error" } | { state: "ok"; text: string; clipped: boolean };

function useFileText(url: string, enabled: boolean): Text {
  const [text, setText] = useState<Text>({ state: "loading" });
  useEffect(() => {
    if (!enabled) return;
    const abort = new AbortController();
    setText({ state: "loading" });
    fetch(url, { signal: abort.signal, credentials: "same-origin" })
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(String(r.status)))))
      .then((t) =>
        setText({ state: "ok", text: t.slice(0, MAX_TEXT_CHARS), clipped: t.length > MAX_TEXT_CHARS }),
      )
      .catch(() => {
        if (!abort.signal.aborted) setText({ state: "error" });
      });
    return () => abort.abort();
  }, [url, enabled]);
  return text;
}

function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

/** The page at `path` with its own styles, scripts and images inlined, ready for a frame that can load nothing. */
function useBundledPage(chatId: string, side: Side, path: string, files: string[], enabled: boolean): Text {
  const [page, setPage] = useState<Text>({ state: "loading" });
  const fileList = files.join("\n");
  useEffect(() => {
    if (!enabled) return;
    let live = true;
    setPage({ state: "loading" });
    const get = (p: string) =>
      fetch(chatFileUrl(chatId, side, p), { credentials: "same-origin" }).then((r) =>
        r.ok ? r : Promise.reject(new Error(String(r.status))),
      );
    bundlePage(path, fileList.split("\n"), {
      text: (p) => get(p).then((r) => r.text()),
      dataUrl: (p) =>
        get(p)
          .then((r) => r.blob())
          .then(blobToDataUrl),
    })
      .then((html) => live && setPage({ state: "ok", text: html, clipped: false }))
      .catch(() => live && setPage({ state: "error" }));
    return () => {
      live = false;
    };
  }, [chatId, side, path, fileList, enabled]);
  return page;
}

/** `html` with a <base> so its relative URLs resolve against `fileUrl`'s folder. */
export function withBase(html: string, fileUrl: string): string {
  const base = `<base href="${fileUrl.replace(/[^/]*$/, "").replace(/"/g, "%22")}">`;
  const head = html.match(/<head[^>]*>/i);
  if (head?.index !== undefined) {
    const at = head.index + head[0].length;
    return html.slice(0, at) + base + html.slice(at);
  }
  return base + html;
}

/** A side panel that previews a file an answer made: rendered, or as highlighted source. */
export function FileCanvas({ chatId, side, label, path, files, previewBase, onSelect, onClose }: Props) {
  const url = chatFileUrl(chatId, side, path);
  // The preview frame has no origin, so the browser sends it no cookie: its page, scripts and styles load
  // through the signed link, where relative paths resolve to the answer's other files.
  const frameUrl = previewBase ? `${previewBase}/${path.split("/").map(encodeURIComponent).join("/")}` : url;
  const kind = fileKind(path);
  const renderable = hasSourceView(kind);
  // The view resets to Preview when another file is picked.
  const [choice, setChoice] = useState<{ path: string; view: "preview" | "code" }>({ path, view: "preview" });
  const view = choice.path === path ? choice.view : "preview";
  const setView = (v: "preview" | "code") => setChoice({ path, view: v });
  const showCode = kind === "code" || (renderable && view === "code");
  const previewHtml = kind === "html" && !showCode;
  const needsText = showCode || kind === "markdown";
  const fileText = useFileText(url, needsText);
  const page = useBundledPage(chatId, side, path, files, previewHtml);
  const text = previewHtml ? page : fileText;
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  let body: ReactNode;
  if ((needsText || previewHtml) && text.state !== "ok") {
    body = (
      <p className="muted canvas-note" role="status">
        {text.state === "loading" ? "Loading…" : "Couldn't load this file."}
      </p>
    );
  } else if (showCode && text.state === "ok") {
    body = (
      <div className="canvas-doc">
        <Suspense fallback={<pre className="tool-pre">{text.text}</pre>}>
          <Markdown text={fence(text.text, langOf(path))} />
        </Suspense>
        {text.clipped && (
          <p className="muted">The file is too long to show in full. Open it to see the rest.</p>
        )}
      </div>
    );
  } else if (kind === "markdown" && text.state === "ok") {
    body = (
      <div className="canvas-doc">
        <Suspense fallback={<pre className="tool-pre">{text.text}</pre>}>
          <Markdown text={text.text} />
        </Suspense>
      </div>
    );
  } else if (previewHtml && text.state === "ok") {
    // The page goes into the frame as srcdoc with its files inlined, rather than as a URL to load: some
    // browsers and extensions block every request a frame makes. The <base> covers anything not inlined.
    // Never allow-same-origin: the files are untrusted.
    body = (
      <iframe
        className="canvas-frame"
        sandbox="allow-scripts"
        title={`Preview of ${path}`}
        srcDoc={withBase(text.text, new URL(frameUrl, window.location.href).href)}
      />
    );
  } else if (kind === "image" || kind === "svg") {
    body = (
      <div className="canvas-image">
        <img src={frameUrl} alt={path} />
      </div>
    );
  } else {
    body = (
      <Suspense fallback={<p className="muted canvas-note">Loading…</p>}>
        <FileView kind={kind} path={path} url={url} view="preview" />
      </Suspense>
    );
  }

  return (
    <aside className="canvas" aria-label={`File ${path}`}>
      <div className="canvas-head">
        <div className="canvas-title">
          <span className="canvas-side">{label ?? (side === "a" ? "Answer A" : "Answer B")}</span>
          {files.length > 1 ? (
            <select aria-label="File" value={path} onChange={(e) => onSelect(e.target.value)}>
              {files.map((f) => (
                <option key={f} value={f}>
                  {f}
                </option>
              ))}
            </select>
          ) : (
            <span className="canvas-path">{path}</span>
          )}
        </div>
        <div className="canvas-actions">
          {renderable && (
            <fieldset className="segmented" aria-label="View">
              <button
                type="button"
                className="seg-btn"
                aria-pressed={view === "preview"}
                onClick={() => setView("preview")}
              >
                Preview
              </button>
              <button
                type="button"
                className="seg-btn"
                aria-pressed={view === "code"}
                onClick={() => setView("code")}
              >
                Code
              </button>
            </fieldset>
          )}
          <a className="canvas-btn" href={url} target="_blank" rel="noopener noreferrer">
            Open
          </a>
          <a className="canvas-btn" href={url} download={path.split("/").pop()}>
            Download
          </a>
          <button
            ref={closeRef}
            type="button"
            className="canvas-btn"
            aria-label="Close preview"
            onClick={onClose}
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              aria-hidden="true"
            >
              <path d="M6 6l12 12M18 6 6 18" />
            </svg>
          </button>
        </div>
      </div>
      <div className="canvas-body">{body}</div>
    </aside>
  );
}
