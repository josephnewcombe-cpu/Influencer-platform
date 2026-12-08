"""creators confirm they are 18 or over

Revision ID: a46c0d2e5f87
Revises: f35b9c1d4e76
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a46c0d2e5f87'
down_revision: Union[str, Sequence[str], None] = 'f35b9c1d4e76'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('creator', sa.Column('adult_confirmed_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('creator', 'adult_confirmed_at')
