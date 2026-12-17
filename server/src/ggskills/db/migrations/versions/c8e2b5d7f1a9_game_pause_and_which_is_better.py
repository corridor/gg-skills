"""The daily game: pausing a round, and a second kind of round, "Pick your partner"

Revision ID: c8e2b5d7f1a9
Revises: a4c7e1f9d3b6
Create Date: 2026-12-16 17:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c8e2b5d7f1a9"
down_revision: str | None = "a4c7e1f9d3b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("game_plays", sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("game_puzzles", sa.Column("kind", sa.String(), server_default="imposter", nullable=False))
    # a round of "Pick your partner" has no people in it, so nothing to date or credit
    for column in ("year", "source_name", "source_url"):
        op.alter_column("game_puzzles", column, nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM game_puzzles WHERE kind = 'better'")
    for column in ("year", "source_name", "source_url"):
        op.alter_column("game_puzzles", column, nullable=False)
    op.drop_column("game_puzzles", "kind")
    op.drop_column("game_plays", "paused_at")
