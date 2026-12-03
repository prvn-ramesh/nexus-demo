"""Add SOP Maker-Checker and scoped Learning columns.

Revision ID: 002_sop_maker_checker_and_learning
Revises: 001_nexus_core
Create Date: 2026-12-03 05:30:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "002_sop_maker_checker_and_learning"
down_revision: str | Sequence[str] | None = "001_nexus_core"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "nexus_core"


def upgrade() -> None:
    op.add_column(
        "nexus_sops",
        sa.Column("status", sa.String(length=32), nullable=False, server_default="DRAFT"),
        schema=SCHEMA,
    )
    op.add_column(
        "nexus_sops",
        sa.Column("author_id", sa.String(length=120), nullable=False, server_default=""),
        schema=SCHEMA,
    )
    op.add_column(
        "nexus_sops",
        sa.Column("reviewer_id", sa.String(length=120), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "nexus_sops",
        sa.Column("review_comment", sa.Text(), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "nexus_sops",
        sa.Column("fixture_passed", sa.Boolean(), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "nexus_sops",
        sa.Column(
            "fixture_results",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_sops_status",
        "nexus_sops",
        ["status"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_sops_author_id",
        "nexus_sops",
        ["author_id"],
        schema=SCHEMA,
    )

    op.add_column(
        "nexus_learnings",
        sa.Column("scope", sa.String(length=16), nullable=False, server_default="PERSONAL"),
        schema=SCHEMA,
    )
    op.add_column(
        "nexus_learnings",
        sa.Column("user_id", sa.String(length=120), nullable=False, server_default=""),
        schema=SCHEMA,
    )
    op.add_column(
        "nexus_learnings",
        sa.Column("status", sa.String(length=32), nullable=False, server_default="PRIVATE"),
        schema=SCHEMA,
    )
    op.add_column(
        "nexus_learnings",
        sa.Column("reviewer_id", sa.String(length=120), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "nexus_learnings",
        sa.Column("review_comment", sa.Text(), nullable=True),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_learnings_scope",
        "nexus_learnings",
        ["scope"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_learnings_user_id",
        "nexus_learnings",
        ["user_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_learnings_status",
        "nexus_learnings",
        ["status"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_index("ix_nexus_core_nexus_learnings_status", table_name="nexus_learnings", schema=SCHEMA)
    op.drop_index(
        "ix_nexus_core_nexus_learnings_user_id", table_name="nexus_learnings", schema=SCHEMA
    )
    op.drop_index("ix_nexus_core_nexus_learnings_scope", table_name="nexus_learnings", schema=SCHEMA)
    op.drop_column("nexus_learnings", "review_comment", schema=SCHEMA)
    op.drop_column("nexus_learnings", "reviewer_id", schema=SCHEMA)
    op.drop_column("nexus_learnings", "status", schema=SCHEMA)
    op.drop_column("nexus_learnings", "user_id", schema=SCHEMA)
    op.drop_column("nexus_learnings", "scope", schema=SCHEMA)

    op.drop_index("ix_nexus_core_nexus_sops_author_id", table_name="nexus_sops", schema=SCHEMA)
    op.drop_index("ix_nexus_core_nexus_sops_status", table_name="nexus_sops", schema=SCHEMA)
    op.drop_column("nexus_sops", "fixture_results", schema=SCHEMA)
    op.drop_column("nexus_sops", "fixture_passed", schema=SCHEMA)
    op.drop_column("nexus_sops", "review_comment", schema=SCHEMA)
    op.drop_column("nexus_sops", "reviewer_id", schema=SCHEMA)
    op.drop_column("nexus_sops", "author_id", schema=SCHEMA)
    op.drop_column("nexus_sops", "status", schema=SCHEMA)
