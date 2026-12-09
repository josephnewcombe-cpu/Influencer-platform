"""once-a-day and once-a-week jobs: a row per run, so a missed minute never skips one;
and what a creator turned down in "try this today", with her reasons

Revision ID: 4e6a0b2c8d37
Revises: 3d5f9a1b7c26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = '4e6a0b2c8d37'
down_revision: Union[str, Sequence[str], None] = '3d5f9a1b7c26'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'periodic_run',
        sa.Column('name', sa.String(64), nullable=False),
        sa.Column('period', sa.String(16), nullable=False),
        sa.Column('queued_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint('name', 'period'),
    )
    op.add_column('creator', sa.Column('today_feedback', postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column('creator', 'today_feedback')
    op.drop_table('periodic_run')
