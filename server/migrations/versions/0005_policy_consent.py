"""which privacy notice and terms a person accepted

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-12
"""
from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('policy_version', sa.Text(), nullable=True))
    op.add_column('users', sa.Column('policy_accepted_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'policy_accepted_at')
    op.drop_column('users', 'policy_version')
