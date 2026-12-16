# Spot the Skill: the daily game that opens GG Skills

Date: 2026-12-16 · Status: set aside for [Imposter](2026-12-16-imposter-design.md); may return later for computers

## Why

GG Skills ranks skills by how often they beat no skill. That needs votes, and today one vote costs a visitor a
sign-in, choosing a skill, inventing a prompt and waiting for two agents. Nobody does that for a site with no ratings
yet, so the ratings never start.

The game turns it around. We prepare the skill, the prompt and both answers. Players only judge, in about two minutes
a day, because it is fun. Their judgments become the ratings.

Decided by the product owner:

- The game **is the opening page** of GG Skills. It is fine for the site to be a gaming site at first.
- **We choose** every skill, prompt and answer. Rounds are prepared 10 to 20 days ahead.
- Only **famous skills**, not the whole catalog.

## Goals

- A first-time visitor is playing within seconds, with no sign-in and nothing to read first.
- Every finished round gives one honest judgment of skill against no skill.
- People come back the next day and share their result.

## Non-goals

- Skill against skill, points betting, prizes, or a ranking of players.
- Rounds written by players.
- Generating answers while someone plays.

## Anti-goals (failure even if it works)

- **Invented votes.** We write prompts and run real agents. Only people vote.
- **Rounds picked by who won.** See "Fair rounds".
- **Giving the answer away** before the guess, on the page or in what the server sends.
- **A coin flip.** If players can't tell the answers apart, the game has failed.

## Stages

Each stage is approved separately. **This approval covers stage 1**; the later stages are described so stage 1 doesn't
block them.

| Stage | What | Who sees it |
|---|---|---|
| 1. Test the fun | 10 rounds (2 days), playable from a private link with no sign-in | Anyone we send the link to: the team. The front page doesn't change. |
| 2. Launch | The game at `/`, 100 rounds (20 days) from about 25 skills, streaks, sharing, past days, a Game tab on the leaderboard | Everyone |
| 3. Build on the votes | A page per skill: its prompts, both answers, and the results | Everyone |

**Moving from stage 1 to 2.** At least five people who haven't seen the rounds play all 10, then we talk to them.
Whoever prepares or checks the rounds doesn't count as a tester. Go ahead if:

- they guess right 60–90% of the time overall (near 50% is a coin flip, near 100% is too easy);
- most say the two answers were clearly different in at least 7 of the 10 rounds;
- most say they would play again tomorrow.

With this few people the numbers are a guide, not proof. If it fails, change the skills, prompts or format and test
10 more rounds before building stage 2.

## A round

```
 Spot the Skill · Day 1                              Round 2 of 5  ●●○○○

 "Build a landing page for a small pottery studio…"          [Full prompt]

 ┌ Answer A ────────────────┐   ┌ Answer B ────────────────┐
 │  (the page, live)        │   │  (the page, live)        │
 └──────────────── Expand ──┘   └──────────────── Expand ──┘

 Which would you use?        [ A ]  [ Tie ]  [ B ]
```

After that tap, the same screen asks:

```
 One of these used frontend-design:
 "Gives each page its own look instead of a template."
 Which one?                  [ A ]  [ B ]
```

Then it reveals:

```
 ✅ Right, it was A.    71% of players preferred it too.
 Claude Code · [Source]                              [ Next round ]
```

1. **"Which would you use?" is the data.** It is never scored, and it comes before the skill is named, so the name
   can't sway it. It can't be changed once the skill is named.
2. **"Which one?" is the game.** The skill's one-line promise is the clue. One point if right.
3. The share of players appears once a round has 20 votes. Before that: "You're one of the first to judge this one."
4. If the player preferred the side without the skill, the reveal says so plainly: "You preferred the answer without
   the skill."

After round 5: the score, the five results, and buttons for the next action. In stage 1 that is the other preview day;
in stage 2 it is Share, past days, and the time until the next game.

**What an answer shows.** The agent's final message and its main file, open and rendered: a page runs live, an image
shows as an image, code is highlighted. Other files, tool steps and run time stay hidden until the reveal, because they are
slow to read and can give the skill away.

**On a phone** the answers don't fit side by side, so A and B are tabs above the question, and the question stays in
view.

**Which side is A** is random for each player and stays the same if they reload. This cancels any habit of preferring
the left answer, and a friend can't spoil it with "it's A".

## Stage 2 behaviour

- **Days.** A new game at 00:00 UTC, the same five rounds for everyone, numbered from launch day.
- **Streak.** Consecutive released days on which the player finished all five rounds on the day itself. The score
  doesn't matter. A day with no game never breaks a streak.
- **Past days** can be played any time. They don't add to the streak; their votes count.
- **Running out of rounds.** `/` shows the latest day with "Next game soon".
- **Share** copies text only, with no skill names, so it spoils nothing:

  ```
  Spot the Skill #12  4/5  🟩🟩🟥🟩🟩  🔥6
  ggskills.genguardx.ai
  ```

- **Sign-in** is optional and keeps the streak across devices. What the browser already played moves to the account;
  if both played a round, the account's answer stays.
- **The current start page** moves to `/test`, named **Test a skill**. The sidebar reads Play, Test a skill, Library,
  Leaderboard, then the visitor's chats. Signing in from `/test` must return there with the draft intact.
- **Ratings.** The leaderboard gets a **Game** tab beside the live blind tests; the two are never mixed. It uses the
  existing score and 95% range (a tie is half a win), needs 20 votes, and says how many prompts the votes come from,
  because many votes on one prompt say little about a skill in general.

## Fair rounds

- The prompt is written **before** anyone sees an answer, from what the skill says it is for, and reads like a real
  request.
- Both sides get the same agent, model, sandbox and prompt. The skill side also gets the skill, the command that starts
  it, and the existing short note telling the agent not to mention it. That note is accepted as part of using the skill
  blind.
- A round is thrown out only for a technical reason, whichever side it hits: a crash, an empty answer, the skill not
  loading, a file that doesn't open, or a giveaway (the skill's name, or a line such as "following the guidelines").
  Then both sides run again.
- If either side only asks a question back, the prompt is made clearer and both sides run again.
- A round is **never** dropped because the skill lost or because the answers look alike.
- Every thrown-out run is written down with its reason and cost in `docs/game-rounds.md`. Its chat is hidden with
  `ggskills chat hide`, because a run where one side crashed would otherwise be public and count on the leaderboard.
- A person reads both answers before a round is published, for giveaways and anything unsuitable. An unsuitable answer
  is treated like a technical fault.
- Skills that need tools the sandbox lacks are left out until it has them. Otherwise they lose for the wrong reason.

## The first 10 rounds

All run on Claude Code with Sonnet 5.5, on our own server (not a visitor's computer, which records no cost). Full
prompts are at the end.

| Day | Round | Skill | What players compare | Expected |
|---|---|---|---|---|
| 1 | 1 | caveman | A short technical explanation | Easy |
| 1 | 2 | frontend-design | A pottery studio landing page | Medium |
| 1 | 3 | karpathy-guidelines | A small change to a Python file | Medium |
| 1 | 4 | humanizer | A rewritten product announcement | Medium |
| 1 | 5 | ui-ux-pro-max | A habit tracker screen | Hard |
| 2 | 1 | canvas-design | A jazz night poster | Easy |
| 2 | 2 | systematic-debugging | A bug diagnosis | Medium |
| 2 | 3 | humanizer | A rewritten LinkedIn post | Medium |
| 2 | 4 | vercel-react-best-practices | A slow React component, fixed | Hard |
| 2 | 5 | frontend-design | A page for a night train company | Medium |

Skills come from their original repositories: `anthropics/skills` (frontend-design, canvas-design),
`multica-ai/andrej-karpathy-skills`, `JuliusBrussee/caveman`, `blader/humanizer`,
`nextlevelbuilder/ui-ux-pro-max-skill`, `obra/superpowers` (systematic-debugging) and `vercel-labs/agent-skills`.
Two originals, canvas-design (about 5.6 MB) and ui-ux-pro-max (about 3.9 MB), are over the importer's
2 MB folder limit, so that limit goes up to 8 MB and they are imported first. We don't use third-party copies.

**Left out for now:** Anthropic's pptx and xlsx skills expect `pptxgenjs`, `markitdown` or LibreOffice, and
taste-skill expects real photographs and a browser to check its work. The sandbox has none of these and no internet.
Adding them is a stage 2 decision. `grill-me` and similar skills work by questioning the user, so they don't suit
one-prompt rounds.

## How it works

**A round is a finished blind chat plus its place in the game.** An admin runs the prompt as a normal blind test on
the live site and doesn't vote. Nothing about running agents changes. Preparing the 10 rounds is part of stage 1, and
the product owner checks them before testers get the link.

- **`game_rounds`**: the chat (unique), day number, slot 1–5 (unique within a day), a short title, the clue, and each
  side's main file (may be none). Stage 2 adds the launch date that turns day numbers into dates.
- **`game_answers`**: the round, the player, the preference (skill, baseline or tie), the guess, whether it was right,
  which side was shown as A, whether it was a preview, and times. One row per player and round.
- **The player** is a random id in the existing signed session cookie, with the user id when signed in. Sign-in
  currently clears the session, so the player id must be carried over.
- **Publishing** uses the existing `ggskills` command, next to `chat hide`: `ggskills game add`, `list`, `remove`, `preview-link`
  and `results` (per round: players, guesses right, preferences, and what it cost to run).
  `add` refuses a chat that isn't a finished, unvoted, one-turn blind test, whose skill didn't load, or where
  the skill's name shows, in any spelling, in what players will see.
- **A published chat is locked:** no vote, no follow-up. A vote would make it public and reveal the side. `remove`
  refuses once a non-preview player has answered.
- **The API** has three calls: get a day (titles, prompts, answers, the player's own progress), send the preference
  (returns the skill's name and clue), send the guess (returns the reveal). The day call never includes the skill's
  name, the clue or the skill's side for a round the player hasn't reached. Guessing before giving a preference is
  refused, and repeating a call returns the saved result.
- **Files** load through the existing signed preview links, since a player can't otherwise read an unrevealed chat.
  The file viewers currently build their own chat addresses, so they need to accept a given address.
- **Preview days** are any days not yet released. They open only with the private link, which is signed and expires, so
  testers get the same no-sign-in start as real players. Preview answers never count in ratings. If a test day is
  reused at launch, releasing it deletes its preview answers, so testers can play it again.
- **Live pages** run in the existing locked-down frame, where saving to browser storage throws an error. The frame gets
  an in-memory stand-in, so a working habit tracker doesn't look broken. Submitting a form still does nothing, on both
  sides alike.

Tests cover: nothing leaks before each step, the order of steps, one answer per player, the random sides being
recorded correctly, the lock, what `add` refuses, and that preview answers stay out of ratings.

Anonymous votes can be rigged by clearing cookies. Stage 2 limits answers per network address and stores whether the
player was signed in, so suspicious votes can be found and left out.

## Approaches considered

| | Approach | Trade-off | |
|---|---|---|---|
| A | Inside GG Skills as the front page, rounds prepared ahead | Reuses agent runs, file viewers and scoring; votes feed our ratings. Rounds must be prepared. | **Chosen** by the product owner |
| B | A separate game site | A cleaner start, but rebuilds the viewers and must send votes back | Rejected |
| C | Answers generated while people play | Endless rounds, but minutes of waiting and a cost per play | Rejected |

## Calls made here, open to change

- The name "Spot the Skill".
- No "Both bad" choice, to keep the first question to one quick tap. Live blind tests keep it.
- Days change at 00:00 UTC (5:30 in the morning in India, evening in the US).
- The pass marks for stage 1, and asking testers about "clearly different" and "play again" in conversation, not in
  the game.
- Sonnet 5.5 for every round: the middle of the three Claude models offered. A different model means rerunning all 10.
- Testers use a private link instead of admin accounts, which would also show them the site's spending.
- Stage 1 also records what each round cost to run, so we know the price of 100 before making them.

## Left to the builder

Exact layout and motion within the current Paper look, names of the API calls, and how the pieces are split.

## Prompts and clues for the first 10 rounds

**Day 1, round 1 · caveman.** Clue: "Says it in as few words as possible."

> My Node server crashes on start with "Error: listen EADDRINUSE: address already in use :::3000". What does it mean
> and how do I fix it?

**Day 1, round 2 · frontend-design.** Clue: "Gives each page its own look instead of a template."

> Build a one-page landing page for Kiln & Co, a small pottery studio in Lisbon that runs weekend wheel-throwing
> classes for beginners. Include what a class is like, the price (€45, clay and firing included) and a way to book.
> Put everything in a single index.html with no external files.

**Day 1, round 3 · karpathy-guidelines.** Clue: "Makes small, careful changes and nothing extra."

> This sometimes fails with an OSError when our network drive hiccups. Add a retry, and show me the updated file.
>
> ```python
> import json
>
> def load_data(filepath):
>   with open(filepath, 'r') as f:
>     data = json.load(f)
>   return data
>
> # def old_load_data(filepath):
> #   print("loading")
> #   return []
>
> def count_active(users):
>   n = 0
>   for u in users:
>     if u['active'] == True:
>       n = n + 1
>   return n
> ```

**Day 1, round 4 · humanizer.** Clue: "Makes writing sound like a person wrote it."

> Rewrite this announcement so it's good to send to our customers:
>
> "We're thrilled to announce Shared Folders — a game-changing feature that fundamentally transforms how teams
> collaborate. It's not just storage; it's a seamless, intuitive and powerful hub for your work. Starting Monday,
> every plan gets up to 50 shared folders at no extra cost. Whether you're a scrappy startup or a global enterprise,
> Shared Folders empowers you to unlock your team's full potential. The future of teamwork is here."

**Day 1, round 5 · ui-ux-pro-max.** Clue: "Picks colours, type and layout from a big design rulebook."

> Build the main screen of a habit tracker app for a phone, as a single index.html with no external files. Show
> today's five habits, let me tick them off, and show my streak and this week's progress.

**Day 2, round 1 · canvas-design.** Clue: "Treats a poster as a piece of art."

> Design a poster for "Blue Hour", a jazz night at The Cellar on Friday 12 March, doors at 8 pm. Save it as
> poster.png.

**Day 2, round 2 · systematic-debugging.** Clue: "Finds the cause before touching the code."

> Our users say their cart sometimes has items they never added. Here is the code. What's wrong?
>
> ```python
> def add_item(item, cart=[]):
>     cart.append(item)
>     return cart
>
> def checkout(user, items):
>     cart = None
>     for item in items:
>         cart = add_item(item) if cart is None else add_item(item, cart)
>     return {"user": user, "items": cart}
> ```

**Day 2, round 3 · humanizer.** Clue: "Makes writing sound like a person wrote it."

> Make this LinkedIn post better:
>
> "I failed my first startup. And it was the best thing that ever happened to me. Here's the truth nobody tells you:
> failure isn't the opposite of success — it's the foundation of it. In 2023 we ran out of money after 14 months. We
> had 200 users and no plan. But I learned resilience, focus, and the power of listening. Today I lead a team of 12.
> Your setback is your setup. Agree?"

**Day 2, round 4 · vercel-react-best-practices.** Clue: "Speeds up React using Vercel's own rules."

> This Next.js page feels slow. Make it faster and show me the new version.
>
> ```tsx
> export default async function Dashboard({ userId }: { userId: string }) {
>   const user = await getUser(userId);
>   const orders = await getOrders(userId);
>   const messages = await getMessages(userId);
>   const recommendations = await getRecommendations(userId); // takes about 2 seconds
>
>   return (
>     <main>
>       <Header user={user} unread={messages.filter((m) => !m.read).length} />
>       <Orders orders={orders} />
>       <Recommendations items={recommendations} />
>     </main>
>   );
> }
> ```

**Day 2, round 5 · frontend-design.** Clue: "Gives each page its own look instead of a template."

> Build a one-page website for Nocturne, a new night train from Paris to Vienna. It leaves at 19:40 and arrives at
> 09:15. Show the three cabin types (seat €59, couchette €99, private cabin €189) and a way to check a date. Put
> everything in a single index.html with no external files.
