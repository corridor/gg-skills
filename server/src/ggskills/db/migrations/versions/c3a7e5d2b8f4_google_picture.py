"""the picture of someone who signs in with Google

Revision ID: c3a7e5d2b8f4
Revises: b9d4f2a6c1e8
Create Date: 2026-12-17 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3a7e5d2b8f4"
down_revision: str | None = "b9d4f2a6c1e8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("picture", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "picture")
