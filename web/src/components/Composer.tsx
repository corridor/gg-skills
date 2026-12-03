import { type FormEvent, useCallback, useState } from "react";
import { type Billing, getSkillCategories, getSkills, type Options, type Skill } from "../api";
import { ChatGPTConnect } from "./ChatGPTConnect";
import { PillPicker } from "./PillPicker";
import { type LoadCategories, PAGE_SIZE, type SearchSkills, SkillPicker } from "./SkillPicker";
import { SourceLink } from "./SourceLink";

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
  /** Looks skills up for the skill picker; defaults to the API. */
  searchSkills?: SearchSkills;
  loadCategories?: LoadCategories;
};

const apiSearch: SearchSkills = (q, category, offset, signal) =>
  getSkills(q, PAGE_SIZE, signal, category, offset);
const apiCategories: LoadCategories = (signal) => getSkillCategories(signal);

const chevron = (
  <svg
    width="12"
    height="12"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    aria-hidden="true"
  >
    <path d="m6 9 6 6 6-6" />
  </svg>
);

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

export function Composer({
  skills,
  options,
  onSubmit,
  busy,
  chatgptConnected,
  searchSkills = apiSearch,
  loadCategories = apiCategories,
}: Props) {
  const [task, setTask] = useState("");
  const [picked, setPicked] = useState<Skill>();
  const [picking, setPicking] = useState(false);
  const closePicker = useCallback(() => setPicking(false), []);
  const [harnessId, setHarnessId] = useState<string>();
  const [model, setModel] = useState<string>();
  const [preferChatGPT, setPreferChatGPT] = useState(true);

  // Choices fall back to the first entry, so the lists may arrive after the first render.
  const skill = picked ?? skills[0];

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
          <button
            type="button"
            className="pill pill-accent"
            title="Skill"
            aria-haspopup="dialog"
            onClick={() => setPicking(true)}
          >
            {layers}
            {skill ? skill.name : "Choose a skill"}
            {chevron}
          </button>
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
      {picking && (
        <SkillPicker
          selectedId={skill?.id}
          search={searchSkills}
          loadCategories={loadCategories}
          onClose={closePicker}
          onPick={(s) => {
            setPicked(s);
            setPicking(false);
          }}
        />
      )}
      {showChatGPT && (
        <ChatGPTConnect
          connected={!!chatgptConnected}
          usingPlan={usingPlan}
          onToggle={() => setPreferChatGPT((before) => !before)}
          disabled={busy}
        />
      )}
      {skill && (
        <div className="examples">
          {skill.example_tasks.slice(0, 3).map((ex) => (
            <button key={ex} type="button" className="chip" title={ex} onClick={() => setTask(ex)}>
              {ex}
            </button>
          ))}
          <SourceLink href={skill.source_url} name={skill.name} />
        </div>
      )}
    </>
  );
}
