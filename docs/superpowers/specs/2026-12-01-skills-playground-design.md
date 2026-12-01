# Skills Playground: design

Date: 2026-12-01 · Status: approved 2026-12-01 · Repo: `corridor/gg-skills`
UI mock (approved): [Skills Playground UI](https://claude.ai/artifact/XrqTfKSW7UgTgUg96vBdzz)

## Why

Agent skills (folders with a `SKILL.md`, used by Claude Code, Codex and other coding agents)
are spreading fast. The top skills on skills.sh have millions of installs. Nobody measures
whether a skill actually makes the answers better:

- skills.sh, Skill Leaderboard and MCP Market rank by installs or GitHub stars: popularity,
  not quality.
- Happycapy Skill Arena scores skills with AI judges on fixed tasks, on one fixed model.
- skillsarena.ai measures how often an agent *picks* a skill, not what the skill produces.
- SkillHub has a thumbs up/down widget on a store page, with no way to try the skill.
- SkillsBench (research, 2026) found curated skills help on average (+16 points) but many
  don't, and self-written ones barely help. "Does this skill actually help?" is an open,
  interesting question.

No one collects **human judgments of skill output under the real harnesses**. That is the gap.

The playground is open source and is also marketing for Corridor, the same play as gglint: a
useful public tool that developers who use coding agents visit, share and link to. Model and
sandbox costs are accepted for now. If cost becomes a problem, that means it worked.

## What it is

A website where anyone can put a skill to a blind test. They type a task and watch two
anonymous answers from the same harness and model, one **with** the skill and one
**without**. Then they vote for the better one. Votes feed a public leaderboard of skills
ranked by how often they beat no skill.

## Goals (v1)

- **Blind battle:** skill vs. no skill, same harness, same model, same task.
- **Real harnesses:** Claude Code and Codex running headless, the actual CLIs, not imitations.
- **Leaderboard:** each skill's win rate against no skill, with a confidence range, filterable
  by harness and model.
- **Shareable:** public battle pages, skill pages, and README badges that link back.
- **Open source and self-hostable.**

## Non-goals (v1)

- Skill vs. rival skill battles. They are planned next, so the data model must allow them
  (see Leaderboard).
- Users submitting their own skills. In v1 only admins add skills.
- Skills that need MCP servers, their own accounts or API keys, or files we can't provide.
- Selling, hosting or installing skills for users.
- Harnesses other than Claude Code and Codex (later, through the same harness interface).
- Paid tiers; visitors pasting their own API keys.
- Visitors' Claude logins: Anthropic doesn't allow other sites to use them without written
  approval (see "Who pays for model usage").
- Uploading files as part of a task.

## Anti-goals (failure even if it technically works)

- **Rankings people can dismiss.** The two sides differ in anything other than the skill,
  the "harness" isn't really the harness, or votes are easy to rig.
- **Leaking our model API keys,** or letting sandboxes be used to attack other sites.
- **Battles so slow or flaky that people leave before voting.**
- **Publishing someone's task without telling them first.**

## Approaches considered

| | Approach | Trade-off | Decision |
|---|---|---|---|
| A | Run the real Claude Code / Codex CLIs headless in cloud sandboxes, one sandbox per side | Faithful, so the rankings are credible. Slower (30 s to minutes per answer) and more moving parts. | **Chosen** (proposed and accepted) |
| B | Our own agent loop that calls model APIs and imitates each harness | Fast and simple, but it isn't really Claude Code or Codex, so any skill author can wave away a bad ranking | Rejected |
| C | Pre-recorded battles: fixed tasks run ahead of time, visitors only vote | Instant and easy to moderate, but nobody can try their own task, so it isn't a playground | Rejected for v1. It may come back later to collect votes before traffic arrives. |

**Battle format (decided by the product owner):** v1 is **skill vs. no skill only**. Skill
vs. rival skill comes later.

## The battle

### Flow

1. The visitor signs in with GitHub. Browsing needs no sign-in; starting a battle or voting
   does.
2. They pick a **skill** (search the catalog, or "random skill"), a **harness** (Claude Code or
   Codex) and a **model** offered for that harness. The skill page suggests example tasks.
3. They type a task.
4. Two sandboxes start from the same image. One has the skill installed, the other has no
   skills. Which one shows as **A** and which as **B** is random for each battle.
5. Both sides stream live, side by side: the agent's text, tool calls (collapsed by default)
   and files it creates.
6. The visitor may send follow-up messages, which go to both sides (up to 5 turns in all).
7. The visitor votes: **A is better / Tie / Both bad / B is better**. The vote ends the
   battle and reveals which side had the skill, and whether the skill was actually used.
8. The battle page becomes public and shareable.

### Look and feel (approved mock)

Simple, like ChatGPT. Three screens share a slim left sidebar (New battle, Leaderboard, the
visitor's past battles, account). Corridor's DM Sans font and blue; light and dark themes.

- **Start a battle:** a headline and one rounded message box. Inside the box: the task text
  and three pill pickers (skill with search, harness, model) plus a round send button.
  Example tasks as chips below. One line: tasks and answers become public after the vote.
- **Battle:** the task as a chat bubble. Answer A and Answer B side by side as plain replies
  (no cards), each with a one-line collapsible summary ("Ran 4 commands, made 2 files ·
  2m 06s") and a preview of any page it built. One row of pill buttons: A is better / Tie /
  Both bad / B is better. The follow-up box sits at the bottom until the vote. After the
  vote: small "with frontend-design" / "no skill" labels on each side, one line saying what
  the vote counted as, and New battle / Leaderboard buttons.
- **Leaderboard:** a plain list: rank, skill and repo, win rate against no skill with a thin
  bar and a 50% tick, votes. A dashed "No skill · 50%" line splits the list. A harness
  toggle. The confidence range, both-bad rate and failure rate move to a later skill page.

```
 ┌ sidebar ┐ ┌──────────────────────────────────────────────────────────┐
 │ + New   │ │                     [ task bubble ]                      │
 │ Leader- │ │  Answer A                      Answer B                   │
 │ board   │ │  text…                         text…                      │
 │         │ │  › Ran 4 commands              › Ran 2 commands           │
 │ Your    │ │  [ page preview ]              [ page preview ]           │
 │ battles │ │  Which is better? (A) (Tie) (Both bad) (B)               │
 │         │ │  ( Ask both a follow-up…                          ↑ )    │
 └─────────┘ └──────────────────────────────────────────────────────────┘
```

### Fairness: the skill is the only difference

- Same sandbox image, same empty workspace, same harness version, same model and settings,
  same limits. Both sides start at the same time.
- No other skills on either side, and identical harness configuration.
- A/B placement is random, and the battle records which side had the skill so position bias
  can be checked.
- **The skill side is always told to use the skill** (decided by the product owner: the
  site exists to judge what a skill does when it is used). On that side the task is sent
  with the harness's explicit skill mention in front of it: `/skill-name` for Claude Code,
  `$skill-name` for Codex. The visitor never sees this prefix. Without it, the agent often
  doesn't load the skill, both sides come out the same, and the vote is wasted. The event
  stream is checked for whether the skill was actually loaded, and that is stored on the
  battle and shown after the vote. A vote counts only if the skill actually loaded.

### Keeping it blind until the vote

- The skill is installed in the harness's user-level folder (`~/.claude/skills/`,
  `~/.agents/skills/`), not the workspace, so files the agent lists in the workspace don't
  give it away.
- Before the vote, events that load or read the skill are hidden on the skill side. The
  other side has none, so showing even a generic "loaded instructions" line would reveal
  the skill side. All tool calls are shown in full after the vote.
- The agent's own text is never edited. If it names the skill ("I'll use the
  frontend-design skill"), that stays. Editing the answer would change what is being
  judged, and the editing itself could give the side away.
- Each battle records whether the skill's name appeared anywhere in what the visitor saw
  before voting. Rankings count those votes, but the data allows checking whether they
  differ and excluding them later if they do.

### When a side fails

- **Infrastructure failures** (a sandbox didn't start, the model provider or our gateway
  went down): the battle is void, isn't scored, and the visitor can rerun it.
- **Agent failures on one side** (hit the 10-minute limit, ran out of its token budget, the
  CLI crashed): the side that finished wins automatically, and the result counts in the
  score. Otherwise a skill that makes the agent hang would simply drop out of the rankings
  and look better than it is. Skill pages also show the skill side's failure rate.
- **Agent failures on both sides:** void.
- In a follow-up turn the same rules apply, and the battle ends there.

## Leaderboard

- **Score:** win rate against no skill = (wins + ½ × ties) ÷ counted results. "Both bad"
  counts as a tie in the score and is shown separately as "both bad %". Automatic results
  from one-side failures count (see "When a side fails").
- **Versions:** the ranking pools all approved versions of a skill, so a skill that is
  updated often still reaches 20 votes. The skill page breaks the score down by version.
- **Confidence:** a 95% Wilson interval and the vote count are shown. A skill needs **20
  counted votes** to be ranked; below that it's listed as "provisional".
- **Ranking:** sorted by the lower end of the interval, so a skill that won 3 of 3 battles
  doesn't top the list.
- **The 50% line is "no skill".** Skills below it made answers worse, and the page says so.
- **Views:** default pools all battles. Filters for harness and model. Category filter for
  browsing.
- **Skill page (after v1's first release):** score by harness and by model, confidence
  range, both-bad and failure rates, recent public battles, example tasks, a link to the
  skill's source, and a README badge snippet. The v1 leaderboard shows only win rate and
  votes, but the data for all of these is stored from day one.
- **Ready for skill vs. skill:** each battle is stored as two *contestants*, each either a
  skill version or "no skill". Skill vs. skill battles and Bradley-Terry ratings (the method
  LMArena uses) can then be added without reworking stored data.

## Skill catalog

- **Seed:** gglint's `skills_corpus`: the top 1,000 skills on skills.sh, with source repo,
  skill name, install counts and `SKILL.md` path. The `SKILL.md` folders for 130 repos are
  already downloaded; the import fetches the rest from GitHub.
- **Seed list in this repo:** the corpus is gitignored in gglint, so the import copies the
  skill list (not the skill files) into this repo.
- **Licences (decided by the product owner): only openly licensed skills.** A skill is
  listed only if its licence is an open-source licence such as MIT, Apache-2.0, ISC, BSD or
  CC0. A licence file in the skill's own folder overrides the repo's licence:
  `anthropics/skills` licenses each skill separately, and its document skills are
  source-available, not open. Skills with no licence, or a source-available or proprietary
  one, are excluded. So is any skill whose licence can't be determined. The open dataset
  contains only listed skills. In the top 1,000, about 780 skills are in repos with an
  open licence, 164 in repos with no licence file, and about 40 point at repos that no
  longer exist.
- **Versions:** each skill is pinned to a git commit. Only commits that change the skill's
  own folder make a new version. Otherwise skills in busy repos would get a new version
  every day. A daily sync job finds new versions, and an **admin approves each one before
  it goes live**, because a new commit could add an MCP dependency or harmful instructions.
  Votes are stored against the version they were cast on.
- **Runnable check:** the import marks each skill runnable or not. Skills that need MCP
  servers, credentials, accounts or files we can't supply are not runnable. Automatic
  checks flag candidates and an admin confirms. v1 launches with a curated set of roughly
  100–200 runnable skills.
- **Categories (browsing only in v1):** assigned at import by an LLM from the skill's
  description; admins can edit them.
- **Example tasks:** three per skill, generated at import; admins can edit them.
- **Adding skills:** admins add a skill by GitHub URL.
- The site links to each skill's source on GitHub rather than republishing its text.

## How a battle runs

```
 browser ──SSE── api (FastAPI) ── Postgres ── worker ──► sandbox A (skill)
                                                     └──► sandbox B (no skill)
                                                              │
                         model gateway ◄──── both sandboxes call models here
                         (holds the real API keys)
```

- **web:** React + TypeScript (Vite), pnpm, biome.
- **api:** Python 3.14, FastAPI, uv, ruff, ty, SQLAlchemy + Alembic, Postgres. Serves pages'
  data and streams battle events to the browser over SSE. Streams must survive a page
  reload, so the browser can reconnect and catch up from stored events.
- **worker:** runs battles. Battles last minutes and hold sandbox connections, so this is a
  separate process from the api. It writes every event to Postgres as it arrives; the api
  relays them.
- **Model gateway:** a small proxy that sandboxes call instead of the model providers. Only
  the gateway holds the real Anthropic and OpenAI keys. Each battle gets a token that works
  only for that battle and only until it ends. The gateway enforces per-battle token and
  spend caps and records usage per battle. Claude Code is pointed at it with
  `ANTHROPIC_BASE_URL`; Codex with its model-provider base URL setting. Nothing secret goes
  inside a sandbox.
- **Sandbox provider: E2B**, behind a `SandboxProvider` interface. E2B has a ready Claude Code
  template, streams command output live, and public guides run Codex in it. A Docker
  implementation of the same interface serves local development and self-hosting. Daytona
  is avoided for v1 because it reportedly returns command output only when the command exits.
- **Harness adapters:** a `Harness` interface with `ClaudeCode` and `Codex` implementations.
  Each one knows how to:
  - install a skill: Claude Code `.claude/skills/<name>/`; Codex `.agents/skills/<name>/`
    (check against current Codex docs);
  - run a turn headless: `claude -p --output-format stream-json --verbose` and
    `codex exec --json`;
  - continue for follow-ups: `claude -p --resume <session>` and `codex exec resume`;
  - translate its event stream into one common format: text, tool call, tool result, file
    written, skill loaded, done, error.
- **Sandbox image:** one base image with both CLIs pinned to exact versions, plus Python,
  Node and the libraries skills commonly need. Work out that list from the runnable skills.
  It is rebuilt on purpose, never implicitly, and each battle records the harness versions
  it ran.
- **Files:** after each turn, files that changed in each workspace are copied to
  S3-compatible storage with the battle. HTML previews in a sandboxed iframe; images,
  Markdown and code render inline; anything else is a download.

### Who pays for model usage (decided by the product owner)

The site is built around API keys, plus Sign in with ChatGPT for Codex.

- **Claude Code battles always use Corridor's Anthropic API key.** Anthropic's terms don't
  let third-party sites offer Claude.ai login or route requests through visitors'
  Pro/Max/Ultra credentials without its approval.
- **Codex battles use Corridor's OpenAI API key by default.** A visitor may instead **sign in
  with ChatGPT** (OpenAI's Sign in with ChatGPT). Their Codex battles then run on their own
  ChatGPT plan's usage. Corridor's own ChatGPT subscription is never used to serve visitors.
- **Sign in with ChatGPT is switched off until OpenAI approves Corridor.** OpenAI offers it to
  hosted apps only after approval (interest form), and issues a client ID then. The code
  ships behind a setting (`siwc_enabled`) and is tested against a fake OAuth server.
- **The visitor's ChatGPT token never enters a sandbox.** It is stored encrypted at rest. For
  a ChatGPT-billed battle the gateway sends the sandbox's requests to OpenAI's Responses API
  with `Authorization: Bearer <visitor's access token>`, and forces `store: false` and
  `stream: true` as OpenAI's docs require. Tokens are refreshed before a battle starts, and
  the visitor can disconnect at any time, which deletes the stored tokens.
- **Each battle records who paid:** `billing` is `corridor` or `chatgpt`. The daily spend
  ceiling counts only Corridor-billed usage. A ChatGPT-billed battle still counts toward
  the visitor's daily battle cap, because sandboxes cost Corridor money.
- **If the visitor's ChatGPT plan hits its usage limit mid-battle,** the battle is void (the
  infrastructure-failure rule), and the visitor sees "Your ChatGPT plan's usage limit was
  reached." It is never counted as a loss for either side.
- Both sides of a ChatGPT-billed battle use the same visitor token, so the only difference
  between the sides is still the skill.

### Limits (v1 defaults, all configurable)

- 10 minutes per side per turn; up to 5 turns per battle.
- A sandbox is shut down after the vote, or 15 minutes after the last activity.
- A whole battle lasts at most 60 minutes. The E2B plan must allow sandboxes to live that
  long (E2B's entry tier reportedly caps sandboxes at 1 hour; check this).
- 20 battles per user per day.
- **Global limits:** a cap on battles running at once. Beyond it, new battles wait in a
  queue and the visitor sees their place in line. Each battle uses two sandboxes, so set
  the cap at half the E2B plan's sandbox limit and within the Anthropic and OpenAI rate
  limits. A configurable **daily spend ceiling** stops new battles when reached (a kill
  switch). The actual values are set at deploy time.
- Sandboxes can reach only an allowlist: the model gateway, package registries (PyPI, npm)
  and GitHub. Check that E2B supports this.

### Build order

Single-turn battles first, end to end. Follow-up turns (session resume, keeping sandboxes
alive between turns) come last.

### Hosting

AWS ECS with Terraform, in its own AWS account, like corridor-platforms. The Docker Compose
setup stays the self-hosting path.

## Accounts, votes and rigging

- Sign in with GitHub. Browsing the leaderboard, skill pages and battle pages needs no
  account.
- One vote per battle, and only by the person who started it.
- Votes from GitHub accounts younger than 30 days are stored but don't count toward rankings.
- Votes on a skill by the owner of the skill's GitHub repo don't count.
- Per-user daily battle cap (above).

## Privacy and publishing

- Before their first battle, the visitor agrees that tasks and answers are published on the
  battle page and may be released in an open dataset, and is told not to paste secrets.
- Battle pages are public after the vote. The visitor can delete a battle's content later;
  the vote still counts.
- Each task is run through a moderation check before any sandbox starts. Admins can hide a
  battle.

## Sharing hooks (the marketing side)

- Public battle pages with a preview image for links.
- A README badge per skill and harness, e.g. "beats no skill 68% · Claude Code", linking to
  the skill page. Skill authors putting it in their READMEs is the main growth loop.
- "Built by Corridor" in the footer, with a link to gglint.

## Open source

- Apache-2.0, same as gglint.
- `docker compose up` runs web, api, worker, gateway and Postgres with the Docker sandbox
  provider. Self-hosters bring their own model API keys.

## Success

Battles run, counted votes, skills with a ranked score, README badges in skill repos, and
GitHub stars on this repo. No targets are set yet.

## Later

- Skill vs. rival skill battles, Bradley-Terry ratings.
- Claude subscription logins for visitors, only if Anthropic gives written approval.
- Public skill submission by authors.
- More harnesses: OpenCode, Gemini CLI, Cursor CLI.
- Pre-recorded battles to seed votes.
- Open dataset releases.
- Files as task input.

## Left to the builder

- How events get from worker to api (Postgres LISTEN/NOTIFY, Redis, or similar).
- Exact schema, beyond the contestant model above.
- UI styling.
- E2B template details.
- Which LLM generates categories and example tasks.
- Which moderation service checks tasks.
- What goes in the sandbox image.

## Calls made without the product owner (please check)

1. *(Now decided by the product owner: the skill side is always told to use the skill, and
   only openly licensed skills are listed.)*
2. GitHub sign-in is required to start a battle or vote.
3. Follow-up turns are allowed (up to 5), and the vote ends the battle.
4. "Both bad" counts as a tie in the score.
5. Ranked after 20 votes, sorted by the lower end of the confidence range.
6. Tasks and answers are public after the vote.
7. Admin-only skill adding in v1, from a curated runnable set of about 100–200 skills.
8. Stack: FastAPI + React + Postgres; E2B for sandboxes; Apache-2.0.
9. Blind until the vote: the skill is installed outside the workspace, skill-load events are
   hidden before the vote, and the agent's text is never edited (leaks are recorded instead).
10. One-side agent failures count as an automatic loss for the side that failed;
    infrastructure failures void the battle.
11. New upstream versions go live only after an admin approves them; rankings pool
    approved versions.
12. A global concurrency queue and a daily spend kill switch, with values set at deploy.
13. Hosting on AWS ECS with Terraform in a separate AWS account.
