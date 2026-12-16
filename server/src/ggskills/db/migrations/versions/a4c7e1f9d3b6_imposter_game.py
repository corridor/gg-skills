"""Imposter, the daily game: puzzles, players and plays

Revision ID: a4c7e1f9d3b6
Revises: b7d3e5f1a2c4
Create Date: 2026-12-16 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a4c7e1f9d3b6"
down_revision: str | None = "b7d3e5f1a2c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "game_puzzles",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("round", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("category", sa.String(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("source_name", sa.String(), nullable=False),
        sa.Column("source_url", sa.String(), nullable=False),
        sa.Column("humans", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("skill_name", sa.String(), nullable=False),
        sa.Column("skill_url", sa.String(), nullable=False),
        sa.Column("skill_does", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("ai_with_skill", sa.Text(), nullable=False),
        sa.Column("ai_without_skill", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("number", "round"),
        sa.UniqueConstraint("day", "round"),
    )
    op.create_table(
        "game_players",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_table(
        "game_plays",
        sa.Column("puzzle_id", sa.UUID(), sa.ForeignKey("game_puzzles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("player_id", sa.UUID(), sa.ForeignKey("game_players.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("with_skill", sa.Boolean(), nullable=False),
        sa.Column("shown", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "guesses", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("found", sa.Boolean(), nullable=True),
    )
    op.create_index("ix_game_plays_player_id", "game_plays", ["player_id"])


def downgrade() -> None:
    op.drop_table("game_plays")
    op.drop_table("game_players")
    op.drop_table("game_puzzles")
