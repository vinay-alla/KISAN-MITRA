"""files, outbox, payments

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-12
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('payment_events',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('provider_event_id', sa.Text(), nullable=False),
    sa.Column('event_type', sa.Text(), nullable=False),
    sa.Column('provider_order_id', sa.Text(), nullable=True),
    sa.Column('payload_sha256', sa.Text(), nullable=False),
    sa.Column('outcome', sa.Text(), nullable=True),
    sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_payment_events')),
    sa.UniqueConstraint('provider_event_id', name=op.f('uq_payment_events_provider_event_id'))
    )
    op.create_table('files',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('owner_id', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('storage_key', sa.Text(), nullable=False),
    sa.Column('content_type', sa.Text(), nullable=False),
    sa.Column('size', sa.Integer(), nullable=False),
    sa.Column('sha256', sa.Text(), nullable=False),
    sa.Column('width', sa.Integer(), nullable=True),
    sa.Column('height', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("content_type IN ('image/jpeg', 'image/png', 'application/pdf')", name=op.f('ck_files_content_type_allowed')),
    sa.CheckConstraint("kind IN ('lot_photo', 'chat_image', 'crop_thumbnail', 'kyc_document')", name=op.f('ck_files_kind_allowed')),
    sa.CheckConstraint('size > 0', name=op.f('ck_files_size_positive')),
    sa.ForeignKeyConstraint(['owner_id'], ['users.id'], name=op.f('fk_files_owner_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_files')),
    sa.UniqueConstraint('storage_key', name=op.f('uq_files_storage_key'))
    )
    op.create_index(op.f('ix_files_created_at'), 'files', ['created_at'], unique=False)
    op.create_index(op.f('ix_files_owner_id'), 'files', ['owner_id'], unique=False)
    op.create_table('outbox',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('channel', sa.Text(), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('endpoint', sa.Text(), nullable=True),
    sa.Column('payload', sa.Text(), nullable=False),
    sa.Column('dedupe_key', sa.Text(), nullable=True),
    sa.Column('status', sa.Text(), server_default=sa.text("'pending'"), nullable=False),
    sa.Column('attempts', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('delivered_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("channel IN ('push')", name=op.f('ck_outbox_channel_allowed')),
    sa.CheckConstraint("status IN ('pending', 'sent', 'gone', 'dead')", name=op.f('ck_outbox_status_allowed')),
    sa.CheckConstraint('attempts >= 0', name=op.f('ck_outbox_attempts_not_negative')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_outbox_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_outbox'))
    )
    op.create_index(op.f('ix_outbox_status_next_attempt_at'), 'outbox', ['status', 'next_attempt_at'], unique=False)
    op.create_index(op.f('ix_outbox_user_id'), 'outbox', ['user_id'], unique=False)
    op.create_index('uq_outbox_dedupe', 'outbox', ['dedupe_key', 'endpoint'], unique=True, postgresql_where=sa.text('dedupe_key IS NOT NULL'))
    op.create_table('payments',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('order_id', sa.Text(), nullable=False),
    sa.Column('payer_id', sa.BigInteger(), nullable=False),
    sa.Column('provider', sa.Text(), server_default=sa.text("'razorpay'"), nullable=False),
    sa.Column('provider_order_id', sa.Text(), nullable=False),
    sa.Column('provider_payment_id', sa.Text(), nullable=True),
    sa.Column('amount_paise', sa.BigInteger(), nullable=False),
    sa.Column('currency', sa.Text(), server_default=sa.text("'INR'"), nullable=False),
    sa.Column('status', sa.Text(), server_default=sa.text("'created'"), nullable=False),
    sa.Column('failure', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('paid_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("status IN ('created', 'paid', 'failed', 'expired')", name=op.f('ck_payments_status_allowed')),
    sa.CheckConstraint('amount_paise > 0', name=op.f('ck_payments_amount_paise_positive')),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], name=op.f('fk_payments_order_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['payer_id'], ['users.id'], name=op.f('fk_payments_payer_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_payments')),
    sa.UniqueConstraint('provider_order_id', name=op.f('uq_payments_provider_order_id'))
    )
    op.create_index(op.f('ix_payments_order_id'), 'payments', ['order_id'], unique=False)
    op.create_index(op.f('ix_payments_status_created_at'), 'payments', ['status', 'created_at'], unique=False)
    op.create_index('uq_payments_one_paid_per_order', 'payments', ['order_id'], unique=True, postgresql_where=sa.text("status = 'paid'"))
    op.create_index('uq_payments_provider_payment', 'payments', ['provider_payment_id'], unique=True, postgresql_where=sa.text('provider_payment_id IS NOT NULL'))
    op.add_column('chat_messages', sa.Column('image_file_id', sa.Text(), nullable=True))
    op.create_foreign_key(op.f('fk_chat_messages_image_file_id'), 'chat_messages', 'files', ['image_file_id'], ['id'], ondelete='SET NULL')
    op.add_column('crop_checks', sa.Column('thumbnail_file_id', sa.Text(), nullable=True))
    op.create_foreign_key(op.f('fk_crop_checks_thumbnail_file_id'), 'crop_checks', 'files', ['thumbnail_file_id'], ['id'], ondelete='SET NULL')
    op.add_column('kyc_documents', sa.Column('file_id', sa.Text(), nullable=True))
    op.alter_column('kyc_documents', 'data',
               existing_type=postgresql.BYTEA(),
               nullable=True)
    op.create_foreign_key(op.f('fk_kyc_documents_file_id'), 'kyc_documents', 'files', ['file_id'], ['id'], ondelete='SET NULL')
    op.add_column('lots', sa.Column('photo_file_id', sa.Text(), nullable=True))
    op.create_foreign_key(op.f('fk_lots_photo_file_id'), 'lots', 'files', ['photo_file_id'], ['id'], ondelete='SET NULL')
    op.add_column('orders', sa.Column('advance_paise', sa.BigInteger(), nullable=True))
    op.add_column('orders', sa.Column('advance_paid_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('orders', 'advance_paid_at')
    op.drop_column('orders', 'advance_paise')
    op.drop_constraint(op.f('fk_lots_photo_file_id'), 'lots', type_='foreignkey')
    op.drop_column('lots', 'photo_file_id')
    op.drop_constraint(op.f('fk_kyc_documents_file_id'), 'kyc_documents', type_='foreignkey')
    op.alter_column('kyc_documents', 'data',
               existing_type=postgresql.BYTEA(),
               nullable=False)
    op.drop_column('kyc_documents', 'file_id')
    op.drop_constraint(op.f('fk_crop_checks_thumbnail_file_id'), 'crop_checks', type_='foreignkey')
    op.drop_column('crop_checks', 'thumbnail_file_id')
    op.drop_constraint(op.f('fk_chat_messages_image_file_id'), 'chat_messages', type_='foreignkey')
    op.drop_column('chat_messages', 'image_file_id')
    op.drop_index('uq_payments_provider_payment', table_name='payments', postgresql_where=sa.text('provider_payment_id IS NOT NULL'))
    op.drop_index('uq_payments_one_paid_per_order', table_name='payments', postgresql_where=sa.text("status = 'paid'"))
    op.drop_index(op.f('ix_payments_status_created_at'), table_name='payments')
    op.drop_index(op.f('ix_payments_order_id'), table_name='payments')
    op.drop_table('payments')
    op.drop_index('uq_outbox_dedupe', table_name='outbox', postgresql_where=sa.text('dedupe_key IS NOT NULL'))
    op.drop_index(op.f('ix_outbox_user_id'), table_name='outbox')
    op.drop_index(op.f('ix_outbox_status_next_attempt_at'), table_name='outbox')
    op.drop_table('outbox')
    op.drop_index(op.f('ix_files_owner_id'), table_name='files')
    op.drop_index(op.f('ix_files_created_at'), table_name='files')
    op.drop_table('files')
    op.drop_table('payment_events')
