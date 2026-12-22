/**
 * The repo round's editor: Monaco with one model per file, so each file keeps its own undo history and cursor.
 *
 * Typing flows out through `onChange`. Files that change from outside (the agent's turn, starting over) come in by
 * bumping `revision`: the editor then brings its models in line with `files` as an edit that Undo can take back.
 */

import type * as Monaco from "monaco-editor";
import { useEffect, useRef, useState } from "react";
import type { Files } from "../rounds";
import { languageOf } from "../rounds";
import type { Theme } from "../theme";
import { FONT, FONT_SIZE, loadMonaco, type MonacoApi, themeName } from "./monaco";

export type EditorCommand = "save" | "run" | "submit";
export type DiffView = { path: string; before: string; after: string };

type Props = {
  /** Distinguishes one round's models from another's. */
  scope: string;
  files: Files;
  /** Bumped when `files` changed from outside the editor. */
  revision: number;
  active: string | null;
  readOnly: boolean;
  theme: Theme;
  diff: DiffView | null;
  onChange: (path: string, text: string) => void;
  onCommand: (command: EditorCommand) => void;
  /** Where the cursor is, counted from 1. */
  onCursor: (line: number, column: number) => void;
};

const OPTIONS: Monaco.editor.IStandaloneEditorConstructionOptions = {
  fontFamily: FONT,
  fontSize: FONT_SIZE,
  lineHeight: 22,
  fontLigatures: false,
  minimap: { enabled: false },
  scrollBeyondLastLine: false,
  renderLineHighlight: "all",
  renderLineHighlightOnlyWhenFocus: false,
  padding: { top: 6, bottom: 24 },
  guides: { indentation: false },
  stickyScroll: { enabled: false },
  occurrencesHighlight: "off",
  glyphMargin: false,
  lineNumbersMinChars: 4,
  lineDecorationsWidth: 20,
  overviewRulerLanes: 0,
  overviewRulerBorder: false,
  hideCursorInOverviewRuler: true,
  scrollbar: { verticalScrollbarSize: 10, horizontalScrollbarSize: 10, useShadows: false },
  // words from the file as suggestions get in the way of plain typing
  wordBasedSuggestions: "off",
  automaticLayout: true,
  fixedOverflowWidgets: true,
};

export function CodeEditor({
  scope,
  files,
  revision,
  active,
  readOnly,
  theme,
  diff,
  onChange,
  onCommand,
  onCursor,
}: Props) {
  const host = useRef<HTMLDivElement>(null);
  const diffHost = useRef<HTMLDivElement>(null);
  const [monaco, setMonaco] = useState<MonacoApi | null>(null);
  const [failed, setFailed] = useState(false);
  const editor = useRef<Monaco.editor.IStandaloneCodeEditor | null>(null);
  const models = useRef(new Map<string, Monaco.editor.ITextModel>());
  const views = useRef(new Map<string, Monaco.editor.ICodeEditorViewState | null>());
  const shown = useRef<string | null>(null);
  // the latest callbacks, for listeners made once
  const change = useRef(onChange);
  const command = useRef(onCommand);
  change.current = onChange;
  command.current = onCommand;
  const cursor = useRef(onCursor);
  cursor.current = onCursor;
  // changes the editor makes to itself, from `files`, aren't the visitor's typing
  const syncing = useRef(false);

  useEffect(() => {
    let live = true;
    loadMonaco()
      .then((m) => live && setMonaco(m))
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, []);

  const uriFor = (m: MonacoApi, path: string) => m.Uri.from({ scheme: "file", path: `/${scope}/${path}` });

  // the editor itself, once
  useEffect(() => {
    if (!monaco || !host.current) return;
    const ed = monaco.editor.create(host.current, { ...OPTIONS, model: null });
    editor.current = ed;
    const { KeyMod, KeyCode } = monaco;
    ed.addCommand(KeyMod.CtrlCmd | KeyCode.KeyS, () => command.current("save"));
    ed.addCommand(KeyMod.CtrlCmd | KeyCode.Quote, () => command.current("run"));
    ed.addCommand(KeyMod.CtrlCmd | KeyCode.Enter, () => command.current("submit"));
    ed.onDidChangeCursorPosition(({ position }) => cursor.current(position.lineNumber, position.column));
    const owned = models.current;
    return () => {
      ed.dispose();
      editor.current = null;
      for (const model of owned.values()) model.dispose();
      owned.clear();
      shown.current = null;
    };
  }, [monaco]);

  useEffect(() => monaco?.editor.setTheme(themeName(theme)), [monaco, theme]);

  // models in line with `files` whenever they changed from outside
  // biome-ignore lint/correctness/useExhaustiveDependencies: only a new revision (or Monaco arriving) re-syncs
  useEffect(() => {
    if (!monaco) return;
    const map = models.current;
    syncing.current = true;
    try {
      for (const [path, text] of Object.entries(files)) {
        const model = map.get(path);
        if (!model) {
          const made = monaco.editor.createModel(text, languageOf(path), uriFor(monaco, path));
          made.updateOptions({
            bracketColorizationOptions: { enabled: false, independentColorPoolPerBracketType: false },
          });
          made.onDidChangeContent(() => {
            if (!syncing.current) change.current(path, made.getValue());
          });
          map.set(path, made);
        } else if (model.getValue() !== text) {
          // an edit, not setValue, so Undo can take the change back
          model.pushStackElement();
          model.pushEditOperations([], [{ range: model.getFullModelRange(), text }], () => null);
          model.pushStackElement();
        }
      }
      for (const [path, model] of map) {
        if (!(path in files)) {
          if (editor.current?.getModel() === model) editor.current.setModel(null);
          model.dispose();
          map.delete(path);
          views.current.delete(path);
          if (shown.current === path) shown.current = null;
        }
      }
    } finally {
      syncing.current = false;
    }
  }, [monaco, revision]);

  // the open file
  // biome-ignore lint/correctness/useExhaustiveDependencies: revision can bring the open file's model into being
  useEffect(() => {
    const ed = editor.current;
    if (!monaco || !ed) return;
    if (shown.current === active && ed.getModel() !== null) return;
    if (shown.current) views.current.set(shown.current, ed.saveViewState());
    const model = active ? models.current.get(active) : undefined;
    ed.setModel(model ?? null);
    shown.current = model && active ? active : null;
    if (model && active) {
      const view = views.current.get(active);
      if (view) ed.restoreViewState(view);
      const at = ed.getPosition();
      cursor.current(at?.lineNumber ?? 1, at?.column ?? 1);
      const lang = languageOf(active);
      // prose wraps; code keeps its lines
      ed.updateOptions({ tabSize: lang === "python" ? 4 : 2, wordWrap: lang === "markdown" ? "on" : "off" });
      ed.focus();
    }
  }, [monaco, active, revision]);

  // biome-ignore lint/correctness/useExhaustiveDependencies: Monaco arriving makes the editor this applies to
  useEffect(() => {
    editor.current?.updateOptions({ readOnly, domReadOnly: readOnly });
  }, [readOnly, monaco]);

  // the before-and-after of one file
  useEffect(() => {
    if (!monaco || !diff || !diffHost.current) return;
    const lang = languageOf(diff.path);
    const original = monaco.editor.createModel(diff.before, lang);
    const modified = monaco.editor.createModel(diff.after, lang);
    const view = monaco.editor.createDiffEditor(diffHost.current, {
      ...OPTIONS,
      readOnly: true,
      originalEditable: false,
      renderSideBySide: diffHost.current.clientWidth > 720,
      renderOverviewRuler: false,
    });
    view.setModel({ original, modified });
    return () => {
      view.dispose();
      original.dispose();
      modified.dispose();
    };
  }, [monaco, diff]);

  return (
    <div className="code-editor">
      <div ref={host} className="code-editor-host" hidden={diff !== null} data-testid="monaco-host" />
      {diff && <div ref={diffHost} className="code-editor-host" />}
      {!monaco && !failed && <div className="code-editor-loading" aria-hidden="true" />}
      {failed && (
        <p className="code-editor-failed" role="alert">
          The editor didn't load. Reload the page to try again.
        </p>
      )}
      {monaco && !active && !diff && <p className="code-editor-empty">Open a file from the list.</p>}
    </div>
  );
}

export default CodeEditor;
