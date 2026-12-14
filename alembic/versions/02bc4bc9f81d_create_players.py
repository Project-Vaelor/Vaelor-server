"""create players

Revision ID: 02bc4bc9f81d
Revises:
Create Date: 2026-12-14 22:05:02.754453

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "02bc4bc9f81d"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "Players",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("username", sa.String(length=128), nullable=False),
        sa.Column("password", sa.String(length=256), nullable=False),
        sa.Column("access_level", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_Players_username"), "Players", ["username"], unique=True
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_Players_username"), table_name="Players")
    op.drop_table("Players")
