/**
 * Rendered views for the file kinds a browser can't show on its own: PDF, Word, Excel, CSV, PowerPoint, Jupyter
 * notebooks, archives, fonts, audio and video, and anything else that turns out to be text.
 *
 * Every view reads the file's bytes and renders them here: nothing from the file runs as script, and the only
 * frames are sandboxed with no permissions.
 */
import { type ReactNode, useEffect, useMemo, useState } from "react";
import { type FileKind, fence, langOf, mediaTypeOf } from "./files";
import { Markdown } from "./Markdown";
import { PdfViewer } from "./PdfViewer";
import { SlidesViewer } from "./SlidesViewer";

const MAX_ROWS = 1000;
const MAX_COLS = 60;
const MAX_ENTRIES = 2000;
const SNIFF_BYTES = 8192;
const MAX_TEXT_CHARS = 400_000;

type Bytes = { state: "loading" } | { state: "error" } | { state: "ok"; data: ArrayBuffer };

function useBytes(url: string): Bytes {
  const [bytes, setBytes] = useState<Bytes>({ state: "loading" });
  useEffect(() => {
    const abort = new AbortController();
    setBytes({ state: "loading" });
    fetch(url, { signal: abort.signal, credentials: "same-origin" })
      .then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(new Error(String(r.status)))))
      .then((data) => setBytes({ state: "ok", data }))
      .catch(() => {
        if (!abort.signal.aborted) setBytes({ state: "error" });
      });
    return () => abort.abort();
  }, [url]);
  return bytes;
}

/** An object URL for `data`, revoked when it changes or the view goes away. */
function useObjectUrl(data: ArrayBuffer | Uint8Array | undefined, type: string): string | undefined {
  const url = useMemo(
    () => (data ? URL.createObjectURL(new Blob([data as BlobPart], { type })) : undefined),
    [data, type],
  );
  useEffect(
    () => () => {
      if (url) URL.revokeObjectURL(url);
    },
    [url],
  );
  return url;
}

const Note = ({ children, alert }: { children: ReactNode; alert?: boolean }) => (
  <p className="muted canvas-note" role={alert ? "alert" : "status"}>
    {children}
  </p>
);

const size = (n: number) =>
  n < 1024 ? `${n} B` : n < 1024 ** 2 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1024 ** 2).toFixed(1)} MB`;

type Props = { kind: FileKind; path: string; url: string; view: "preview" | "code" };

export function FileView({ kind, path, url, view }: Props) {
  const bytes = useBytes(url);
  if (bytes.state === "loading") return <Note>Loading…</Note>;
  if (bytes.state === "error") return <Note alert>Couldn't load this file.</Note>;
  const data = bytes.data;
  if (view === "code") return <TextView path={path} data={data} />;
  switch (kind) {
    case "pdf":
      return <PdfViewer data={data} />;
    case "video":
    case "audio":
      return <MediaView kind={kind} path={path} data={data} />;
    case "docx":
      return <DocxView data={data} path={path} />;
    case "sheet":
      return <SheetView data={data} />;
    case "table":
      return <CsvView data={data} path={path} />;
    case "slides":
      return <SlidesViewer data={data} />;
    case "notebook":
      return <NotebookView data={data} />;
    case "archive":
      return <ArchiveView data={data} />;
    case "font":
      return <FontView data={data} path={path} />;
    default:
      return <UnknownView data={data} path={path} />;
  }
}

function decode(data: ArrayBuffer): string {
  return new TextDecoder("utf-8").decode(data);
}

function TextView({ path, data, lang }: { path: string; data: ArrayBuffer; lang?: string }) {
  const text = decode(data);
  return (
    <div className="canvas-doc">
      <Markdown text={fence(text.slice(0, MAX_TEXT_CHARS), lang ?? langOf(path))} />
      {text.length > MAX_TEXT_CHARS && (
        <p className="muted">The file is too long to show in full. Open it to see the rest.</p>
      )}
    </div>
  );
}

function MediaView({ kind, path, data }: { kind: "video" | "audio"; path: string; data: ArrayBuffer }) {
  const src = useObjectUrl(data, mediaTypeOf(path));
  if (!src) return null;
  return (
    <div className="canvas-media">
      {kind === "video" ? (
        // biome-ignore lint/a11y/useMediaCaption: files an agent made come with no captions
        <video src={src} controls />
      ) : (
        // biome-ignore lint/a11y/useMediaCaption: files an agent made come with no captions
        <audio src={src} controls />
      )}
    </div>
  );
}

/** A page of untrusted HTML in a frame that can run nothing and load nothing. */
function SafeHtml({ html, title }: { html: string; title: string }) {
  const doc = `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'"><style>body{font:15px/1.6 system-ui,sans-serif;max-width:820px;margin:24px auto;padding:0 24px;color:#1f2328;background:#fff}img{max-width:100%}table{border-collapse:collapse}td,th{border:1px solid #d0d7de;padding:4px 8px}</style>${html}`;
  return <iframe className="canvas-frame" sandbox="" title={title} srcDoc={doc} />;
}

function DocxView({ data, path }: { data: ArrayBuffer; path: string }) {
  const [html, setHtml] = useState<string | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let live = true;
    import("mammoth")
      .then((m) => (m.default ?? m).convertToHtml({ arrayBuffer: data }))
      .then((r) => live && setHtml(r.value))
      .catch(() => live && setError(true));
    return () => {
      live = false;
    };
  }, [data]);
  if (error) return <Note alert>Couldn't read this Word file. Download it to open it elsewhere.</Note>;
  if (html === null) return <Note>Loading…</Note>;
  return <SafeHtml html={html} title={`Preview of ${path}`} />;
}

type Cell = string | number | boolean | Date | null;

function Table({ rows }: { rows: Cell[][] }) {
  const shown = rows.slice(0, MAX_ROWS).map((r) => r.slice(0, MAX_COLS));
  const cols = Math.max(0, ...shown.map((r) => r.length));
  const show = (v: Cell) => (v instanceof Date ? v.toISOString().slice(0, 10) : v === null ? "" : String(v));
  const [head, ...body] = shown;
  return (
    <div className="canvas-table-wrap">
      <table className="canvas-table">
        {head && (
          <thead>
            <tr>
              {Array.from({ length: cols }, (_, i) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: columns have no identity but their place
                <th key={i}>{show(head[i] ?? null)}</th>
              ))}
            </tr>
          </thead>
        )}
        <tbody>
          {body.map((row, r) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: rows have no identity but their place
            <tr key={r}>
              {Array.from({ length: cols }, (_, i) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: columns have no identity but their place
                <td key={i}>{show(row[i] ?? null)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {(rows.length > MAX_ROWS || rows.some((r) => r.length > MAX_COLS)) && (
        <p className="muted canvas-note">
          Showing the first {MAX_ROWS} rows and {MAX_COLS} columns. Download the file to see all of it.
        </p>
      )}
    </div>
  );
}

function SheetView({ data }: { data: ArrayBuffer }) {
  const [sheets, setSheets] = useState<{ sheet: string; data: Cell[][] }[] | null>(null);
  const [error, setError] = useState(false);
  const [pick, setPick] = useState(0);
  useEffect(() => {
    let live = true;
    import("read-excel-file/browser")
      .then((m) => m.default(data))
      .then((s) => live && setSheets(s as { sheet: string; data: Cell[][] }[]))
      .catch(() => live && setError(true));
    return () => {
      live = false;
    };
  }, [data]);
  if (error) return <Note alert>Couldn't read this spreadsheet. Download it to open it elsewhere.</Note>;
  if (!sheets) return <Note>Loading…</Note>;
  const current = sheets[pick] ?? sheets[0];
  return (
    <div className="canvas-sheet">
      {sheets.length > 1 && (
        <fieldset className="segmented canvas-sheet-tabs">
          <legend className="sr-only">Sheet</legend>
          {sheets.map((s, i) => (
            <button
              key={s.sheet}
              type="button"
              className="seg-btn"
              aria-pressed={i === pick}
              onClick={() => setPick(i)}
            >
              {s.sheet}
            </button>
          ))}
        </fieldset>
      )}
      {current && current.data.length > 0 ? <Table rows={current.data} /> : <Note>This sheet is empty.</Note>}
    </div>
  );
}

/** Rows of a CSV or TSV file, quoted fields included. */
export function parseDelimited(text: string, sep: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') {
        field += '"';
        i++;
      } else if (c === '"') quoted = false;
      else field += c;
    } else if (c === '"' && field === "") quoted = true;
    else if (c === sep) {
      row.push(field);
      field = "";
    } else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      row.push(field);
      rows.push(row);
      row = [];
      field = "";
      if (rows.length > MAX_ROWS) return rows;
    } else field += c;
  }
  if (field !== "" || row.length) rows.push([...row, field]);
  return rows;
}

function CsvView({ data, path }: { data: ArrayBuffer; path: string }) {
  const rows = useMemo(
    () => parseDelimited(decode(data), path.toLowerCase().endsWith(".tsv") ? "\t" : ","),
    [data, path],
  );
  return rows.length ? <Table rows={rows} /> : <Note>This file is empty.</Note>;
}

type NbOutput = { output_type: string; text?: string | string[]; data?: Record<string, string | string[]> };
type NbCell = { cell_type: string; source: string | string[]; outputs?: NbOutput[] };
const joined = (v: string | string[] | undefined) => (Array.isArray(v) ? v.join("") : (v ?? ""));

function NotebookView({ data }: { data: ArrayBuffer }) {
  const nb = useMemo(() => {
    try {
      return JSON.parse(decode(data)) as {
        cells?: NbCell[];
        metadata?: { language_info?: { name?: string } };
      };
    } catch {
      return null;
    }
  }, [data]);
  if (!nb?.cells) return <Note alert>Couldn't read this notebook.</Note>;
  const lang = nb.metadata?.language_info?.name ?? "python";
  return (
    <div className="canvas-doc canvas-notebook">
      {nb.cells.map((cell, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: cells have no identity but their place
        <section key={i} className={`nb-cell nb-${cell.cell_type}`}>
          {cell.cell_type === "markdown" ? (
            <Markdown text={joined(cell.source)} />
          ) : (
            <Markdown text={fence(joined(cell.source), cell.cell_type === "code" ? lang : "")} />
          )}
          {cell.outputs?.map((o, j) => {
            const png = o.data?.["image/png"];
            const jpeg = o.data?.["image/jpeg"];
            const text = joined(o.text) || joined(o.data?.["text/plain"]);
            return (
              // biome-ignore lint/suspicious/noArrayIndexKey: outputs have no identity but their place
              <div key={j} className="nb-output">
                {png || jpeg ? (
                  <img
                    src={`data:image/${png ? "png" : "jpeg"};base64,${joined(png ?? jpeg).replace(/\s/g, "")}`}
                    alt="Cell output"
                  />
                ) : text ? (
                  <pre>{text}</pre>
                ) : null}
              </div>
            );
          })}
        </section>
      ))}
    </div>
  );
}

function ArchiveView({ data }: { data: ArrayBuffer }) {
  const [entries, setEntries] = useState<{ name: string; size: number }[] | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let live = true;
    import("fflate")
      .then(({ unzipSync }) => {
        const found: { name: string; size: number }[] = [];
        // Only lists: every entry is filtered out before it is inflated.
        unzipSync(new Uint8Array(data), {
          filter: (f) => {
            if (found.length < MAX_ENTRIES) found.push({ name: f.name, size: f.originalSize });
            return false;
          },
        });
        if (live) setEntries(found);
      })
      .catch(() => live && setError(true));
    return () => {
      live = false;
    };
  }, [data]);
  if (error) return <Note alert>Couldn't read this archive.</Note>;
  if (!entries) return <Note>Loading…</Note>;
  const files = entries.filter((e) => !e.name.endsWith("/"));
  return (
    <div className="canvas-doc">
      <p className="muted">
        {files.length} {files.length === 1 ? "file" : "files"}, {size(files.reduce((t, e) => t + e.size, 0))}{" "}
        unpacked
      </p>
      <ul className="canvas-archive">
        {files.map((e) => (
          <li key={e.name}>
            <span>{e.name}</span>
            <span className="muted">{size(e.size)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function FontView({ data, path }: { data: ArrayBuffer; path: string }) {
  const family = useMemo(() => `preview-${Math.random().toString(36).slice(2)}`, []);
  const [state, setState] = useState<"loading" | "ok" | "error">("loading");
  useEffect(() => {
    const face = new FontFace(family, data);
    face
      .load()
      .then((f) => {
        document.fonts.add(f);
        setState("ok");
      })
      .catch(() => setState("error"));
    return () => {
      document.fonts.delete(face);
    };
  }, [data, family]);
  if (state === "error") return <Note alert>Couldn't read this font.</Note>;
  if (state === "loading") return <Note>Loading…</Note>;
  return (
    <div className="canvas-doc canvas-font" style={{ fontFamily: family }}>
      <p className="muted" style={{ fontFamily: "inherit" }}>
        {path.split("/").pop()}
      </p>
      {[48, 32, 20, 14].map((px) => (
        <p key={px} style={{ fontSize: px, lineHeight: 1.25, margin: "0 0 16px" }}>
          The quick brown fox jumps over the lazy dog 0123456789
        </p>
      ))}
      <p style={{ fontSize: 20 }}>ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz</p>
    </div>
  );
}

/** Text if the bytes read as text, else the size and the first bytes in hex. */
function UnknownView({ data, path }: { data: ArrayBuffer; path: string }) {
  const head = new Uint8Array(data, 0, Math.min(SNIFF_BYTES, data.byteLength));
  const looksText =
    !head.includes(0) && !new TextDecoder("utf-8", { fatal: false }).decode(head).includes("�");
  if (looksText) return <TextView path={path} data={data} lang={langOf(path)} />;
  const hex = Array.from(head.slice(0, 256), (b) => b.toString(16).padStart(2, "0"))
    .join(" ")
    .replace(/((?:\S\S ){16})/g, "$1\n");
  return (
    <div className="canvas-doc">
      <p className="muted">
        A {size(data.byteLength)} file this page can't draw. Download it to open it in the app it was made
        for. Its first bytes:
      </p>
      <pre className="tool-pre">{hex}</pre>
    </div>
  );
}
