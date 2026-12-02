"""Record when a CLI supplied its installed skill instructions to the model."""

import sqlalchemy as sa
from alembic import op

revision = "b32c1e0f9a8b"
down_revision = "a21b0c9d8e7f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("gateway_tokens", sa.Column("skill_loaded", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column("gateway_tokens", "skill_loaded")
