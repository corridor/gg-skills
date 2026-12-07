import { useEffect, useId, useMemo, useState } from "react";
import type { Skill, SkillCategories } from "../api";
import { SourceLink } from "./SourceLink";

export const PAGE_SIZE = 40;
const SEARCH_DELAY_MS = 250;

export type SkillSort = "popular" | "stars" | "newest" | "name";
export type SkillFilters = { q: string; category: string; minStars: number; sort: SkillSort };
export type SearchSkills = (filters: SkillFilters, offset: number, signal: AbortSignal) => Promise<Skill[]>;

const STAR_FLOORS = [
  { value: 0, label: "Any stars" },
  { value: 100, label: "100+ stars" },
  { value: 1000, label: "1k+ stars" },
  { value: 10000, label: "10k+ stars" },
];
const SORTS: { value: SkillSort; label: string }[] = [
  { value: "popular", label: "Most used" },
  { value: "stars", label: "Most stars" },
  { value: "newest", label: "Newest" },
  { value: "name", label: "Name" },
];
export type LoadCategories = (signal: AbortSignal) => Promise<SkillCategories>;

type Props = {
  onPick: (skill: Skill) => void;
  search: SearchSkills;
  loadCategories: LoadCategories;
};

const nf = new Intl.NumberFormat("en-US");

export const starsLabel = (n: number) =>
  n >= 1000 ? `${Math.round(n / 1000)}k stars` : n === 1 ? "1 star" : `${n} stars`;

/** The whole catalog: search it, filter by category, and pick a skill to try. */
export function SkillLibrary({ onPick, search, loadCategories }: Props) {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [minStars, setMinStars] = useState(0);
  const [sort, setSort] = useState<SkillSort>("popular");
  const [cats, setCats] = useState<SkillCategories>();
  const [skills, setSkills] = useState<Skill[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "failed">("loading");
  const [more, setMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const searchId = useId();

  useEffect(() => {
    const ctrl = new AbortController();
    loadCategories(ctrl.signal)
      .then(setCats)
      .catch(() => {});
    return () => ctrl.abort();
  }, [loadCategories]);

  const filters = useMemo(
    () => ({ q: query.trim(), category, minStars, sort }),
    [query, category, minStars, sort],
  );

  // New filters start the list over; typing waits for a pause, a click doesn't.
  useEffect(() => {
    const ctrl = new AbortController();
    setState("loading");
    const timer = setTimeout(
      () => {
        search(filters, 0, ctrl.signal)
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
      filters.q ? SEARCH_DELAY_MS : 0,
    );
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [filters, search]);

  const loadMore = () => {
    setLoadingMore(true);
    search(filters, skills.length, new AbortController().signal)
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
    <div className="library-body">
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
          type="search"
          placeholder={cats ? `Search ${nf.format(cats.total)} skills` : "Search skills"}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <div className="skill-controls">
          <label>
            <span className="sr-only">Stars</span>
            <select value={minStars} onChange={(e) => setMinStars(Number(e.target.value))}>
              {STAR_FLOORS.map((f) => (
                <option key={f.value} value={f.value}>
                  {f.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="sr-only">Sort by</span>
            <select value={sort} onChange={(e) => setSort(e.target.value as SkillSort)}>
              {SORTS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          </label>
        </div>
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
              <li key={s.id} className="skill-card">
                <button
                  type="button"
                  className="skill-card-main"
                  aria-label={`Try ${s.name}`}
                  onClick={() => onPick(s)}
                >
                  <span className="skill-card-name">{s.name}</span>
                  <span className="skill-card-repo">
                    {s.repo}
                    {s.stars > 0 && ` · ${starsLabel(s.stars)}`}
                  </span>
                  {s.description && <span className="skill-card-desc">{s.description}</span>}
                  <span className="skill-card-try" aria-hidden="true">
                    Try it →
                  </span>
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
  );
}
