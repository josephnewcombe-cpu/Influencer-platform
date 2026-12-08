"""progress of the first read after connecting

Revision ID: e80a4b6c9d21
Revises: d79f3a5b8c10
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'e80a4b6c9d21'
down_revision: Union[str, Sequence[str], None] = 'd79f3a5b8c10'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('ig_account', sa.Column('setup', postgresql.JSONB(), server_default='{}', nullable=False))


def downgrade() -> None:
    op.drop_column('ig_account', 'setup')
