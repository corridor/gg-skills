import { battleFileUrl, type Side } from "../api";

type Props = { battleId: string; side: Side; path: string };

/** A sandboxed preview of an html file. Never grant allow-same-origin: the files are untrusted. */
export function FilePreview({ battleId, side, path }: Props) {
  const url = battleFileUrl(battleId, side, path);
  return (
    <div className="file-card">
      <iframe className="file-frame" sandbox="allow-scripts" title={`Preview of ${path}`} src={url} />
      <FileRow url={url} path={path} />
    </div>
  );
}

export function FileRow({ url, path }: { url: string; path: string }) {
  return (
    <div className="file-row">
      <span>{path}</span>
      <a href={url} target="_blank" rel="noopener noreferrer">
        Open
      </a>
    </div>
  );
}
