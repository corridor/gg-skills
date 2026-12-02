"""Remember whether a visitor dismissed the ChatGPT plan welcome."""

import sqlalchemy as sa
from alembic import op

revision = "a21b0c9d8e7f"
down_revision = "f1a7c3e9b5d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("chatgpt_welcome_seen", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column("users", "chatgpt_welcome_seen")
