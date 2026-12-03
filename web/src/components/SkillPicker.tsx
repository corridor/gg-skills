import { useEffect, useId, useRef, useState } from "react";
import type { Skill, SkillCategories } from "../api";
import { SourceLink } from "./SourceLink";

export const PAGE_SIZE = 40;
const SEARCH_DELAY_MS = 250;

export type SearchSkills = (
  q: string,
  category: string,
  offset: number,
  signal: AbortSignal,
) => Promise<Skill[]>;
export type LoadCategories = (signal: AbortSignal) => Promise<SkillCategories>;

type Props = {
  selectedId?: string;
  onPick: (skill: Skill) => void;
  onClose: () => void;
  search: SearchSkills;
  loadCategories: LoadCategories;
};

const nf = new Intl.NumberFormat();

export function SkillPicker({ selectedId, onPick, onClose, search, loadCategories }: Props) {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [cats, setCats] = useState<SkillCategories>();
  const [skills, setSkills] = useState<Skill[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "failed">("loading");
  const [more, setMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const scrim = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const searchId = useId();

  useEffect(() => {
    input.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    // A press on the dimmed area around the panel closes it.
    const onDown = (e: MouseEvent) => {
      if (e.target === scrim.current) onClose();
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDown);
      document.body.style.overflow = overflow;
    };
  }, [onClose]);

  useEffect(() => {
    const ctrl = new AbortController();
    loadCategories(ctrl.signal)
      .then(setCats)
      .catch(() => {});
    return () => ctrl.abort();
  }, [loadCategories]);

  // A new query or category starts the list over; typing waits for a pause, a category click doesn't.
  // biome-ignore lint/correctness/useExhaustiveDependencies: `query` only matters through the delay below
  useEffect(() => {
    const ctrl = new AbortController();
    setState("loading");
    const timer = setTimeout(
      () => {
        search(query.trim(), category, 0, ctrl.signal)
          .then((found) => {
            if (ctrl.signal.aborted) return;
            setSkills(found);
            setMore(found.length === PAGE_SIZE);
            setState("ready");
          })
          .catch(() => {
            if (!ctrl.signal.aborted) setState("failed");
          });
      },
      query ? SEARCH_DELAY_MS : 0,
    );
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [query, category, search]);

  const loadMore = () => {
    setLoadingMore(true);
    search(query.trim(), category, skills.length, new AbortController().signal)
      .then((found) => {
        setSkills((before) => [...before, ...found]);
        setMore(found.length === PAGE_SIZE);
      })
      .catch(() => {})
      .finally(() => setLoadingMore(false));
  };

  const chips = [{ name: "", label: "All", count: cats?.total }].concat(
    (cats?.categories ?? []).map((c) => ({ name: c.name, label: c.name, count: c.count })),
  );

  return (
    <div className="scrim" ref={scrim}>
      <div className="skill-picker" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <div className="skill-picker-head">
          <h2 id={titleId}>Choose a skill</h2>
          <button type="button" className="icon-btn" aria-label="Close" onClick={onClose}>
            <svg
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              aria-hidden="true"
            >
              <path d="M18 6 6 18" />
              <path d="m6 6 12 12" />
            </svg>
          </button>
        </div>
        <label htmlFor={searchId} className="sr-only">
          Search skills
        </label>
        <div className="skill-search">
          <svg
            width="16"
            height="16"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            aria-hidden="true"
          >
            <circle cx="11" cy="11" r="7" />
            <path d="m20 20-3.5-3.5" />
          </svg>
          <input
            id={searchId}
            ref={input}
            type="search"
            placeholder="Search skills"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        <div className="skill-body">
          <fieldset className="skill-cats">
            <legend className="sr-only">Categories</legend>
            {chips.map((c) => (
              <button
                key={c.name || "all"}
                type="button"
                className="skill-cat"
                aria-pressed={category === c.name}
                onClick={() => setCategory(c.name)}
              >
                {c.label}
                {c.count !== undefined && <span className="skill-cat-count">{nf.format(c.count)}</span>}
              </button>
            ))}
          </fieldset>
          <div className="skill-list" aria-busy={state === "loading"}>
            {state === "failed" && (
              <p className="skill-list-note" role="alert">
                Couldn't load skills. Try again.
              </p>
            )}
            {state === "ready" && skills.length === 0 && <p className="skill-list-note">No skills match.</p>}
            {state === "loading" && skills.length === 0 && <p className="skill-list-note">Loading…</p>}
            <ul className={state === "loading" ? "skill-cards stale" : "skill-cards"}>
              {skills.map((s) => (
                <li key={s.id} className="skill-card" aria-current={s.id === selectedId ? "true" : undefined}>
                  <button type="button" className="skill-card-main" onClick={() => onPick(s)}>
                    <span className="skill-card-name">{s.name}</span>
                    <span className="skill-card-repo">{s.repo}</span>
                    {s.description && <span className="skill-card-desc">{s.description}</span>}
                  </button>
                  <SourceLink href={s.source_url} name={s.name} />
                </li>
              ))}
            </ul>
            {more && state === "ready" && (
              <button
                type="button"
                className="btn-outlined skill-more"
                onClick={loadMore}
                disabled={loadingMore}
              >
                {loadingMore ? "Loading…" : "Show more"}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
