"""split accounts and characters

Revision ID: 7c1d2a9f4b3e
Revises: 02bc4bc9f81d
Create Date: 2026-12-15 21:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7c1d2a9f4b3e"
down_revision: str | Sequence[str] | None = "02bc4bc9f81d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.rename_table("Players", "Accounts")
    op.drop_index(op.f("ix_Players_username"), table_name="Accounts")
    op.create_index(
        op.f("ix_Accounts_username"), "Accounts", ["username"], unique=True
    )

    op.create_table(
        "Characters",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id"], ["Accounts.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_Characters_account_id"),
        "Characters",
        ["account_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_Characters_name"), "Characters", ["name"], unique=True
    )

    op.execute(
        "INSERT INTO Characters (account_id, name, level) "
        "SELECT id, username, 1 FROM Accounts"
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_Characters_name"), table_name="Characters")
    op.drop_index(op.f("ix_Characters_account_id"), table_name="Characters")
    op.drop_table("Characters")

    op.drop_index(op.f("ix_Accounts_username"), table_name="Accounts")
    op.rename_table("Accounts", "Players")
    op.create_index(
        op.f("ix_Players_username"), "Players", ["username"], unique=True
    )
