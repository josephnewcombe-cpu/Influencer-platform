"""an account Meta has blocked API access for

Revision ID: 6b8d2f4a0c53
Revises: 5a7c1e3f9b42
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = '6b8d2f4a0c53'
down_revision: Union[str, Sequence[str], None] = '5a7c1e3f9b42'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('ig_account', sa.Column('blocked_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('ig_account', sa.Column('blocked_until', sa.DateTime(timezone=True), nullable=True))
    op.add_column('ig_account', sa.Column('block', postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column('ig_account', 'block')
    op.drop_column('ig_account', 'blocked_until')
    op.drop_column('ig_account', 'blocked_at')
