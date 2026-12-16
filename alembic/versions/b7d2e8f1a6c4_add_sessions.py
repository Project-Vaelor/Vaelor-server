"""add sessions

Revision ID: b7d2e8f1a6c4
Revises: a3b9c1d2e4f5
Create Date: 2026-12-16 20:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7d2e8f1a6c4"
down_revision: str | Sequence[str] | None = "a3b9c1d2e4f5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "Sessions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["account_id"], ["Accounts.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_Sessions_account_id"), "Sessions", ["account_id"], unique=False
    )
    op.create_index(
        op.f("ix_Sessions_token_hash"), "Sessions", ["token_hash"], unique=True
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_Sessions_token_hash"), table_name="Sessions")
    op.drop_index(op.f("ix_Sessions_account_id"), table_name="Sessions")
    op.drop_table("Sessions")
