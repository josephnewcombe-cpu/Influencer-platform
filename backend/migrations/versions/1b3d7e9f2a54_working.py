"""what is working, stored on the creator

Revision ID: 1b3d7e9f2a54
Revises: 0a2c6d8e1f43
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = '1b3d7e9f2a54'
down_revision: Union[str, Sequence[str], None] = '0a2c6d8e1f43'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('creator', sa.Column('working', postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column('creator', 'working')
