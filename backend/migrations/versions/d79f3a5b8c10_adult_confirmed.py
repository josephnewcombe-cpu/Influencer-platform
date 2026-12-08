"""creators confirm they are 18 or over

Revision ID: d79f3a5b8c10
Revises: c68e2f4a7b09
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd79f3a5b8c10'
down_revision: Union[str, Sequence[str], None] = 'c68e2f4a7b09'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('creator', sa.Column('adult_confirmed_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('creator', 'adult_confirmed_at')
