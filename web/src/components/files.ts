export type FileKind =
  | "html"
  | "markdown"
  | "image"
  | "svg"
  | "pdf"
  | "video"
  | "audio"
  | "docx"
  | "sheet"
  | "table"
  | "slides"
  | "notebook"
  | "archive"
  | "font"
  | "code"
  | "binary";

const CODE_LANG: Record<string, string> = {
  js: "javascript",
  mjs: "javascript",
  cjs: "javascript",
  jsx: "javascript",
  ts: "typescript",
  tsx: "typescript",
  py: "python",
  sh: "bash",
  bash: "bash",
  zsh: "bash",
  json: "json",
  ipynb: "json",
  css: "css",
  scss: "css",
  html: "xml",
  htm: "xml",
  xml: "xml",
  svg: "xml",
  yml: "yaml",
  yaml: "yaml",
  md: "markdown",
  sql: "sql",
  go: "go",
  rs: "rust",
  java: "java",
  diff: "diff",
  patch: "diff",
};
const TEXT = new Set([
  ...Object.keys(CODE_LANG),
  "txt",
  "csv",
  "tsv",
  "log",
  "toml",
  "ini",
  "cfg",
  "env",
  "rb",
  "php",
  "c",
  "h",
  "cpp",
  "hpp",
  "cs",
  "kt",
  "swift",
  "lua",
  "r",
  "tex",
]);
const IMAGE = new Set(["png", "jpg", "jpeg", "gif", "webp", "avif", "bmp", "ico", "apng", "jfif"]);
const VIDEO: Record<string, string> = {
  mp4: "video/mp4",
  m4v: "video/mp4",
  webm: "video/webm",
  mov: "video/quicktime",
  ogv: "video/ogg",
};
const AUDIO: Record<string, string> = {
  mp3: "audio/mpeg",
  wav: "audio/wav",
  ogg: "audio/ogg",
  oga: "audio/ogg",
  opus: "audio/ogg",
  m4a: "audio/mp4",
  aac: "audio/aac",
  flac: "audio/flac",
  weba: "audio/webm",
};
const FONT = new Set(["ttf", "otf", "woff", "woff2"]);
const ARCHIVE = new Set(["zip", "jar", "whl", "epub", "skill"]);

export const extOf = (path: string) => {
  const name = path.split("/").pop() ?? "";
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : name.toLowerCase();
};

export function fileKind(path: string): FileKind {
  const ext = extOf(path);
  if (ext === "html" || ext === "htm") return "html";
  if (ext === "md" || ext === "markdown") return "markdown";
  if (ext === "svg") return "svg";
  if (ext === "pdf") return "pdf";
  if (IMAGE.has(ext)) return "image";
  if (ext in VIDEO) return "video";
  if (ext in AUDIO) return "audio";
  if (ext === "docx") return "docx";
  if (ext === "xlsx" || ext === "xlsm") return "sheet";
  if (ext === "csv" || ext === "tsv") return "table";
  if (ext === "pptx") return "slides";
  if (ext === "ipynb") return "notebook";
  if (ARCHIVE.has(ext)) return "archive";
  if (FONT.has(ext)) return "font";
  if (TEXT.has(ext) || ["dockerfile", "makefile", "readme", "license"].includes(ext)) return "code";
  return "binary";
}

/** The media type a browser needs to play an audio or video file. */
export const mediaTypeOf = (path: string) => VIDEO[extOf(path)] ?? AUDIO[extOf(path)] ?? "";

/** Kinds with a rendered view and a source view to switch between. */
export const hasSourceView = (kind: FileKind) =>
  kind === "html" || kind === "markdown" || kind === "svg" || kind === "table" || kind === "notebook";

/** The highlight language for a file, or "" for plain text. */
export const langOf = (path: string) => CODE_LANG[extOf(path)] ?? "";

/** A fenced code block that no line of `code` can close early. */
export function fence(code: string, lang: string): string {
  const longest = Math.max(2, ...(code.match(/`+/g) ?? []).map((m) => m.length));
  const ticks = "`".repeat(longest + 1);
  return `${ticks}${lang}\n${code}\n${ticks}`;
}
