/** Loads Monaco, the editor of VS Code, on first use: it is large, so only a repo round's page pulls it in. */

import "@fontsource/jetbrains-mono/400.css";
import type * as Monaco from "monaco-editor";
import type { Theme } from "../theme";
import { PYTHON } from "./python";

export type MonacoApi = typeof Monaco;

export const FONT = '"JetBrains Mono", ui-monospace, Menlo, Consolas, monospace';
export const FONT_SIZE = 13.5;
export const themeName = (theme: Theme) => `gg-${theme}`;

let loading: Promise<MonacoApi> | null = null;

export function loadMonaco(): Promise<MonacoApi> {
  if (!loading) {
    loading = (async () => {
      const [monaco, editorWorker, tsWorker, jsonWorker] = await Promise.all([
        import("monaco-editor"),
        import("monaco-editor/editor/editor.worker?worker"),
        import("monaco-editor/language/typescript/ts.worker?worker"),
        import("monaco-editor/language/json/json.worker?worker"),
        // the editor measures its letters once, so the font has to be there first
        document.fonts?.load(`${FONT_SIZE}px ${FONT}`).catch(() => undefined),
      ]);
      self.MonacoEnvironment = {
        getWorker(_id: string, label: string) {
          if (label === "typescript" || label === "javascript") return new tsWorker.default();
          if (label === "json") return new jsonWorker.default();
          return new editorWorker.default();
        },
      };
      defineTheme(monaco, "dark");
      defineTheme(monaco, "light");
      monaco.languages.setMonarchTokensProvider("python", PYTHON);
      configureTypeScript(monaco);
      return monaco;
    })();
    loading.catch(() => {
      loading = null;
    });
  }
  return loading;
}

type Palette = Record<
  | "bg"
  | "side"
  | "line"
  | "plain"
  | "dim"
  | "active"
  | "keyword"
  | "string"
  | "fn"
  | "comment"
  | "number"
  | "self"
  | "type"
  | "ok"
  | "bad"
  | "selection",
  string
>;

/** The workspace's colours; rounds.css has the same ones for what's around the code. */
const PALETTES: Record<Theme, Palette> = {
  dark: {
    bg: "#16181D",
    side: "#101216",
    line: "#272B33",
    plain: "#DCDFE5",
    dim: "#9BA3AF",
    active: "#1D2027",
    keyword: "#C6A0FF",
    string: "#9AD69A",
    fn: "#7FB8FF",
    comment: "#828B99",
    number: "#F4AE7C",
    self: "#F29AA3",
    type: "#6FD3C7",
    ok: "#5CC98A",
    bad: "#FF8A80",
    selection: "#7FB8FF47",
  },
  light: {
    bg: "#FFFFFF",
    side: "#F6F7F8",
    line: "#E2E4E8",
    plain: "#24272E",
    dim: "#5A6270",
    active: "#F3F5F8",
    keyword: "#7C3AED",
    string: "#17734A",
    fn: "#1D5FD0",
    comment: "#667080",
    number: "#AD4A0A",
    self: "#B4235A",
    type: "#0B7285",
    ok: "#17734A",
    bad: "#B3261E",
    selection: "#1D5FD02E",
  },
};

function defineTheme(monaco: MonacoApi, name: Theme) {
  const c = PALETTES[name];
  const colour = (token: string, hex: string) => ({ token, foreground: hex.slice(1) });
  monaco.editor.defineTheme(themeName(name), {
    base: name === "dark" ? "vs-dark" : "vs",
    inherit: true,
    rules: [
      colour("", c.plain),
      colour("comment", c.comment),
      colour("keyword", c.keyword),
      colour("storage", c.keyword),
      colour("string", c.string),
      colour("string.escape", c.number),
      colour("string.key.json", c.fn),
      colour("string.value.json", c.string),
      colour("string.link", c.fn),
      colour("regexp", c.number),
      colour("number", c.number),
      colour("constant", c.number),
      colour("function", c.fn),
      colour("type", c.type),
      colour("type.identifier", c.type),
      colour("variable", c.plain),
      colour("variable.self", c.self),
      colour("attribute.name", c.fn),
      colour("tag", c.fn),
      colour("identifier", c.plain),
      colour("delimiter", c.plain),
    ],
    colors: {
      "editor.background": c.bg,
      "editor.foreground": c.plain,
      "editorGutter.background": c.bg,
      "editorLineNumber.foreground": c.comment,
      "editorLineNumber.activeForeground": c.plain,
      "editorCursor.foreground": c.plain,
      "editor.selectionBackground": c.selection,
      "editor.inactiveSelectionBackground": c.selection,
      "editor.lineHighlightBackground": c.active,
      "editor.lineHighlightBorder": "#00000000",
      "editorIndentGuide.background1": c.line,
      "editorIndentGuide.activeBackground1": c.dim,
      "editorBracketMatch.background": c.selection,
      "editorBracketMatch.border": "#00000000",
      "editorWidget.background": c.side,
      "editorWidget.border": c.line,
      "editorSuggestWidget.background": c.side,
      "editorSuggestWidget.border": c.line,
      "editorSuggestWidget.selectedBackground": c.line,
      "editorHoverWidget.background": c.side,
      "editorHoverWidget.border": c.line,
      "scrollbarSlider.background": `${c.dim}33`,
      "scrollbarSlider.hoverBackground": `${c.dim}4D`,
      "scrollbarSlider.activeBackground": `${c.dim}66`,
      "diffEditor.insertedTextBackground": `${c.ok}33`,
      "diffEditor.removedTextBackground": `${c.bad}33`,
      "diffEditor.insertedLineBackground": `${c.ok}1F`,
      "diffEditor.removedLineBackground": `${c.bad}1F`,
      focusBorder: "#00000000",
    },
  });
}

/** TypeScript as the rounds run it: Node strips types and imports name their `.ts` files. Node's own modules have
 * no types here, so "cannot find module" for them would be noise. */
function configureTypeScript(monaco: MonacoApi) {
  const ts = monaco.typescript;
  ts.typescriptDefaults.setCompilerOptions({
    target: ts.ScriptTarget.ESNext,
    module: ts.ModuleKind.ESNext,
    moduleResolution: ts.ModuleResolutionKind.NodeJs,
    allowImportingTsExtensions: true,
    allowNonTsExtensions: true,
    noEmit: true,
    strict: true,
    esModuleInterop: true,
    lib: ["esnext", "dom"],
  });
  ts.typescriptDefaults.setDiagnosticsOptions({
    noSemanticValidation: false,
    noSyntaxValidation: false,
    // cannot find module "node:test", or Node globals such as process and Buffer
    diagnosticCodesToIgnore: [2307, 2580, 2591, 2584, 2868, 2867],
  });
  ts.typescriptDefaults.setEagerModelSync(true);
}
