"""count the votes that were left out for a young account or the skill's owner

Revision ID: f3b7c1e8d5a4
Revises: e5a1d9c3b7f2
Create Date: 2026-12-17 15:30:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "f3b7c1e8d5a4"
down_revision: str | None = "e5a1d9c3b7f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE chats SET counted = true WHERE result_source = 'vote' AND skill_loaded AND NOT counted")


def downgrade() -> None:
    """Which votes had been left out isn't recorded, so they stay counted."""
