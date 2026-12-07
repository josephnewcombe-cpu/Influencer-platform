"""follower days

Revision ID: b81d5a2c7f30
Revises: a7c31f4e9b12
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b81d5a2c7f30'
down_revision: Union[str, Sequence[str], None] = 'a7c31f4e9b12'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('follower_day',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('ig_account_id', sa.Uuid(), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('followers', sa.Integer(), nullable=True),
    sa.Column('gained', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['ig_account_id'], ['ig_account.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('ig_account_id', 'day', name='uq_follower_day')
    )


def downgrade() -> None:
    op.drop_table('follower_day')
