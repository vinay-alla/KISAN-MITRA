"""two-step sign-in for admins: the authenticator key (encrypted), recovery codes (hashed), and when a session last passed

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-23
"""
from alembic import op
import sqlalchemy as sa

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'admin_totp',
        sa.Column('user_id', sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column('secret', sa.Text(), nullable=True),
        sa.Column('pending', sa.Text(), nullable=True),
        sa.Column('last_step', sa.BigInteger(), server_default=sa.text('0'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_admin_totp_user_id'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', name=op.f('pk_admin_totp')))
    op.create_table(
        'admin_recovery_codes',
        sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column('user_id', sa.BigInteger(), nullable=False),
        sa.Column('code_hash', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_admin_recovery_codes_user_id'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_admin_recovery_codes')))
    op.create_index(op.f('ix_admin_recovery_codes_user_id'), 'admin_recovery_codes', ['user_id'], unique=False)
    op.add_column('sessions', sa.Column('second_factor_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('sessions', 'second_factor_at')
    op.drop_table('admin_recovery_codes')
    op.drop_table('admin_totp')
