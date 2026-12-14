# Pick a skill, then write the prompt; test it blind or just use it

## Why

The start page used the text a visitor typed to *find* a skill as the task the agents ran. A search phrase ("make
slides") is rarely the prompt someone wants to run, and every chat was a blind two-agent test even when the visitor
only wanted to use the skill. Finding a skill and using it are separate steps, and blind ranking is one way to use
it, not the only one.

## What the visitor sees

1. **Find.** The task box, with its current wording, and **Find skills**. Suggestions appear as they do today.
2. **Pick.** Clicking a skill sends nothing. The box turns into the prompt box: a small chip at its top left, only
   as wide as the skill's name, with its Source link and an × to go back to the suggestions; then an empty prompt
   ("What do you want to do with this skill?"). The bottom row keeps the existing pill style: a **Mode** pill
   (**Blind test** by default, or **Just use**; each one's short explanation shows only inside its menu, so
   switching never changes the page's size), the harness and model pills, and **Start**. Nothing runs until Start.
   Step 1 keeps its existing look, harness and model pills included.
3. A skill brought from the Library skips step 1 and lands on step 2.
4. **Signed out**, everything still works up to the button: they can type, pick and choose. Pressing **Find skills**
   or **Start** keeps all of it (the task, the skill, the prompt, the mode, the harness and model) for the tab and
   sends them to GitHub sign-in. Back on the start page it is all there exactly as it was, and a pressed **Find
   skills** carries on by itself; **Start** waits for them, since it runs agents and may first ask for consent.

**Blind test** is the chat as it is today: two agents, one with the skill, a vote, then the reveal.

**Just use** runs one agent with the skill installed. The skill's name is shown, not masked. One full-width answer
column, no vote bar; follow-ups and the file canvas work as in a blind test. The chat stays private to its owner
and never counts on the leaderboard. It counts toward the daily chat limit and budget (at about half the cost).

No notice under the composer or in the consent dialog speaks of chats being made public; the dialog only asks
them not to paste secrets into the task.

## How it works

- `chats.mode`: `test` (default, every existing chat) or `use`, with a check constraint; one Alembic migration.
- `POST /api/chats` takes `mode` (default `test`). A `use` chat has `skill_side = "a"`.
- The runner runs the chat's sides: `("a", "b")` for `test`, `("a",)` for `use`. The sandbox registry keeps the
  chat's sandboxes in side order (a, then b) instead of a fixed pair.
- Outcome of a `use` turn: the side finished → `ready` (open for follow-ups); it failed → `void` with the reason.
  `counted` stays false, so the leaderboard never sees it. No vote is possible (`can_vote` false, vote endpoint
  answers 409).
- A `use` chat shows every event unmasked, as if revealed, but stays readable only by its owner.
- `GET /api/chats/{id}` returns `mode`; the chat page shows one column and no vote for `use`.

## Approaches considered

1. Run a blind test and hide side B: no server change, but twice the cost for an answer nobody sees.
2. A separate pipeline for single runs: duplicates streaming, files, follow-ups and limits.
3. **Chosen:** a `mode` on the existing chat, with the runner running one side or two.

## Not in this change

- Rating or reviewing a skill from a `use` chat.
- Sharing `use` chats publicly.
