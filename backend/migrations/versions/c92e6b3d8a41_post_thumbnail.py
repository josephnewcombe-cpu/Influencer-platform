"""post thumbnail

Revision ID: c92e6b3d8a41
Revises: b81d5a2c7f30
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c92e6b3d8a41'
down_revision: Union[str, Sequence[str], None] = 'b81d5a2c7f30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('post', sa.Column('thumbnail_url', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('post', 'thumbnail_url')
