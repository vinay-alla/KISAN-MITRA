"""an optional, verified email address for receiving sign-in codes

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

_OLD = "purpose IN ('signup', 'login', 'reset', 'verify')"
_NEW = "purpose IN ('signup', 'login', 'reset', 'verify', 'email', 'email_login')"


def _purposes(rule):
    op.drop_constraint(op.f('ck_otp_codes_purpose_allowed'), 'otp_codes', type_='check')
    op.create_check_constraint(op.f('ck_otp_codes_purpose_allowed'), 'otp_codes', rule)


def upgrade() -> None:
    op.add_column('users', sa.Column('email', sa.Text(), nullable=True))
    op.add_column('users', sa.Column('email_verified_at', sa.DateTime(timezone=True), nullable=True))
    _purposes(_NEW)


def downgrade() -> None:
    op.execute("DELETE FROM otp_codes WHERE purpose IN ('email', 'email_login')")
    _purposes(_OLD)
    op.drop_column('users', 'email_verified_at')
    op.drop_column('users', 'email')
