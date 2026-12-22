import { type FormEvent, useMemo, useState } from "react";
import { buildTree, type Files, newPathProblem, type TreeNode } from "../../rounds";
import { CaretIcon, FileIcon, PlusIcon, PythonIcon, TrashIcon } from "./icons";

/** From this many files on, the tests start folded so the code itself is in view. */
const FOLD_TESTS_FROM = 12;

type Props = {
  /** The repository's name. */
  name: string;
  files: Files;
  active: string | null;
  changed: Set<string>;
  readOnly: boolean;
  onOpen: (path: string) => void;
  onCreate: (path: string) => void;
  onDelete: (path: string) => void;
};

export function FileTree({
  name: repo,
  files,
  active,
  changed,
  readOnly,
  onOpen,
  onCreate,
  onDelete,
}: Props) {
  const tree = useMemo(() => buildTree(Object.keys(files)), [files]);
  // the folders the visitor flipped; the rest are open, but for the tests of a bigger repo
  const [flipped, setFlipped] = useState<Set<string>>(new Set());
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const folded = Object.keys(files).length >= FOLD_TESTS_FROM;
  const isOpen = (dir: string) => flipped.has(dir) !== !(folded && /^tests?$/.test(dir));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const p = newPathProblem(name, files);
    if (p) {
      setProblem(p);
      return;
    }
    onCreate(name.trim());
    setAdding(false);
    setName("");
    setProblem(null);
  };

  const render = (nodes: TreeNode[], depth: number) =>
    nodes.map((node) =>
      node.children ? (
        <li key={node.path}>
          <button
            type="button"
            className="ft-row ft-dir"
            aria-expanded={isOpen(node.path)}
            style={{ paddingLeft: 8 + depth * 22 }}
            onClick={() =>
              setFlipped((s) => {
                const next = new Set(s);
                if (!next.delete(node.path)) next.add(node.path);
                return next;
              })
            }
          >
            <CaretIcon />
            <span className="ft-name">{node.name}</span>
          </button>
          {isOpen(node.path) && <ul>{render(node.children, depth + 1)}</ul>}
        </li>
      ) : (
        <li key={node.path} className={active === node.path ? "ft-file active" : "ft-file"}>
          <button
            type="button"
            className="ft-row"
            aria-current={active === node.path ? "true" : undefined}
            style={{ paddingLeft: 8 + depth * 22 }}
            onClick={() => onOpen(node.path)}
            title={node.path}
          >
            {node.name.endsWith(".py") ? <PythonIcon /> : <FileIcon />}
            <span className="ft-name">{node.name}</span>
            {changed.has(node.path) && (
              <span className="ft-changed" title="Changed">
                <span className="sr-only">, changed</span>
              </span>
            )}
          </button>
          {!readOnly && (
            <button
              type="button"
              className="ft-delete"
              aria-label={`Delete ${node.path}`}
              onClick={() => {
                if (window.confirm(`Delete ${node.path}?`)) onDelete(node.path);
              }}
            >
              <TrashIcon />
            </button>
          )}
        </li>
      ),
    );

  return (
    <nav className="ft" aria-label="Files">
      <div className="ft-head">
        <span>{repo}</span>
        {!readOnly && (
          <button
            type="button"
            aria-label="New file"
            title="New file"
            onClick={() => {
              setAdding((a) => !a);
              setProblem(null);
            }}
          >
            <PlusIcon />
          </button>
        )}
      </div>
      {adding && (
        <form className="ft-new" onSubmit={submit}>
          <input
            // biome-ignore lint/a11y/noAutofocus: the field was just asked for
            autoFocus
            aria-label="New file path"
            placeholder="tests/test_new.py"
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setAdding(false);
            }}
          />
          {problem && <p>{problem}</p>}
        </form>
      )}
      <ul className="ft-tree">{render(tree, 0)}</ul>
    </nav>
  );
}
