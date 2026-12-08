"""ideas to make next, stored on the creator

Revision ID: 0a2c6d8e1f43
Revises: f91b5c7d0e32
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = '0a2c6d8e1f43'
down_revision: Union[str, Sequence[str], None] = 'f91b5c7d0e32'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('creator', sa.Column('next_reels', postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column('creator', 'next_reels')
