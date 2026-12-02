import { type ReactNode, useEffect, useId, useRef, useState } from "react";

export type PillItem = { value: string; label: string; hint?: string };

type Props = {
  label: string;
  /** Names what the pill chooses, for screen readers: "Skill", "Harness", "Model". */
  title: string;
  items: PillItem[];
  onPick: (value: string) => void;
  selected?: string;
  icon?: ReactNode;
  accent?: boolean;
  searchable?: boolean;
  /** When set, the owner searches (e.g. on the server) and `items` is shown as given, not filtered here. */
  onQueryChange?: (query: string) => void;
  disabled?: boolean;
};

const chevron = (
  <svg
    width="12"
    height="12"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="m6 9 6 6 6-6" />
  </svg>
);

export function PillPicker({
  label,
  title,
  items,
  onPick,
  selected,
  icon,
  accent,
  searchable,
  onQueryChange,
  disabled,
}: Props) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const root = useRef<HTMLDivElement>(null);
  const menuId = useId();
  const searchId = useId();

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (root.current && !root.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const q = query.trim().toLowerCase();
  const shown =
    q && !onQueryChange ? items.filter((i) => `${i.label} ${i.hint ?? ""}`.toLowerCase().includes(q)) : items;

  return (
    <div className="pill-root" ref={root}>
      <button
        type="button"
        className={accent ? "pill pill-accent" : "pill"}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        title={title}
        disabled={disabled}
        onClick={() => {
          setOpen((o) => !o);
          setQuery("");
          onQueryChange?.("");
        }}
      >
        {icon}
        {label}
        {chevron}
      </button>
      {open && (
        <div className="menu">
          {searchable && (
            <>
              <label htmlFor={searchId} className="sr-only">
                Search {title.toLowerCase()}s
              </label>
              <input
                id={searchId}
                type="search"
                className="menu-search"
                placeholder={`Search ${title.toLowerCase()}s`}
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  onQueryChange?.(e.target.value);
                }}
                // biome-ignore lint/a11y/noAutofocus: the menu was just opened by the user to search it
                autoFocus
              />
            </>
          )}
          <div id={menuId} role="listbox" aria-label={title} className="menu-list">
            {shown.map((item) => (
              <button
                key={item.value}
                type="button"
                role="option"
                aria-selected={item.value === selected}
                className="menu-item"
                onClick={() => {
                  onPick(item.value);
                  setOpen(false);
                }}
              >
                <span className="menu-item-label">{item.label}</span>
                {item.hint && <span className="menu-item-hint">{item.hint}</span>}
              </button>
            ))}
            {shown.length === 0 && <p className="menu-empty">Nothing matches.</p>}
          </div>
        </div>
      )}
    </div>
  );
}
