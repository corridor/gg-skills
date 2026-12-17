"""keep the daily game's whole history: every step of a play, retired days, and the prompts

Revision ID: b9d4f2a6c1e8
Revises: f3b7c1e8d5a4
Create Date: 2026-12-17 17:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b9d4f2a6c1e8"
down_revision: str | None = "f3b7c1e8d5a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("game_puzzles", sa.Column("prompt", sa.Text(), nullable=True))
    op.add_column("game_puzzles", sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True))
    op.drop_constraint("game_puzzles_day_round_key", "game_puzzles")
    op.create_index(
        "game_puzzles_day_round_key",
        "game_puzzles",
        ["day", "round"],
        unique=True,
        postgresql_where=sa.text("retired_at IS NULL"),
    )
    op.add_column("game_players", sa.Column("joined_to", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "game_players_joined_to_fkey", "game_players", "game_players", ["joined_to"], ["id"], ondelete="CASCADE"
    )
    # a question that was played can't be deleted
    op.drop_constraint("game_plays_puzzle_id_fkey", "game_plays")
    op.create_foreign_key("game_plays_puzzle_id_fkey", "game_plays", "game_puzzles", ["puzzle_id"], ["id"])
    op.create_table(
        "game_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("puzzle_id", sa.UUID(), nullable=False),
        sa.Column("player_id", sa.UUID(), nullable=False),
        sa.Column("event", sa.String(), nullable=False),
        sa.Column("answer", sa.Integer(), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["puzzle_id", "player_id"],
            ["game_plays.puzzle_id", "game_plays.player_id"],
            onupdate="CASCADE",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_game_events_play", "game_events", ["puzzle_id", "player_id"])


def downgrade() -> None:
    """Fails while a retired day shares its date with another, rather than dropping one of them."""
    op.drop_index("game_puzzles_day_round_key", "game_puzzles")
    op.create_unique_constraint("game_puzzles_day_round_key", "game_puzzles", ["day", "round"])
    op.drop_table("game_events")
    op.drop_constraint("game_plays_puzzle_id_fkey", "game_plays")
    op.create_foreign_key(
        "game_plays_puzzle_id_fkey", "game_plays", "game_puzzles", ["puzzle_id"], ["id"], ondelete="CASCADE"
    )
    op.drop_constraint("game_players_joined_to_fkey", "game_players")
    op.drop_column("game_players", "joined_to")
    op.drop_column("game_puzzles", "retired_at")
    op.drop_column("game_puzzles", "prompt")
