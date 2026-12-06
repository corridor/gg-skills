import { type FormEvent, useState } from "react";
import {
  ApiError,
  type Billing,
  type Options,
  recommendSkills,
  type Skill,
  type SuggestedSkill,
  signIn,
} from "../api";
import { ChatGPTConnect } from "./ChatGPTConnect";
import { PillPicker } from "./PillPicker";
import { starsLabel } from "./SkillLibrary";
import { SourceLink } from "./SourceLink";
import { Typed } from "./Typed";

export type ChatRequest = {
  skillId: string;
  harness: string;
  model: string;
  task: string;
  billing?: Billing;
};

type Props = {
  options: Options;
  onSubmit: (v: ChatRequest) => void;
  busy: boolean;
  chatgptConnected?: boolean;
  /** A skill picked in the Library, ready to try. */
  initialSkill?: Skill;
  /** Asks the skill finder for the skills that fit a task; defaults to the API. */
  findSkills?: (task: string) => Promise<SuggestedSkill[]>;
  /** No one is signed in: the box asks them to sign in with GitHub and nothing can be sent. */
  signedOut?: boolean;
};

type Finding =
  | { state: "idle" }
  | { state: "finding" }
  | { state: "done"; task: string; skills: SuggestedSkill[] }
  | { state: "failed"; message: string };

function findError(e: unknown): string {
  if (e instanceof ApiError && e.code === "finder_limit")
    return "You've used today's skill finds. Try again tomorrow.";
  if (e instanceof ApiError && e.code === "finder_unavailable")
    return "The skill finder isn't available right now. Pick a skill from the Library instead.";
  return "Couldn't find skills. Try again.";
}

/** What the visitor reads while the finder works, naming their task (cut short if it's long). */
export function findingLine(task: string): string {
  const oneLine = task.replace(/\s+/g, " ");
  const short = oneLine.length > 60 ? `${oneLine.slice(0, 57).trimEnd()}…` : oneLine;
  return `Finding the best skills for “${short}”`;
}

function SkillRow({
  skill,
  num,
  reason,
  score,
  chosen,
  onPick,
}: {
  skill: Skill;
  num?: number;
  reason: string;
  score?: number;
  chosen: boolean;
  onPick: () => void;
}) {
  return (
    <li className={chosen ? "skill-row chosen" : "skill-row"}>
      <button
        type="button"
        className="skill-pick"
        aria-label={`Use ${skill.name}`}
        aria-pressed={chosen}
        onClick={onPick}
      >
        <span className="skill-num" aria-hidden="true">
          {num ?? ""}
        </span>
        <span className="skill-main">
          <span className="skill-title">
            <span className="skill-name">{skill.name}</span>
            <span className="skill-meta">
              {skill.repo} · {starsLabel(skill.stars)} on GitHub
            </span>
          </span>
          {reason && <span className="skill-reason">{reason}</span>}
        </span>
      </button>
      <span className="skill-side">
        {chosen && <span className="skill-selected">Selected</span>}
        {score !== undefined && (
          <span className="skill-score" title="How well it fits this task, out of 10">
            {score.toFixed(1)}
            <span className="skill-score-of">/10</span>
          </span>
        )}
        <SourceLink href={skill.source_url} name={skill.name} />
      </span>
    </li>
  );
}

export function Composer({
  options,
  onSubmit,
  busy,
  chatgptConnected,
  initialSkill,
  findSkills = recommendSkills,
  signedOut = false,
}: Props) {
  const [task, setTask] = useState("");
  const [skill, setSkill] = useState<Skill | undefined>(initialSkill);
  const [harnessId, setHarnessId] = useState<string>();
  const [model, setModel] = useState<string>();
  const [preferChatGPT, setPreferChatGPT] = useState(true);
  const [finding, setFinding] = useState<Finding>({ state: "idle" });

  const trimmed = task.trim();
  const harness = options.harnesses.find((h) => h.id === harnessId) ?? options.harnesses[0];
  const chosenModel = harness ? (harness.models.find((m) => m === model) ?? harness.models[0]) : undefined;
  const showChatGPT = options.siwc_enabled && harness?.id === "codex" && chatgptConnected !== undefined;
  const usingPlan = !!chatgptConnected && preferChatGPT;
  const suggested = finding.state === "done" ? finding.skills : [];
  const fromLibrary = skill && !suggested.some((s) => s.id === skill.id) ? skill : undefined;
  // Suggestions are for the task they were found for: once it changes, the button finds again.
  const stale = finding.state === "done" && finding.task !== trimmed && !fromLibrary;
  const ready = Boolean(skill && !stale);

  const find = async () => {
    if (!trimmed || finding.state === "finding") return;
    setFinding({ state: "finding" });
    // The visitor picks from the new suggestions; only a skill brought from the Library stays chosen.
    setSkill((before) => (before && before.id === initialSkill?.id ? before : undefined));
    try {
      const found = await findSkills(trimmed);
      setFinding({ state: "done", task: trimmed, skills: found });
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        signIn();
        return;
      }
      setFinding({ state: "failed", message: findError(e) });
    }
  };

  // One button: it finds skills for the task, then starts the chat with the one selected.
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!ready || !skill) {
      void find();
      return;
    }
    if (busy || !harness || !chosenModel || !trimmed) return;
    onSubmit({
      skillId: skill.id,
      harness: harness.id,
      model: chosenModel,
      task: trimmed,
      ...(showChatGPT && { billing: usingPlan ? "chatgpt" : "corridor" }),
    });
  };

  // Suggestions are on screen for this task but none is chosen yet.
  const choosing = !skill && finding.state === "done" && finding.task === trimmed && suggested.length > 0;
  const goLabel = ready
    ? "Start chat →"
    : finding.state === "finding"
      ? "Finding skills…"
      : choosing
        ? "Pick a skill"
        : "Find skills";
  const goDisabled =
    signedOut ||
    !trimmed ||
    busy ||
    choosing ||
    finding.state === "finding" ||
    (ready && (!harness || !chosenModel));
  const showRows = finding.state !== "finding" && (suggested.length > 0 || fromLibrary);

  return (
    <>
      <form className={signedOut ? "composer signed-out" : "composer"} onSubmit={submit}>
        <label htmlFor="task" className="sr-only">
          Task
        </label>
        <textarea
          id="task"
          rows={2}
          placeholder={
            signedOut
              ? "Sign in with GitHub to start finding the best skills for your task"
              : "Describe the task you want an agent to do"
          }
          readOnly={signedOut}
          onClick={signedOut ? signIn : undefined}
          value={task}
          onChange={(e) => setTask(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) e.currentTarget.form?.requestSubmit();
          }}
        />
        {finding.state === "finding" && (
          <div className="skills-section" role="status">
            <p className="skills-finding">
              <span className="prism-orb" aria-hidden="true" />
              {/* One box for the text: its settling letters are separate spans, and must not become flex items. */}
              <span>
                <Typed text={findingLine(trimmed)} animate />
              </span>
            </p>
          </div>
        )}
        {finding.state === "failed" && (
          <div className="skills-section">
            <p className="error skills-note" role="alert">
              {finding.message}
            </p>
          </div>
        )}
        {finding.state === "done" && suggested.length === 0 && !fromLibrary && (
          <div className="skills-section">
            <p className="muted skills-note">No skill fits this task yet. Try describing it another way.</p>
          </div>
        )}
        {showRows && (
          <div className={stale ? "skills-section stale" : "skills-section"}>
            <ol className="skill-rows" aria-label="Suggested skills">
              {suggested.map((s, i) => (
                <SkillRow
                  key={s.id}
                  skill={s}
                  num={i + 1}
                  reason={s.reason || s.description || ""}
                  score={s.score}
                  chosen={skill?.id === s.id}
                  onPick={() => setSkill(s)}
                />
              ))}
              {fromLibrary && (
                <SkillRow
                  skill={fromLibrary}
                  reason={fromLibrary.description ?? ""}
                  chosen
                  onPick={() => {}}
                />
              )}
            </ol>
          </div>
        )}
        <div className="composer-row">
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
          <button type="submit" className="go" disabled={goDisabled}>
            {goLabel}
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
    </>
  );
}
