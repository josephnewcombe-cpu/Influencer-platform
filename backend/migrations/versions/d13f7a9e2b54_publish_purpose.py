"""publish attempt purpose

Revision ID: d13f7a9e2b54
Revises: c92e6b3d8a41
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd13f7a9e2b54'
down_revision: Union[str, Sequence[str], None] = 'c92e6b3d8a41'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('publish_attempt', sa.Column('purpose', sa.String(length=16), server_default='test', nullable=False))


def downgrade() -> None:
    op.drop_column('publish_attempt', 'purpose')
