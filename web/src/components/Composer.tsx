import { type FormEvent, useEffect, useState } from "react";
import type { Billing, Options, Skill } from "../api";
import { ChatGPTConnect } from "./ChatGPTConnect";
import { PillPicker } from "./PillPicker";

export type BattleRequest = {
  skillId: string;
  harness: string;
  model: string;
  task: string;
  billing?: Billing;
};

type Props = {
  skills: Skill[];
  options: Options;
  onSubmit: (v: BattleRequest) => void;
  busy: boolean;
  chatgptConnected?: boolean;
  /** Looks skills up by name or repo for the picker's search box. */
  onSearch?: (q: string, signal: AbortSignal) => Promise<Skill[]>;
};

const SEARCH_DELAY_MS = 250;

const layers = (
  <svg
    width="14"
    height="14"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M12 2 2 7l10 5 10-5z" />
    <path d="m2 17 10 5 10-5" />
    <path d="m2 12 10 5 10-5" />
  </svg>
);

export function Composer({ skills, options, onSubmit, busy, onSearch, chatgptConnected }: Props) {
  const [task, setTask] = useState("");
  const [picked, setPicked] = useState<Skill>();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Skill[] | null>(null);
  const [harnessId, setHarnessId] = useState<string>();
  const [model, setModel] = useState<string>();
  const [preferChatGPT, setPreferChatGPT] = useState(true);

  // Choices fall back to the first entry, so the lists may arrive after the first render.
  const skill = picked ?? skills[0];
  const menuSkills = results ?? skills;

  // Debounced server search; a newer query aborts the older request so a late response can't replace it.
  useEffect(() => {
    if (!onSearch) return;
    const q = query.trim();
    if (!q) {
      setResults(null);
      return;
    }
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      onSearch(q, ctrl.signal)
        .then((found) => {
          if (!ctrl.signal.aborted) setResults(found);
        })
        .catch(() => {});
    }, SEARCH_DELAY_MS);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [query, onSearch]);
  const harness = options.harnesses.find((h) => h.id === harnessId) ?? options.harnesses[0];
  const chosenModel = harness ? (harness.models.find((m) => m === model) ?? harness.models[0]) : undefined;
  const showChatGPT = options.siwc_enabled && harness?.id === "codex" && chatgptConnected !== undefined;
  const usingPlan = !!chatgptConnected && preferChatGPT;
  const ready = Boolean(skill && harness && chosenModel && task.trim());

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!ready || busy || !skill || !harness || !chosenModel) return;
    onSubmit({
      skillId: skill.id,
      harness: harness.id,
      model: chosenModel,
      task: task.trim(),
      ...(showChatGPT && { billing: usingPlan ? "chatgpt" : "corridor" }),
    });
  };

  return (
    <>
      <form className="composer" onSubmit={submit}>
        <label htmlFor="task" className="sr-only">
          Task
        </label>
        <textarea
          id="task"
          rows={2}
          placeholder="Give the agent a task…"
          value={task}
          onChange={(e) => setTask(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) e.currentTarget.form?.requestSubmit();
          }}
        />
        <div className="composer-row">
          <PillPicker
            title="Skill"
            accent
            searchable
            icon={layers}
            label={skill ? skill.name : "No skills yet"}
            selected={skill?.id}
            items={menuSkills.map((s) => ({ value: s.id, label: s.name, hint: s.repo }))}
            onQueryChange={onSearch ? setQuery : undefined}
            onPick={(id) => setPicked(menuSkills.find((s) => s.id === id))}
          />
          <PillPicker
            title="Harness"
            label={harness ? harness.label : "No harness"}
            selected={harness?.id}
            items={options.harnesses.map((h) => ({ value: h.id, label: h.label }))}
            onPick={(id) => {
              setHarnessId(id);
              setModel(undefined);
            }}
          />
          <PillPicker
            title="Model"
            label={chosenModel ?? "No model"}
            selected={chosenModel}
            items={(harness?.models ?? []).map((m) => ({ value: m, label: m }))}
            onPick={setModel}
          />
          <button type="submit" className="send" aria-label="Start battle" disabled={!ready || busy}>
            <svg
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M12 19V5" />
              <path d="m5 12 7-7 7 7" />
            </svg>
          </button>
        </div>
      </form>
      {showChatGPT && (
        <ChatGPTConnect
          connected={!!chatgptConnected}
          usingPlan={usingPlan}
          onToggle={() => setPreferChatGPT((before) => !before)}
          disabled={busy}
        />
      )}
      {skill && skill.example_tasks.length > 0 && (
        <div className="examples">
          {skill.example_tasks.slice(0, 3).map((ex) => (
            <button key={ex} type="button" className="chip" title={ex} onClick={() => setTask(ex)}>
              {ex}
            </button>
          ))}
        </div>
      )}
    </>
  );
}
