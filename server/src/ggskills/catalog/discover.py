"""Find every GitHub repo that holds agent skills."""

import logging
from collections.abc import AsyncIterator

import httpx

from ggskills.catalog.github import GitHub

log = logging.getLogger(__name__)

CODE_QUERIES = ("filename:SKILL.md",)
REPO_QUERIES = (
    "topic:claude-skills",
    "topic:agent-skills",
    "topic:claude-code-skills",
    "topic:anthropic-skills",
    "topic:codex-skills",
    "topic:ai-agent-skills",
    "topic:skills-md",
    "agent skills in:name,description",
    "claude skills in:name,description",
)


async def discover_repos(gh: GitHub) -> AsyncIterator[str]:
    """Each repo once, as it is found: code search for SKILL.md files first, then repo searches."""
    seen: set[str] = set()

    async def each(source: AsyncIterator[str], label: str) -> AsyncIterator[str]:
        try:
            async for repo in source:
                key = repo.lower()
                if key not in seen:
                    seen.add(key)
                    yield repo
        except httpx.HTTPError as exc:
            log.warning("search %r stopped early: %s", label, exc)

    for q in CODE_QUERIES:
        async for repo in each(gh.search_repos_with_code(q), q):
            yield repo
    for q in REPO_QUERIES:
        async for repo in each(gh.search_repos(q), q):
            yield repo
