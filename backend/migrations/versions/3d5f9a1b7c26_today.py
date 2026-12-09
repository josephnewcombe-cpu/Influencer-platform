"""today's one thing to make, stored on the creator

Revision ID: 3d5f9a1b7c26
Revises: 2c4e8f0a3b65
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = '3d5f9a1b7c26'
down_revision: Union[str, Sequence[str], None] = '2c4e8f0a3b65'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('creator', sa.Column('today', postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column('creator', 'today')
