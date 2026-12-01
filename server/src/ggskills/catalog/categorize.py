import logging
from typing import Literal

import anthropic
from pydantic import BaseModel, ValidationError, field_validator

logger = logging.getLogger(__name__)

CATEGORIES = (
    "Frontend",
    "Design",
    "Testing",
    "Debugging",
    "Code review",
    "Planning",
    "Docs",
    "Data",
    "DevOps",
    "Browser",
    "Media",
    "Meta",
    "Other",
)


class SkillMeta(BaseModel):
    category: Literal[*CATEGORIES]  # ty: ignore[invalid-type-form]
    example_tasks: list[str]

    @field_validator("example_tasks")
    @classmethod
    def _three_reasonable_tasks(cls, tasks: list[str]) -> list[str]:
        if len(tasks) != 3:
            raise ValueError("exactly 3 example tasks are required")
        if any(not 20 <= len(t) <= 200 for t in tasks):
            raise ValueError("each example task must be 20-200 characters")
        return tasks


PROMPT = """You are cataloguing an agent skill for a public playground where visitors pick a skill and type a task.

Skill name: {name}
Skill description: {description}

Choose the single best category, and write exactly 3 example tasks a visitor could type.
Each task must be 20-200 characters, must make sense in an empty workspace with no files or accounts,
and should show off what this skill does."""


async def categorize(client: anthropic.AsyncAnthropic, name: str, description: str) -> SkillMeta | None:
    prompt = PROMPT.format(name=name, description=description)
    try:
        response = await client.messages.parse(
            model="claude-opus-5-5",
            max_tokens=2048,
            messages=[{"role": "user", "content": prompt}],
            output_format=SkillMeta,
        )
    except (anthropic.APIError, ValidationError, ValueError) as exc:
        # ValidationError (a ValueError) covers model output that breaks the SkillMeta constraints
        logger.warning("categorize failed for %s: %s", name, type(exc).__name__)
        return None
    if response.stop_reason == "refusal" or response.parsed_output is None:
        return None
    return response.parsed_output
