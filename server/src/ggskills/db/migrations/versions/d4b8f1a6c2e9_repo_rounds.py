"""repo rounds: problems, working copies, test runs, and chats that work on a round

Revision ID: d4b8f1a6c2e9
Revises: c3a7e5d2b8f4
Create Date: 2026-12-21 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d4b8f1a6c2e9"
down_revision: str | None = "c3a7e5d2b8f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "round_problems",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("slug", sa.String(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("difficulty", sa.String(), nullable=False),
        sa.Column("language", sa.String(), nullable=False),
        sa.Column("tags", JSONB, server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("interview", JSONB, nullable=True),
        sa.Column("source", JSONB, nullable=True),
        sa.Column("stages", JSONB, nullable=False),
        sa.Column("stage_tests", JSONB, nullable=False),
        sa.Column("files", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("difficulty IN ('easy', 'medium', 'hard')", name="round_problems_difficulty_check"),
        sa.CheckConstraint("language IN ('python', 'typescript')", name="round_problems_language_check"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "round_problems_slug_key",
        "round_problems",
        ["slug"],
        unique=True,
        postgresql_where=sa.text("retired_at IS NULL"),
    )
    op.create_table(
        "round_attempts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("slug", sa.String(), nullable=False),
        sa.Column("files", JSONB, nullable=False),
        sa.Column("unlocked", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("solved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "slug"),
    )
    op.create_table(
        "round_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("attempt_id", sa.UUID(), nullable=False),
        sa.Column("problem_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("status", sa.String(), server_default="queued", nullable=False),
        sa.Column("files", JSONB, nullable=False),
        sa.Column("stages_graded", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("results", JSONB, nullable=True),
        sa.Column("output", sa.Text(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("assist", JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('run', 'submit')", name="round_runs_kind_check"),
        sa.CheckConstraint("status IN ('queued', 'running', 'done', 'error')", name="round_runs_status_check"),
        sa.ForeignKeyConstraint(["attempt_id"], ["round_attempts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["problem_id"], ["round_problems.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_round_runs_attempt_id", "round_runs", ["attempt_id"])
    op.create_index("ix_round_runs_problem_id", "round_runs", ["problem_id"])
    op.create_index("ix_round_runs_status_created_at", "round_runs", ["status", "created_at"])

    op.alter_column("chats", "skill_version_id", existing_type=sa.UUID(), nullable=True)
    op.add_column("chats", sa.Column("round_attempt_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "chats_round_attempt_id_fkey", "chats", "round_attempts", ["round_attempt_id"], ["id"], ondelete="SET NULL"
    )
    op.create_index("ix_chats_round_attempt_id", "chats", ["round_attempt_id"])
    op.drop_constraint("chats_mode_check", "chats", type_="check")
    op.create_check_constraint("chats_mode_check", "chats", "mode IN ('test', 'use', 'round')")


def downgrade() -> None:
    op.execute("DELETE FROM chats WHERE mode = 'round'")
    op.drop_constraint("chats_mode_check", "chats", type_="check")
    op.create_check_constraint("chats_mode_check", "chats", "mode IN ('test', 'use')")
    op.drop_index("ix_chats_round_attempt_id", table_name="chats")
    op.drop_constraint("chats_round_attempt_id_fkey", "chats", type_="foreignkey")
    op.drop_column("chats", "round_attempt_id")
    op.alter_column("chats", "skill_version_id", existing_type=sa.UUID(), nullable=False)
    op.drop_index("ix_round_runs_status_created_at", table_name="round_runs")
    op.drop_index("ix_round_runs_problem_id", table_name="round_runs")
    op.drop_index("ix_round_runs_attempt_id", table_name="round_runs")
    op.drop_table("round_runs")
    op.drop_table("round_attempts")
    op.drop_index("round_problems_slug_key", table_name="round_problems")
    op.drop_table("round_problems")
