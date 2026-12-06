import type { Element, ElementContent, Root, Text } from "hast";
import {
  type ComponentProps,
  createContext,
  isValidElement,
  type ReactNode,
  useContext,
  useState,
} from "react";
import "katex/dist/katex.min.css";
import ReactMarkdown, { type Components, defaultUrlTransform, type Options } from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import { resolvePath } from "./bundle";
import { rehypeHighlightCode } from "./highlight";
import { opensRendered, RichView, richKind, VIEW_LABEL } from "./RichBlocks";
import { prismStyle } from "./reveal";

/** The files an answer made, so the answer's text can show its own images. */
export type FileRefs = {
  files: string[];
  url: (path: string) => string;
  open?: (path: string) => void;
};

const FilesContext = createContext<FileRefs | null>(null);

/** The answer file `ref` names: by path (absolute in the sandbox's /workspace, or relative), else by a unique name. */
export function findFile(ref: string, files: string[]): string | null {
  const clean = ref
    .trim()
    .replace(/^file:\/\//, "")
    .replace(/^\/workspace\//, "/");
  const path = resolvePath("", clean);
  if (path && files.includes(path)) return path;
  const name = clean.split(/[?#]/)[0].split("/").pop();
  const named = name ? files.filter((f) => f.split("/").pop() === name) : [];
  return named.length === 1 ? named[0] : null;
}

const DATA_IMAGE = /^data:image\/(?:png|jpe?g|gif|webp|avif|svg\+xml)[;,]/i;

/** Plain text of a rendered node tree, for the copy button. */
function textOf(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (isValidElement<{ children?: ReactNode }>(node)) return textOf(node.props.children);
  return "";
}

function CodeBlock({ children, ...rest }: ComponentProps<"pre">) {
  const [copied, setCopied] = useState(false);
  const code = isValidElement<{ className?: string; children?: ReactNode }>(children) ? children : null;
  const lang = code?.props.className?.match(/language-([\w+-]+)/)?.[1];
  const rich = richKind(lang);
  const [rendered, setRendered] = useState(rich ? opensRendered(rich) : false);
  const source = () => textOf(children).replace(/\n$/, "");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(source());
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard can be unavailable (insecure origin, denied permission); nothing to do.
    }
  };
  const codeView = <pre {...rest}>{children}</pre>;
  return (
    <div className="md-code">
      <div className="md-code-head">
        <span>{lang ?? "text"}</span>
        <span className="md-code-actions">
          {rich && (
            <fieldset className="segmented md-rich-switch" aria-label="View">
              <button
                type="button"
                className="seg-btn"
                aria-pressed={rendered}
                onClick={() => setRendered(true)}
              >
                {VIEW_LABEL[rich]}
              </button>
              <button
                type="button"
                className="seg-btn"
                aria-pressed={!rendered}
                onClick={() => setRendered(false)}
              >
                Code
              </button>
            </fieldset>
          )}
          <button type="button" onClick={copy}>
            {copied ? "Copied" : "Copy"}
          </button>
        </span>
      </div>
      {rich && rendered ? <RichView kind={rich} code={source()} codeView={codeView} /> : codeView}
    </div>
  );
}

/** An answer's image: its own files and embedded data images show; anything remote stays a link (no tracking). */
function AnswerImage({ src, alt }: { src?: unknown; alt?: string }) {
  const refs = useContext(FilesContext);
  if (typeof src !== "string" || !src) return null;
  if (DATA_IMAGE.test(src)) return <img className="md-img" src={src} alt={alt ?? ""} />;
  const path = refs ? findFile(src, refs.files) : null;
  if (refs && path) {
    const img = <img className="md-img" src={refs.url(path)} alt={alt || path} loading="lazy" />;
    const open = refs.open;
    return open ? (
      <button type="button" className="md-img-open" title={`Open ${path}`} onClick={() => open(path)}>
        {img}
      </button>
    ) : (
      img
    );
  }
  return (
    <a href={src} target="_blank" rel="noopener noreferrer nofollow">
      {alt || src}
    </a>
  );
}

const components: Components = {
  pre: ({ node: _node, ...props }) => <CodeBlock {...props} />,
  a: ({ node: _node, ...props }) => <a {...props} target="_blank" rel="noopener noreferrer nofollow" />,
  // Answers are untrusted model output: never load remote images (tracking pixels), link to them instead.
  img: ({ src, alt }) => <AnswerImage src={src} alt={alt} />,
  table: ({ node: _node, ...props }) => (
    <div className="md-table">
      <table {...props} />
    </div>
  ),
};

// Bad TeX renders in red instead of throwing; \href and friends stay off because answers are untrusted.
const katexOptions = { throwOnError: false, strict: "ignore", trust: false } as const;

/**
 * Models often write \( \) and \[ \] for math, but remark-math only knows $ and $$.
 * Rewrite them outside code spans and fences so both styles render.
 */
export function normalizeMath(text: string): string {
  return text
    .split(/(```[\s\S]*?(?:```|$)|`[^`\n]*`)/)
    .map((part, i) =>
      i % 2
        ? part
        : part
            .replace(/\\\[([\s\S]+?)\\\]/g, (_m, tex: string) => `\n$$\n${tex.trim()}\n$$\n`)
            .replace(/\\\(([\s\S]+?)\\\)/g, (_m, tex: string) => `$${tex.trim()}$`),
    )
    .join("");
}

// The default drops data: URLs; embedded images are fine to show, data: anything else is not.
const urlTransform = (url: string, key: string) =>
  key === "src" && DATA_IMAGE.test(url) ? url : defaultUrlTransform(url);

const isKatex = (el: Element) => {
  const cls = el.properties?.className;
  return Array.isArray(cls) && cls.some((c) => String(c).startsWith("katex"));
};

/**
 * Gives the last rendered letters their settling look while an answer is being written: `ages` says, oldest first,
 * how long each of the newest letters has been on screen. Typeset math is left whole.
 */
export function rehypePrismTail(ages: number[]) {
  return (tree: Root) => {
    if (ages.length === 0) return;
    const found: { parent: Root | Element; node: Text }[] = [];
    const walk = (parent: Root | Element) => {
      for (const child of parent.children) {
        if (child.type === "text" && child.value.trim()) found.push({ parent, node: child });
        else if (child.type === "element" && !isKatex(child)) walk(child);
      }
    };
    walk(tree);
    let left = ages.length;
    for (let i = found.length - 1; i >= 0 && left > 0; i--) {
      const { parent, node } = found[i];
      const chars = Array.from(node.value);
      const take = Math.min(left, chars.length);
      const first = left - take;
      const spans: ElementContent[] = chars.slice(chars.length - take).map((ch, k) => ({
        type: "element",
        tagName: "span",
        properties: { style: prismStyle(ages[first + k]) },
        children: [{ type: "text", value: ch }],
      }));
      left = first;
      const keep = chars.slice(0, chars.length - take).join("");
      const replacement: ElementContent[] = keep ? [{ type: "text", value: keep }, ...spans] : spans;
      (parent.children as ElementContent[]).splice(parent.children.indexOf(node), 1, ...replacement);
    }
  };
}

/**
 * Renders agent output as GitHub-flavored markdown with LaTeX math, Mermaid diagrams, SVG drawings, HTML previews,
 * and the answer's own images. Raw HTML in the text is not rendered. `tail` styles the newest letters while the
 * answer is still being written.
 */
export function Markdown({ text, files, tail }: { text: string; files?: FileRefs; tail?: number[] }) {
  const rehypePlugins: NonNullable<Options["rehypePlugins"]> = [
    [rehypeKatex, katexOptions],
    rehypeHighlightCode,
  ];
  if (tail && tail.length > 0) rehypePlugins.push([rehypePrismTail, tail]);
  return (
    <FilesContext.Provider value={files ?? null}>
      <div className="md">
        <ReactMarkdown
          remarkPlugins={[remarkGfm, remarkMath]}
          rehypePlugins={rehypePlugins}
          components={components}
          urlTransform={urlTransform}
        >
          {normalizeMath(text)}
        </ReactMarkdown>
      </div>
    </FilesContext.Provider>
  );
}
