"""Store each skill file's bytes once, keyed by sha256; add version digests, repo stars, and scanned repos."""

import sqlalchemy as sa
from alembic import op

revision = "c8f2d4a6b1e3"
down_revision = "b32c1e0f9a8b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "skill_blobs",
        sa.Column("sha256", sa.String(64), primary_key=True),
        sa.Column("content", sa.LargeBinary(), nullable=False),
    )
    op.execute(
        "INSERT INTO skill_blobs (sha256, content) "
        "SELECT DISTINCT ON (h) h, content FROM (SELECT encode(sha256(content), 'hex') AS h, content FROM skill_files) s"
    )
    op.add_column("skill_files", sa.Column("blob_sha256", sa.String(64), nullable=True))
    op.execute("UPDATE skill_files SET blob_sha256 = encode(sha256(content), 'hex')")
    op.alter_column("skill_files", "blob_sha256", nullable=False)
    op.create_foreign_key(
        "skill_files_blob_sha256_fkey", "skill_files", "skill_blobs", ["blob_sha256"], ["sha256"]
    )
    op.create_index("ix_skill_files_blob_sha256", "skill_files", ["blob_sha256"])
    op.drop_column("skill_files", "content")
    op.add_column("skill_versions", sa.Column("digest", sa.String(), nullable=True))
    op.add_column("skills", sa.Column("stars", sa.Integer(), server_default=sa.text("0"), nullable=False))
    op.create_table(
        "skill_repos",
        sa.Column("repo", sa.String(), primary_key=True),
        sa.Column("pushed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stars", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("skills", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("scanned_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("skill_repos")
    op.drop_column("skills", "stars")
    op.drop_column("skill_versions", "digest")
    op.add_column("skill_files", sa.Column("content", sa.LargeBinary(), nullable=True))
    op.execute("UPDATE skill_files f SET content = b.content FROM skill_blobs b WHERE b.sha256 = f.blob_sha256")
    op.alter_column("skill_files", "content", nullable=False)
    op.drop_index("ix_skill_files_blob_sha256", table_name="skill_files")
    op.drop_constraint("skill_files_blob_sha256_fkey", "skill_files", type_="foreignkey")
    op.drop_column("skill_files", "blob_sha256")
    op.drop_table("skill_blobs")
