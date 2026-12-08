"""the creative read of a creator's recent reels

Revision ID: c68e2f4a7b09
Revises: b57d1e3f6a98
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'c68e2f4a7b09'
down_revision: Union[str, Sequence[str], None] = 'b57d1e3f6a98'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('creator', sa.Column('creative_audit', postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column('creator', 'creative_audit')
