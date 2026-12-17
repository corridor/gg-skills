"""accounts that sign in with Google or an emailed code, with a name of their own

Revision ID: e5a1d9c3b7f2
Revises: c8e2b5d7f1a9
Create Date: 2026-12-17 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e5a1d9c3b7f2"
down_revision: str | None = "c8e2b5d7f1a9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for column in ("github_id", "login", "github_created_at"):
        op.alter_column("users", column, nullable=True)
    op.add_column("users", sa.Column("google_id", sa.String(), nullable=True))
    op.add_column("users", sa.Column("sign_in_email", sa.String(), nullable=True))
    op.add_column("users", sa.Column("name", sa.String(), nullable=True))
    op.create_unique_constraint("users_google_id_key", "users", ["google_id"])
    op.create_unique_constraint("users_sign_in_email_key", "users", ["sign_in_email"])
    op.create_table(
        "email_codes",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("email", sa.String(), nullable=False),
        sa.Column("digest", sa.String(), nullable=False),
        sa.Column("tries", sa.Integer(), server_default="0", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("email_codes_created_at_idx", "email_codes", ["created_at"])


def downgrade() -> None:
    op.drop_table("email_codes")
    op.execute("DELETE FROM users WHERE github_id IS NULL")
    op.drop_constraint("users_sign_in_email_key", "users")
    op.drop_constraint("users_google_id_key", "users")
    for column in ("name", "sign_in_email", "google_id"):
        op.drop_column("users", column)
    for column in ("github_id", "login", "github_created_at"):
        op.alter_column("users", column, nullable=False)
