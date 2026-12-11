"""questions a creator asks about their own reels

Revision ID: 5f7b1c3d9e48
Revises: 4e6a0b2c8d37
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = '5f7b1c3d9e48'
down_revision: Union[str, Sequence[str], None] = '4e6a0b2c8d37'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'question',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('creator_id', sa.Uuid(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('reading', postgresql.JSONB(), nullable=False),
        sa.Column('status', sa.String(length=16), server_default='answered', nullable=False),
        sa.Column('test_id', sa.Uuid(), nullable=True),
        sa.Column('result', postgresql.JSONB(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['creator_id'], ['creator.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['test_id'], ['test.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_question_creator_id', 'question', ['creator_id'])


def downgrade() -> None:
    op.drop_index('ix_question_creator_id', table_name='question')
    op.drop_table('question')
