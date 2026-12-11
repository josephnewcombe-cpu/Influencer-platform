"""when the follower total was last read from Instagram

Revision ID: 5a7c1e3f9b42
Revises: 4e6a0b2c8d37
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '5a7c1e3f9b42'
down_revision: Union[str, Sequence[str], None] = '4e6a0b2c8d37'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('ig_account', sa.Column('followers_read_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('ig_account', 'followers_read_at')
