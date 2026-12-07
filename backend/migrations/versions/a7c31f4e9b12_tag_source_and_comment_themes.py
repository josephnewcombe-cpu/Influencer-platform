"""tag source and comment themes

Revision ID: a7c31f4e9b12
Revises: 90a2b26dbd0d
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

JSONB = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


revision: str = 'a7c31f4e9b12'
down_revision: Union[str, Sequence[str], None] = '90a2b26dbd0d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('tag_set', sa.Column('source', sa.String(length=16), server_default='caption', nullable=False))
    op.create_table('comment_theme',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('creator_id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('label', sa.Text(), nullable=False),
    sa.Column('comment_count', sa.Integer(), nullable=False),
    sa.Column('post_ids', JSONB, nullable=False),
    sa.Column('examples', JSONB, nullable=False),
    sa.Column('idea', sa.Text(), nullable=True),
    sa.Column('seen_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['creator_id'], ['creator.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_comment_theme_creator_id'), 'comment_theme', ['creator_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_comment_theme_creator_id'), table_name='comment_theme')
    op.drop_table('comment_theme')
    op.drop_column('tag_set', 'source')
