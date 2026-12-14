"""chats.mode: a blind test of the skill, or just using it

Revision ID: f6c2a8d4e1b7
Revises: e9a3c5b7d1f2
Create Date: 2026-12-14 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f6c2a8d4e1b7"
down_revision: str | None = "e9a3c5b7d1f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("chats", sa.Column("mode", sa.String(), server_default="test", nullable=False))
    op.create_check_constraint("chats_mode_check", "chats", "mode IN ('test', 'use')")


def downgrade() -> None:
    op.drop_constraint("chats_mode_check", "chats", type_="check")
    op.drop_column("chats", "mode")
