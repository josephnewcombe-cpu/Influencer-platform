"""reels the creator schedules themselves

Revision ID: a46c0d2e5f87
Revises: f35b9c1d4e76
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'a46c0d2e5f87'
down_revision: Union[str, Sequence[str], None] = 'f35b9c1d4e76'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'planned_post',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('creator_id', sa.Uuid(), nullable=False),
        sa.Column('storage_path', sa.Text(), nullable=False),
        sa.Column('caption', sa.Text(), server_default='', nullable=False),
        sa.Column('duration_s', sa.Float(), nullable=True),
        sa.Column('notes', postgresql.JSONB(), nullable=False, server_default='[]'),
        sa.Column('status', sa.String(length=16), server_default='uploading', nullable=False),
        sa.Column('scheduled_for', sa.DateTime(timezone=True), nullable=True),
        sa.Column('container_id', sa.String(length=64), nullable=True),
        sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('post_id', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['creator_id'], ['creator.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['post_id'], ['post.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_planned_post_creator_id', 'planned_post', ['creator_id'])


def downgrade() -> None:
    op.drop_index('ix_planned_post_creator_id', table_name='planned_post')
    op.drop_table('planned_post')
