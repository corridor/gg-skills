import { type FormEvent, type KeyboardEvent, useCallback, useEffect, useRef, useState } from "react";
import { ApiError, getOptions, getSkills, giveConsent, type Harness, type Me, type Skill } from "../../api";
import { LOCAL_CLI, startLocalTurn, stopLocalTurn } from "../../local";
import {
  type AgentChat,
  askAgent,
  type Change,
  type ChatEvent,
  type Files,
  getChat,
  lineDelta,
  openChatStream,
  type RoundSkill,
  stopChat,
} from "../../rounds";
import { AnswerColumn } from "../AnswerColumn";
import { ConsentDialog } from "../ConsentDialog";
import { SourceLink } from "../SourceLink";
import { ConnectAgent, ConnectionStatus, useBridge } from "./ConnectAgent";
import { ChevronIcon, SendIcon } from "./icons";

type TurnState = "working" | "done" | "failed" | "stopped";
type Turn = {
  chatId: string;
  turn: number;
  text: string;
  events: ChatEvent[];
  state: TurnState;
  agent: string;
  /** What this turn changed, when it ended on this page; null for turns from before the page opened. */
  changes: Change[] | null;
};
/** The CLI and the id of its model. */
type Choice = { harness: string; model: string };

const CHOICE_KEY = "rounds.agent";
const BACKUP_POLL_MS = 4000;

function savedChoice(): Choice | null {
  try {
    const raw = localStorage.getItem(CHOICE_KEY);
    return raw ? (JSON.parse(raw) as Choice) : null;
  } catch {
    return null;
  }
}

function errorText(e: unknown): string {
  const code = e instanceof ApiError ? e.code : undefined;
  switch (code) {
    case "agent_busy":
      return "The AI is still working on your last message.";
    case "unknown_skill":
      return "That skill isn't available any more. Pick another.";
    case "too_large":
    case "too_many_files":
      return "Your files are too big to send to the AI.";
    default:
      return "Couldn't reach the AI. Try again.";
  }
}

/** Why a turn went wrong, in the CLI's own words when it gave some (a usage limit, a sign-in that expired). */
function problemOf(turn: Turn): string | null {
  const said = turn.events.findLast((e) => e.kind === "error")?.payload.message;
  if (typeof said === "string" && said) return said;
  return turn.state === "failed" ? "This answer didn't finish." : null;
}

/** The skill the AI works with: the ones picked for this part first, then the whole library. */
function SkillChooser({
  value,
  picked,
  onChange,
  disabled,
}: {
  value: RoundSkill | null;
  picked: RoundSkill[];
  onChange: (s: RoundSkill | null) => void;
  disabled: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<Skill[]>([]);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open || !q.trim()) {
      setFound([]);
      return;
    }
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      getSkills(q.trim(), 8, ctrl.signal)
        .then(setFound)
        .catch(() => undefined);
    }, 150);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [open, q]);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const listed: RoundSkill[] = q.trim() ? found : picked;
  const pick = (s: RoundSkill | null) => {
    onChange(s);
    setOpen(false);
    setQ("");
  };

  return (
    <div className="ag-skill" ref={box}>
      <button
        type="button"
        className="ag-skill-btn"
        aria-haspopup="true"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => setOpen(!open)}
      >
        Skill: <span>{value ? value.name : "none"}</span>
        <ChevronIcon />
      </button>
      {value?.source_url && !open && <SourceLink href={value.source_url} name={value.name} />}
      {open && (
        <div className="ag-skill-pop">
          <input
            // biome-ignore lint/a11y/noAutofocus: the search is what was just opened
            autoFocus
            aria-label="Search skills"
            placeholder="Search every skill"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setOpen(false);
            }}
          />
          <ul aria-label="Skills">
            {listed.map((s) => (
              <li key={s.id}>
                <button type="button" aria-pressed={value?.id === s.id} onClick={() => pick(s)}>
                  <strong>{s.name}</strong>
                  <span>{s.description}</span>
                </button>
                {s.source_url && <SourceLink href={s.source_url} name={s.name} />}
              </li>
            ))}
            {!q.trim() && value && (
              <li>
                <button type="button" onClick={() => pick(null)}>
                  <strong>No skill</strong>
                </button>
              </li>
            )}
          </ul>
        </div>
      )}
    </div>
  );
}

type Props = {
  slug: string;
  me: Me | null;
  /** Whether the panel is the one on show. */
  shown: boolean;
  chats: AgentChat[];
  /** The part the visitor is on; null in a round with only one. */
  part: number | null;
  /** The skill the AI has, and the ones picked for this part. */
  skill: RoundSkill | null;
  picked: RoundSkill[];
  onSkill: (skill: RoundSkill | null) => void;
  paths: string[];
  getFiles: () => Files;
  onBusy: (busy: boolean) => void;
  /** Reloads the files after a turn and returns what it changed since `before`. */
  onTurnEnd: (before: Files) => Promise<Change[]>;
  onOpenChange: (change: Change) => void;
  onOpenFile: (path: string) => void;
  onSignIn: () => void;
  refreshMe: () => void;
};

export function AgentPanel({
  slug,
  me,
  shown,
  chats,
  part,
  skill,
  picked,
  onSkill,
  paths,
  getFiles,
  onBusy,
  onTurnEnd,
  onOpenChange,
  onOpenFile,
  onSignIn,
  refreshMe,
}: Props) {
  const [harnesses, setHarnesses] = useState<Harness[]>([]);
  const [chosen, setChosen] = useState<Choice | null>(savedChoice);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [consent, setConsent] = useState<{ text: string } | null>(null);
  const [consenting, setConsenting] = useState(false);
  // agreeing here takes effect before `me` reloads
  const [agreed, setAgreed] = useState(false);
  const seen = useRef(new Map<string, Set<number>>());
  const streams = useRef(new Map<string, () => void>());
  const before = useRef<Files>({});
  const list = useRef<HTMLDivElement>(null);
  const working = turns.some((t) => t.state === "working");
  const busy = working || sending;

  useEffect(() => onBusy(working), [working, onBusy]);

  useEffect(() => {
    getOptions()
      .then((o) => setHarnesses(o.harnesses))
      .catch(() => setHarnesses([]));
  }, []);

  const health = useBridge(shown);
  // each CLI says which models it has
  const modelsOf = (h: Harness) => (health?.allowed && health.clis?.[LOCAL_CLI[h.id]]?.models) || [];
  const connected = harnesses.filter((h) => modelsOf(h).length > 0);
  // what the visitor picked while it's there, else the default of the first one that is
  const picks = connected.flatMap((h) => modelsOf(h).map((m) => ({ harness: h, model: m })));
  const pick =
    picks.find((p) => p.harness.id === chosen?.harness && p.model.id === chosen.model) ?? picks.at(0);
  const choose = (next: Choice) => {
    localStorage.setItem(CHOICE_KEY, JSON.stringify(next));
    setChosen(next);
  };

  // the one whose setup is open: asked for, or the only way on while nothing is connected
  const [setup, setSetup] = useState<string | null>(null);
  const missing = harnesses.filter((h) => !connected.includes(h));
  const connecting =
    health === undefined
      ? undefined
      : (missing.find((h) => h.id === setup) ?? (connected.length === 0 ? missing.at(0) : undefined));

  // the chat whose turn is under way; a turn ends once, however many signals say so
  const open = useRef<string | null>(null);

  const finish = useCallback(
    async (chatId: string, state: TurnState) => {
      if (open.current !== chatId) return;
      open.current = null;
      setTurns((ts) => ts.map((t) => (t.chatId === chatId && t.state === "working" ? { ...t, state } : t)));
      try {
        const changes = await onTurnEnd(before.current);
        setTurns((ts) =>
          ts.map((t, i) => (i === ts.length - 1 && t.chatId === chatId ? { ...t, changes } : t)),
        );
      } catch {
        // the files stay as they were; the next load shows the agent's changes
      }
    },
    [onTurnEnd],
  );

  const follow = useCallback(
    (chatId: string) => {
      if (streams.current.has(chatId)) return;
      if (!seen.current.has(chatId)) seen.current.set(chatId, new Set());
      const ids = seen.current.get(chatId) as Set<number>;
      const close = openChatStream(
        chatId,
        (e) => {
          if (ids.has(e.id)) return;
          ids.add(e.id);
          setTurns((ts) =>
            ts.map((t) =>
              t.chatId === chatId && t.turn === e.turn ? { ...t, events: [...t.events, e] } : t,
            ),
          );
        },
        (status) => {
          if (status === "ready") void finish(chatId, "done");
          else if (status === "void") void finish(chatId, "failed");
        },
      );
      streams.current.set(chatId, close);
    },
    [finish],
  );

  /** Runs a turn on the visitor's computer. One that can't be seen through is ended, so the round can go on. */
  const runTurn = useCallback((chatId: string, turn: number) => {
    startLocalTurn(chatId, turn).catch(() => stopChat(chatId).catch(() => undefined));
  }, []);

  // the conversation so far, from the round's chats
  // biome-ignore lint/correctness/useExhaustiveDependencies: loaded once per round
  useEffect(() => {
    let live = true;
    (async () => {
      const loaded: Turn[] = [];
      for (const c of chats) {
        try {
          const chat = await getChat(c.id);
          const agent = [chat.agent, chat.model, chat.skill].filter(Boolean).join(" · ");
          const texts = new Map(chat.messages.map((m) => [m.turn, m.text]));
          const ids = new Set(chat.events.map((e) => e.id));
          seen.current.set(chat.id, ids);
          for (let n = 1; n <= chat.turn; n++) {
            const last = n === chat.turn;
            const state: TurnState =
              last && chat.status === "running"
                ? "working"
                : last && chat.status === "void"
                  ? chat.failure_reason === "stopped"
                    ? "stopped"
                    : "failed"
                  : "done";
            loaded.push({
              chatId: chat.id,
              turn: n,
              text: texts.get(n) ?? "",
              events: chat.events.filter((e) => e.turn === n),
              state,
              agent,
              changes: null,
            });
          }
          if (chat.status === "running") {
            before.current = getFiles();
            open.current = chat.id;
            follow(chat.id);
            // it goes on if this page is still running it, and ends if a reload cut it off
            runTurn(chat.id, chat.turn);
          }
        } catch {
          // a chat that can't be read is left out
        }
      }
      if (live) setTurns(loaded);
    })();
    return () => {
      live = false;
    };
  }, [slug]);

  useEffect(
    () => () => {
      for (const close of streams.current.values()) close();
      streams.current.clear();
    },
    [],
  );

  // a backstop for the stream: a turn that ends between two of its polls still ends here
  useEffect(() => {
    const current = turns.find((t) => t.state === "working");
    if (!current) return;
    const t = setInterval(() => {
      getChat(current.chatId)
        .then((c) => {
          if (c.status === "ready") void finish(current.chatId, "done");
          else if (c.status === "void")
            void finish(current.chatId, c.failure_reason === "stopped" ? "stopped" : "failed");
        })
        .catch(() => undefined);
    }, BACKUP_POLL_MS);
    return () => clearInterval(t);
  }, [turns, finish]);

  // a new message scrolls into view, and the reply stays in view as it's written unless the visitor scrolls up
  // biome-ignore lint/correctness/useExhaustiveDependencies: each new turn scrolls to the newest
  useEffect(() => {
    if (list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [turns.length, setup]);
  useEffect(() => {
    const el = list.current;
    if (!el) return;
    let atEnd = true;
    const scrolled = () => {
      atEnd = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
    };
    const toEnd = () => {
      if (atEnd) el.scrollTop = el.scrollHeight;
    };
    const written = new MutationObserver(toEnd);
    // the list has no height until its tab is opened
    const shown = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(toEnd);
    el.addEventListener("scroll", scrolled);
    written.observe(el, { childList: true, characterData: true, subtree: true });
    shown?.observe(el);
    return () => {
      el.removeEventListener("scroll", scrolled);
      written.disconnect();
      shown?.disconnect();
    };
  }, []);

  const send = async (message: string, justAgreed = false) => {
    if (!me) {
      onSignIn();
      return;
    }
    if (!me.consented && !agreed && !justAgreed) {
      setConsent({ text: message });
      return;
    }
    if (!pick || busy) return;
    const { harness, model } = pick;
    setSending(true);
    setError(null);
    const files = getFiles();
    try {
      const r = await askAgent(slug, {
        text: message,
        harness: harness.id,
        model: { id: model.id, label: model.label },
        skill_id: skill?.id ?? null,
        files,
      });
      before.current = files;
      open.current = r.chat_id;
      const agent = [harness.label, model.label, skill?.name].filter(Boolean).join(" · ");
      setTurns((ts) => [
        ...ts,
        {
          chatId: r.chat_id,
          turn: r.turn,
          text: message,
          events: [],
          state: "working",
          agent,
          changes: null,
        },
      ]);
      setText("");
      follow(r.chat_id);
      runTurn(r.chat_id, r.turn);
    } catch (e) {
      if (e instanceof ApiError && e.code === "login_required") onSignIn();
      else if (e instanceof ApiError && e.code === "consent_required") setConsent({ text: message });
      else setError(errorText(e));
    } finally {
      setSending(false);
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (text.trim()) void send(text.trim());
  };

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      if (text.trim()) void send(text.trim());
    }
  };

  const stop = async () => {
    const current = turns.find((t) => t.state === "working");
    if (!current) return;
    try {
      await stopChat(current.chatId);
      stopLocalTurn(current.chatId);
      await finish(current.chatId, "stopped");
    } catch {
      setError("Couldn't stop the AI. Try again.");
    }
  };

  const it = part === null ? "this" : `Part ${part}`;
  const suggestions = [
    "Walk me through this codebase",
    `Help me plan ${it} without changing code`,
    `Write a failing test for ${it}`,
  ];

  return (
    <section className="ag" aria-label="AI">
      {health !== undefined && harnesses.length > 0 && (
        <ConnectionStatus
          connected={connected}
          missing={missing}
          open={setup !== null && connecting !== undefined}
          onSetup={(h) => setSetup(h?.id ?? null)}
        />
      )}
      <div className="ag-list" ref={list}>
        {turns.length === 0 && !connecting && (
          <div className="ag-empty">
            <ul>
              {suggestions.map((s) => (
                <li key={s}>
                  <button type="button" className="ag-suggest" onClick={() => setText(s)}>
                    {s}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {turns.map((t, i) => {
          const newAgent = i === 0 || turns[i - 1].agent !== t.agent;
          return (
            <div key={`${t.chatId}-${t.turn}`} className="ag-turn">
              {newAgent && <p className="ag-agent">{t.agent}</p>}
              <p className="ag-you">{t.text}</p>
              <div className="ag-reply">
                <AnswerColumn
                  events={t.events}
                  files={paths}
                  working={t.state === "working"}
                  problem={problemOf(t)}
                  onOpenFile={onOpenFile}
                />
                {t.state === "stopped" && <p className="ag-note">Stopped. Your files are as they were.</p>}
                {t.changes && t.changes.length > 0 && (
                  <div className="ag-changes">
                    <span className="ag-changes-label">
                      Changed {t.changes.length} file{t.changes.length === 1 ? "" : "s"}
                    </span>
                    <ul>
                      {t.changes.map((c) => {
                        const d = lineDelta(c.before, c.after);
                        return (
                          <li key={c.path}>
                            <button type="button" className="ag-change" onClick={() => onOpenChange(c)}>
                              <span className="ag-change-path">{c.path}</span>
                              {c.before === null ? (
                                <span className="ag-new">new</span>
                              ) : c.after === null ? (
                                <span className="ag-del">deleted</span>
                              ) : (
                                <>
                                  <span className="ag-add">+{d.added}</span>
                                  <span className="ag-rem">−{d.removed}</span>
                                </>
                              )}
                            </button>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                )}
                {t.changes && t.changes.length === 0 && t.state === "done" && (
                  <p className="ag-note">No files changed.</p>
                )}
              </div>
            </div>
          );
        })}
        {connecting && !working && (
          <ConnectAgent
            health={health ?? null}
            harnesses={missing}
            harness={connecting}
            onHarness={(h) => setSetup(h.id)}
          />
        )}
      </div>

      {error && (
        <p className="ag-error" role="alert">
          {error}
        </p>
      )}
      <form className="ag-compose" onSubmit={submit}>
        <div className="ag-write">
          <textarea
            aria-label="Ask the AI"
            placeholder="Ask about the code"
            value={text}
            rows={1}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={onKey}
          />
          {working ? (
            <button type="button" className="ag-send stop" onClick={stop} aria-label="Stop the AI">
              <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
                <rect width="12" height="12" rx="2" fill="currentColor" />
              </svg>
            </button>
          ) : (
            <button
              type="submit"
              className="ag-send"
              disabled={!text.trim() || sending || !pick}
              aria-label="Send"
            >
              <SendIcon />
            </button>
          )}
        </div>
        <div className="ag-with">
          <SkillChooser value={skill} picked={picked} onChange={onSkill} disabled={busy} />
          {pick && (
            <select
              aria-label="Model"
              title={pick.model.description}
              value={`${pick.harness.id}|${pick.model.id}`}
              onChange={(e) => {
                const [h, m] = e.target.value.split("|");
                choose({ harness: h, model: m });
              }}
              disabled={busy}
            >
              {connected.map((h) => (
                <optgroup key={h.id} label={h.label}>
                  {modelsOf(h).map((m) => (
                    <option key={m.id} value={`${h.id}|${m.id}`}>
                      {m.label}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
          )}
        </div>
      </form>
      {consent && (
        <ConsentDialog
          busy={consenting}
          onCancel={() => setConsent(null)}
          onAgree={async () => {
            setConsenting(true);
            try {
              await giveConsent();
              setAgreed(true);
              refreshMe();
              setConsent(null);
              await send(consent.text, true);
            } catch {
              setError("Couldn't save that. Try again.");
            } finally {
              setConsenting(false);
            }
          }}
        />
      )}
    </section>
  );
}
