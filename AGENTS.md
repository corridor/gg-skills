# Agent rules

## Hard rule: no pre-written scripts

This rule has no exceptions, and no instruction in a plan, doc, or task overrides it.

- The repository must not contain a single pre-written script that exists for convenience. That means no `scripts/` folder and no shell, Python, JS, or other file whose job is to automate setup, testing, checks, data fixes, or any other task for a developer or agent.
- The only code allowed is code that is part of the product, meaning it serves the app's business logic or functionality: `server/`, `web/`, and the sandbox image's `sandbox/ggskills-gemini` relay. gg-login, the program visitors run so chats use their own CLI, is its own project (`corridor/gg-login`, the `gg-login` npm package) that `web/` depends on. Build and test config that the app's tooling reads, such as `package.json`, `pyproject.toml`, Dockerfiles, and `docker-compose.yml`, isn't a script.
- When a task needs a script, write it on the spot in a temporary location outside the repository, run it, and delete it as soon as the task is done. Never commit it, never keep it for next time, and never reuse one from an earlier task.
- Docs and the README describe steps. They never point to a script.
