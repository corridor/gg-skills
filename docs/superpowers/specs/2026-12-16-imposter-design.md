# Imposter: the daily game that opens GG Skills

Date: 2026-12-16 · Status: live


## Changed on 2026-12-16: five rounds a day

Where this differs from the rest of the document, this is what was built.

- **A day has five rounds**, played in order, each with its own skill and its own category. They run from the shortest to
  the longest read. Each round has its own clock, so reading a result costs no time.
- **Stars**: three for finding the AI first time, then two, one, and none when it gets away; 15 a day. The leaderboard
  puts most stars first, which is the same as fewest tries, then the fastest total time. It lists only finished days.
- **A streak** counts days in a row with all five rounds finished.
- **The look** is white cards on off-white, black type and one yellow, the same in light and dark mode.
- **Skills** now come from across the library, not only writing skills. A round measures one thing only: whether the
  skill makes AI harder to tell from a person. It doesn't measure how good a debugging or testing skill is at its job.

## Why

GG Skills needs ratings, and nobody visits a site to rate things. So the front page becomes a game people play for its
own sake: **five short answers to one question, four by people and one by AI. Find the AI.** It is simple, works on a
phone and takes under a minute.

The AI answer is written with a famous writing skill, or without one. How often players catch each kind tells us
whether the skill works. Players never compare skills or need to know what one is.

Decided by the product owner: the game is the opening page; we choose every puzzle in advance; only famous skills;
it must suit phones; start with writing; topics are technical but short, never whole programs; and launch something
soon to see if people come.

## Goals

- A visitor is playing within seconds, with no sign-in.
- People come back the next day and share their result.
- Every play adds honest evidence about a skill.

**Not now:** designs, code, a ratings page for the game.

**Must not happen:** invented human posts, invented plays, puzzles chosen because of which version fooled us, or the
answer leaking from the page before the player finds it.

## The game

```
 Imposter #12                      0:14

 Asked in 2008:
 "How can I know whether I am a good programmer?"

 ┌──────────────────────────────────┐
 │ Bad programmers always think     │
 │ they are great programmers…      │
 ├──────────────────────────────────┤
 │ If you look at your code from a  │
 │ year ago and think, jeez…        │
 ├──────────────────────────────────┤
 │ (three more)                     │
 └──────────────────────────────────┘
 [        This one is the AI        ]
```

A start screen comes first. The question and the clock both wait for **Play**, so nobody reads ahead.

1. Tap an answer to select it, then press the button. The two steps stop a scroll from counting as a guess.
2. **Wrong:** that answer turns over to show "A person wrote this", and the player tries again with the rest.
3. **Right, or three wrong guesses:** the game ends and everything is revealed.

```
 Found it on try 2 · 0:41
 34% found it on the first try. Pure luck is 20%.

 The AI used humanizer, a skill that makes AI
 writing sound human.  [Source]

 🔥 3 days        [ Share ]
 Next puzzle in 6h 12m
```

- The reveal also credits each human answer: author, link, year and license.
- If this player's AI answer had no skill, it says "This AI had no help from a skill. Some players got one written with
  humanizer."
- The percentage is for the version this player saw, and appears after 20 plays of it.
- **Order** is random per player and stays the same on reload, so "it's the third one" spoils nothing.
- **Timer** is measured by the server from Play to the last guess, so a reload can't reset it.
- **Leaderboard** for the day: fewest tries first, then the fastest time. Only signed-in players are listed, under their
  GitHub name; otherwise clearing the browser and replaying would win it. Anyone else sees where they would rank. A
  second tab lists the longest current streaks.
- **Streak** counts puzzles in a row that the player finished, win or lose. It is kept per browser, and moves to the
  account on sign-in, along with what was played. Where both played a puzzle, the account's play stays.
- **Share** sends the result as text: tries, time, squares, streak and the link. Nothing in it spoils the puzzle.
- **Days** change at 00:00 UTC. With no new puzzle, the latest one stays with "Next puzzle soon". Earlier puzzles can't be
  played yet.
- **On a phone** all five answers are in one list. Longer sets scroll a little; the question and button stay in view.

## The four human answers

They come from the technical sites of **Stack Exchange** (Software Engineering, Server Fault, User Experience, Super
User, Stack Overflow and similar), written in **2018 or earlier**, before AI writing tools were in use. Its license
allows reuse with credit, and every post shows its date. A check of about 800 high-voted questions on 16 December 2026
gave 41 with at least four short enough answers, before a person reads them for quality. Examples:

- How can I know whether I am a good programmer?
- Should curly braces appear on their own line?
- Is 4–5 years the "midlife crisis" for a programming career?
- What is the single most effective thing you did to improve your programming skills?
- A client wants 100% uptime for a web application. What do we say?
- How do you search for backdoors left by the previous IT person?
- What do you call the "Cancel" button when the action is already "cancel"?
- How do you convince people not to share their password?
- What are the Windows A: and B: drives for?
- Should JavaScript comparisons use == or ===?

**Prefer opinions, experience and everyday tech life** over facts: people answer those in their own voice, and anyone
who works near software can play. At most one puzzle in four is about a specific language or tool.

Rules for picking:

- Whole answers of about 12 to 50 words, never shortened or corrected. Typos stay. Only formatting is removed.
- Posted, and last edited, before 2019. No links, pictures, blocks of code, replies to another
  answer, or anything unsafe or unkind. A command or symbol inside a sentence is fine.
- Old references are fine. The AI is told the same question and year, so they give nothing away.

Hacker News, Reddit and similar sites are not used: we found no clear permission to republish their posts.

## The AI answer

Each puzzle has **two** AI answers, from separate fresh runs of Claude Code: one with the skill and one without. Each player is
randomly given one of them. That makes the difference between the two a fair measure of the skill.

The same prompt goes to both sides, changing only the question, forum topic, year and length:

> In 2008, someone asked this on a forum for programmers: "How can I know whether I am a good programmer?"
>
> Write one reply as a regular member of the forum that year. Make it sound like a real person wrote it. Use 25 to 45
> words. Save only the reply in answer.txt.

- The length range matches that puzzle's four human answers. The AI isn't shown those answers: copying their style
  would hide what the skill does.
- The skills are **humanizer** (about 81,000 GitHub stars) and **stop-slop** (about 20,000), seven puzzles each.
- All use Claude Code with Sonnet 5.5. The first 14 pairs were run directly, not through GG Skills' blind test.
- A pair is rerun only for a technical fault: a crash, the skill not loading, a missing file, the wrong length, or text
  that isn't a reply. It is never rerun for being too easy or too hard.
  None of the first 14 was rerun.

## What we learn

The measure is **how often players find the AI on their first guess**. Luck alone gives 20%, so lower is better for
the skill and 20% means it can't be told apart. A skill helps if its answers are found less often than the no-skill
ones.

We say nothing publicly about a skill until each version has 100 first guesses across at least five puzzles. This
measures whether writing feels human, not whether it is useful, and never mixes with the leaderboard.

## Launch

Fourteen puzzles, enough for two weeks, go live on the front page once the product owner has checked the game and the
puzzles locally. Then we share the link and watch:

| Question | Good sign after two weeks |
|---|---|
| Do visitors play? | At least 60% of those who open it make a guess |
| Do they finish? | At least 80% of those who guess |
| Do they come back? | At least 20% play again the next day |
| Is it a fair challenge? | 30–70% find the no-skill AI on the first guess |

If people play but don't return, change the game before making more puzzles. If few arrive, the problem is sharing,
not the game.

## How it works

- **`game_puzzles`**: number and day (both unique), question, year, the four human answers with their credits, the skill,
  and both AI answers.
- **`game_players`** and **`game_plays`**: a browser or a user, and their version, order, guesses and times per puzzle.
- **The player** is a random id in the existing signed cookie. Signing in currently clears that cookie, so the id must
  be carried over.
- **API**: the current game, start, guess, and the leaderboard. Before a play ends, nothing sent marks the AI, names the
  skill or credits a person.
- **Puzzles never go in this repository**, because it is public and they hold the answers. `ggskills game add` reads them
  from a file or standard input; `list`, `remove` and `results` sit beside it.
- **The current start page moves to `/test`**, named "Test a skill". The sidebar reads Play, Leaderboard,
  Test a skill, Library, Skill ratings (the old leaderboard, at `/ratings`). Signing in from `/test` returns there with the draft kept.
- **Cheating**: someone can play once in a private window to learn the answer, then play signed in. Nothing stops that
  yet, and guesses aren't limited per network address.

Tests cover: nothing leaks early, guess order and the three-guess limit, random versions and order staying fixed on
reload, one play per player, streaks, ranking, sign-in carrying plays over, and the move to `/test`.

## Approaches

| Approach | Trade-off | |
|---|---|---|
| Inside GG Skills as the front page | Reuses runs, hosting and the visitor's cookie; players land next to the product | **Chosen** |
| A separate game site | Cleaner, but splits visitors from GG Skills | Rejected |
| Spot the Skill (compare two answers) | Rates more kinds of skill, but is awkward on phones and needs interest in skills | Set aside |

Other "spot the AI" games exist. Ours differs in being one shared puzzle a day, and in measuring skills.

## Calls made here, open to change

- The name Imposter; three guesses; one puzzle a day; 14 puzzles; the good signs above.
- The AI gets the question and year, but not the four human answers.
- Half the players get the no-skill AI answer. Without them we couldn't tell whether the skill did anything.

**Left to the builder:** look and motion within the current Paper style, and exact names.
