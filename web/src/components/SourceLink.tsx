/** Opens the skill's original folder on GitHub in a new tab. */
export function SourceLink({ href, name }: { href: string; name: string }) {
  return (
    <a
      className="source-link"
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={`Source of ${name} on GitHub`}
    >
      Source
      <svg
        width="12"
        height="12"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        aria-hidden="true"
      >
        <path d="M7 17 17 7" />
        <path d="M8 7h9v9" />
      </svg>
    </a>
  );
}
