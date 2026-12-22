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

/** The highlight language for a file, or "" for plain text. */
export function langOf(path: string): string {
  const name = path.split("/").pop() ?? "";
  return CODE_LANG[name.slice(name.lastIndexOf(".") + 1).toLowerCase()] ?? "";
}

/** A fenced code block that no line of `code` can close early. */
export function fence(code: string, lang: string): string {
  const longest = Math.max(2, ...(code.match(/`+/g) ?? []).map((m) => m.length));
  const ticks = "`".repeat(longest + 1);
  return `${ticks}${lang}\n${code}\n${ticks}`;
}
