import { type FormEvent, useState } from "react";
import type { Options, Skill } from "../api";
import { PillPicker } from "./PillPicker";

export type BattleRequest = { skillId: string; harness: string; model: string; task: string };

type Props = {
  skills: Skill[];
  options: Options;
  onSubmit: (v: BattleRequest) => void;
  busy: boolean;
};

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

export function Composer({ skills, options, onSubmit, busy }: Props) {
  const [task, setTask] = useState("");
  const [skillId, setSkillId] = useState<string>();
  const [harnessId, setHarnessId] = useState<string>();
  const [model, setModel] = useState<string>();

  // Choices fall back to the first entry, so the lists may arrive after the first render.
  const skill = skills.find((s) => s.id === skillId) ?? skills[0];
  const harness = options.harnesses.find((h) => h.id === harnessId) ?? options.harnesses[0];
  const chosenModel = harness ? (harness.models.find((m) => m === model) ?? harness.models[0]) : undefined;
  const ready = Boolean(skill && harness && chosenModel && task.trim());

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!ready || busy || !skill || !harness || !chosenModel) return;
    onSubmit({ skillId: skill.id, harness: harness.id, model: chosenModel, task: task.trim() });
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
            items={skills.map((s) => ({ value: s.id, label: s.name, hint: s.repo }))}
            onPick={setSkillId}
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
