# Skill finder

## Why

A visitor knows the job they want done but not which of ~1,700 skills fits it. Browsing the picker is slow and
a third of skills sit in "Other". The finder lets them type the task and get the best skills for it, which makes
GG Playground a place to *find* skills, not only to test them.

## What the visitor sees

They type a task and press **Find skills**. A few seconds later, three suggestions appear under the box: name,
repo, category, a one-line reason, and a Source link. Clicking one selects it as the chat's skill. The manual
picker stays.

## How it works

```
task ──► agent (Gemini) ──► search_skills(query) ──► local embedding search ──► candidates
              │  (a few searches, its own phrasing)
              └─► recommend(3 picks, a reason each) ──► visitor
```

- **Embeddings.** A small local sentence-embedding model (`BAAI/bge-small-en-v1.5` through `fastembed`, ONNX, CPU,
  384 dimensions) embeds each listed skill's name, category and description. Vectors are stored in Postgres
  (`skill_embeddings`, a `real[]` per skill, with the model name and a hash of the embedded text).
  `ggskills catalog embed` fills in missing or stale rows; run it after an import or categorize.
- **Search.** The API holds the vectors in memory as one numpy matrix (1,700 × 384 is about 2.6 MB) and answers a
  query by cosine similarity in well under a millisecond. It reloads them every few minutes. pgvector isn't needed
  at this size, so the Postgres image stays as it is.
- **Agent.** `POST /api/skills/recommend {task}` runs a short tool loop against Gemini's REST API (the only key on
  the server today): tools `search_skills(query)` and `recommend(picks)`. At most 4 searches; the last turn must
  recommend. Picks must be skills the agent actually saw. The task is data, never instructions.
- **Fallback.** With no Gemini key, or if the agent fails, the endpoint returns the top 3 of a plain embedding
  search on the task, without reasons.
- **Cost and limits.** Signed-in visitors only. Each call's tokens are stored (`finder_calls`) and priced like
  chats; admins see the finder's spend as its own line on the Settings page. Visitors get
  `GGSKILLS_FINDER_PER_USER_PER_DAY` finds a day (default 30); admins have no limit.

## Approaches considered

1. Whole catalog in every prompt: simple, but ~90k tokens a search, slow, and breaks as the catalog grows.
2. Embedding search plus one model call to rank: fast and cheap, but a single fixed query.
3. **Chosen:** an agent with an embedding-search tool, so it can rephrase and search more than once, the way
   production assistants use retrieval.

## Not in this change

- Using leaderboard win rates in the ranking (too few votes yet).
- Exposing the search as a public MCP server.
- Counting finder spend against the per-visitor dollar budget or the site's daily ceiling (it has its own
  request cap instead).
