import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";
import {
  ApiError,
  type Billing,
  type Mode,
  type Options,
  recommendSkills,
  type Skill,
  type SuggestedSkill,
  signIn,
} from "../api";
import { type Draft, forgetReturn, keepDraft, returnedDraft, type Where } from "../draft";
import { LOCAL_CLI } from "../local";
import { ChatGPTConnect } from "./ChatGPTConnect";
import { LocalSetup, useBridge } from "./LocalSetup";
import { PillPicker } from "./PillPicker";
import { starsLabel } from "./SkillLibrary";
import { SourceLink } from "./SourceLink";
import { PrismLoop } from "./Typed";

export type ChatRequest = {
  skillId: string;
  harness: string;
  model: string;
  task: string;
  mode: Mode;
  billing?: Billing;
};

type Props = {
  options: Options;
  onSubmit: (v: ChatRequest) => void;
  busy: boolean;
  chatgptConnected?: boolean;
  /** A skill picked in the Library, ready to try: the composer opens on its prompt. */
  initialSkill?: Skill;
  /** A task typed into the bar at the bottom of a finished chat, to find skills for. */
  initialTask?: string;
  /** Asks the skill finder for the skills that fit a task; defaults to the API. */
  findSkills?: (task: string) => Promise<SuggestedSkill[]>;
  /**
   * No one is signed in. They can still type and choose; pressing Find skills or Start keeps all of it and sends
   * them to sign in, and it is all back, exactly as it was, when they return.
   */
  signedOut?: boolean;
  /** Someone is signed in (known once the sign-in check has answered): a find pressed before sign-in carries on. */
  signedIn?: boolean;
};

type Finding =
  | { state: "idle" }
  | { state: "finding" }
  | { state: "done"; task: string; skills: SuggestedSkill[] }
  | { state: "failed"; message: string };

// Picked from a pill like the harness and model; each one's explanation shows only in its menu.
const MODES: { value: Mode; label: string; hint: string }[] = [
  { value: "test", label: "Blind test", hint: "Two agents, you vote" },
  { value: "use", label: "Just use", hint: "One agent, no vote" },
];

const WHERE: { value: Where; label: string; hint: string }[] = [
  { value: "server", label: "Cloud", hint: "Runs on GG Skills' servers" },
  { value: "local", label: "Local", hint: "Runs on your computer, with your own Claude Code or Codex" },
];
const WHERE_KEY = "ggskills.where";

function savedWhere(): Where {
  try {
    return localStorage.getItem(WHERE_KEY) === "local" ? "local" : "server";
  } catch {
    return "server";
  }
}

function findError(e: unknown): string {
  if (e instanceof ApiError && e.code === "finder_limit")
    return "You've used today's skill finds. Try again tomorrow.";
  if (e instanceof ApiError && e.code === "finder_unavailable")
    return "The skill finder isn't available right now. Pick a skill from the Library instead.";
  return "Couldn't find skills. Try again.";
}

/** Cmd/Ctrl+Enter sends the form the box is in. */
function submitOnModEnter(e: KeyboardEvent<HTMLTextAreaElement>) {
  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) e.currentTarget.form?.requestSubmit();
}

function SkillRow({
  skill,
  num,
  reason,
  score,
  onPick,
}: {
  skill: Skill;
  num: number;
  reason: string;
  score?: number;
  onPick: () => void;
}) {
  return (
    <li className="skill-row">
      <button type="button" className="skill-pick" aria-label={`Use ${skill.name}`} onClick={onPick}>
        <span className="skill-num" aria-hidden="true">
          {num}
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

/**
 * The start of a chat, in two steps. First the visitor describes what they need a skill for and picks one of the
 * skills found for it; then they write the prompt to run with that skill and choose a blind test or just using it.
 * Nothing is sent until they press Start.
 */
export function Composer({
  options,
  onSubmit,
  busy,
  chatgptConnected,
  initialSkill,
  initialTask = "",
  findSkills = recommendSkills,
  signedOut = false,
  signedIn = false,
}: Props) {
  // Back from sign-in, the composer is as the visitor left it; a skill or task brought here just now wins.
  const [back] = useState(() => (initialSkill || initialTask ? null : returnedDraft()));
  const [task, setTask] = useState(back?.task ?? initialTask);
  const [skill, setSkill] = useState<Skill | undefined>(back ? back.skill : initialSkill);
  const [prompt, setPrompt] = useState(back?.prompt ?? "");
  const [mode, setMode] = useState<Mode>(back?.mode ?? "test");
  const [harnessId, setHarnessId] = useState<string | undefined>(back?.harness);
  const [model, setModel] = useState<string | undefined>(back?.model);
  const localHarnesses = options.local_harnesses ?? [];
  const [whereChoice, setWhere] = useState<Where>(() => back?.where ?? savedWhere());
  const where: Where = localHarnesses.length ? whereChoice : "server";
  const local = where === "local";
  const bridge = useBridge(local);
  const [preferChatGPT, setPreferChatGPT] = useState(true);
  const [finding, setFinding] = useState<Finding>({ state: "idle" });
  // a find pressed before sign-in, still to run; a ref, so it runs once even when effects run twice
  const findOnceSignedIn = useRef(back?.resume === "find");

  const trimmed = task.trim();
  const harnesses = local ? localHarnesses : options.harnesses;
  const harness = harnesses.find((h) => h.id === harnessId) ?? harnesses[0];
  const chosenModel = harness ? (harness.models.find((m) => m === model) ?? harness.models[0]) : undefined;
  const cli = harness ? LOCAL_CLI[harness.id] : undefined;
  // a chat on your computer can start once gg-login answers and has the chosen harness's CLI
  const localReady = !local || (!!bridge?.allowed && !!cli && !!bridge.clis?.[cli]?.found);
  const showChatGPT =
    !local && options.siwc_enabled && harness?.id === "codex" && chatgptConnected !== undefined;
  const usingPlan = !!chatgptConnected && preferChatGPT;
  const suggested = finding.state === "done" ? finding.skills : [];
  // Suggestions are for the task they were found for: once it changes, the button finds again.
  const stale = finding.state === "done" && finding.task !== trimmed;
  const choosing = finding.state === "done" && !stale && suggested.length > 0;

  const draft: Draft = { task, skill, prompt, mode, harness: harnessId, model, where: whereChoice };
  // Kept as it changes, so any trip to sign-in (a button here, an expired session) brings it all back.
  // biome-ignore lint/correctness/useExhaustiveDependencies: `draft` is rebuilt from exactly these on every render
  useEffect(() => keepDraft(draft), [task, skill, prompt, mode, harnessId, model, whereChoice]);
  // The return from sign-in is handled once; a later visit to the start page begins empty.
  useEffect(() => forgetReturn(), []);

  const signInKeeping = (resume?: Draft["resume"]) => {
    keepDraft({ ...draft, ...(resume && { resume }) });
    signIn();
  };

  const runFind = async () => {
    if (!trimmed || finding.state === "finding") return;
    if (signedOut) {
      signInKeeping("find");
      return;
    }
    setFinding({ state: "finding" });
    try {
      const found = await findSkills(trimmed);
      setFinding({ state: "done", task: trimmed, skills: found });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        signInKeeping("find");
        return;
      }
      setFinding({ state: "failed", message: findError(err) });
    }
  };

  // They pressed Find skills before signing in; now that they are, carry on with it.
  // biome-ignore lint/correctness/useExhaustiveDependencies: runs once, when sign-in is confirmed
  useEffect(() => {
    if (!findOnceSignedIn.current || !signedIn) return;
    findOnceSignedIn.current = false;
    void runFind();
  }, [signedIn]);

  const find = (e: FormEvent) => {
    e.preventDefault();
    void runFind();
  };

  const start = (e: FormEvent) => {
    e.preventDefault();
    const text = prompt.trim();
    if (!skill || busy || !harness || !chosenModel || !text || !localReady) return;
    if (signedOut) {
      signInKeeping();
      return;
    }
    onSubmit({
      skillId: skill.id,
      harness: harness.id,
      model: chosenModel,
      task: text,
      mode,
      ...(local ? { billing: "local" } : showChatGPT && { billing: usingPlan ? "chatgpt" : "corridor" }),
    });
  };

  // The bottom row's pills: the same in both steps, so the box keeps its look.
  const pickers = (
    <>
      {localHarnesses.length > 0 && (
        <PillPicker
          title="Runs on"
          label={WHERE.find((w) => w.value === where)?.label ?? "Cloud"}
          selected={where}
          items={WHERE}
          onPick={(value) => {
            const next = value as Where;
            setWhere(next);
            setHarnessId(undefined);
            setModel(undefined);
            try {
              localStorage.setItem(WHERE_KEY, next);
            } catch {}
          }}
        />
      )}
      <PillPicker
        title="Harness"
        label={harness ? harness.label : "No harness"}
        selected={harness?.id}
        items={harnesses.map((h) => ({ value: h.id, label: h.label }))}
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
    </>
  );

  const findLabel =
    finding.state === "finding" ? "Finding skills…" : choosing ? "Pick a skill" : "Find skills";
  const showRows = finding.state === "done" && suggested.length > 0;

  // Keyed forms: each step's box mounts fresh (so the prompt box takes focus), while the ChatGPT pill after them
  // stays put across steps.
  const form = skill ? (
    <form key="prompt" className="composer" onSubmit={start}>
      {/* biome-ignore lint/a11y/useSemanticElements: a fieldset would bring a legend and browser chrome */}
      <div className="chosen-skill" role="group" aria-label="Chosen skill">
        <span className="chosen-skill-name">{skill.name}</span>
        <SourceLink href={skill.source_url} name={skill.name} />
        <button
          type="button"
          className="chosen-skill-change"
          aria-label="Change skill"
          title="Change skill"
          onClick={() => setSkill(undefined)}
        >
          <svg
            width="12"
            height="12"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.4"
            strokeLinecap="round"
            aria-hidden="true"
          >
            <path d="M6 6l12 12M18 6 6 18" />
          </svg>
        </button>
      </div>
      <label htmlFor="prompt" className="sr-only">
        Prompt
      </label>
      <textarea
        id="prompt"
        rows={2}
        placeholder={`What do you want to do with ${skill.name}?`}
        // biome-ignore lint/a11y/noAutofocus: the box appears because a skill was just picked for it
        autoFocus
        value={prompt}
        onChange={(e) => setPrompt(e.target.value)}
        onKeyDown={submitOnModEnter}
      />
      <div className="composer-row">
        <PillPicker
          title="Mode"
          label={MODES.find((m) => m.value === mode)?.label ?? "Blind test"}
          selected={mode}
          items={MODES}
          onPick={(value) => setMode(value as Mode)}
        />
        {pickers}
        <button
          type="submit"
          className="go"
          disabled={busy || !prompt.trim() || !harness || !chosenModel || !localReady}
        >
          Start →
        </button>
      </div>
    </form>
  ) : (
    <form key="find" className="composer" onSubmit={find}>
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
        value={task}
        onChange={(e) => setTask(e.target.value)}
        onKeyDown={submitOnModEnter}
      />
      {finding.state === "finding" && (
        <div className="skills-section" role="status">
          <p className="skills-finding">
            <PrismLoop text="Finding relevant skills…" />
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
      {finding.state === "done" && suggested.length === 0 && (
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
                onPick={() => setSkill(s)}
              />
            ))}
          </ol>
        </div>
      )}
      <div className="composer-row">
        {pickers}
        <button type="submit" className="go" disabled={!trimmed || choosing || finding.state === "finding"}>
          {findLabel}
        </button>
      </div>
    </form>
  );

  return (
    <>
      {form}
      {local && <LocalSetup health={bridge} cli={cli} cliLabel={harness?.label} />}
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
