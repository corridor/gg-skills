"""chats run on the visitor's own computer (gg-login): billing 'local' and chats.local_run

Revision ID: b7d3e5f1a2c4
Revises: f6c2a8d4e1b7
Create Date: 2026-12-15 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b7d3e5f1a2c4"
down_revision: str | None = "f6c2a8d4e1b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("chats_billing_check", "chats", type_="check")
    op.create_check_constraint("chats_billing_check", "chats", "billing IN ('corridor', 'chatgpt', 'local')")
    op.add_column("chats", sa.Column("local_run", postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column("chats", "local_run")
    op.execute("UPDATE chats SET billing = 'corridor' WHERE billing = 'local'")
    op.drop_constraint("chats_billing_check", "chats", type_="check")
    op.create_check_constraint("chats_billing_check", "chats", "billing IN ('corridor', 'chatgpt')")
