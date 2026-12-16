"""initial schema: the 41 tables of server/schema.py

Revision ID: 0001
Revises: 
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa


revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('admin_audit',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('admin_id', sa.BigInteger(), nullable=True),
    sa.Column('admin_name', sa.Text(), nullable=False),
    sa.Column('action', sa.Text(), nullable=False),
    sa.Column('method', sa.Text(), nullable=False),
    sa.Column('path', sa.Text(), nullable=False),
    sa.Column('entity', sa.Text(), nullable=True),
    sa.Column('entity_id', sa.Text(), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('outcome', sa.Text(), nullable=False),
    sa.Column('ip', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_admin_audit'))
    )
    op.create_index(op.f('ix_admin_audit_at'), 'admin_audit', ['at'], unique=False)
    op.create_table('audit_log',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=True),
    sa.Column('action', sa.Text(), nullable=False),
    sa.Column('entity', sa.Text(), nullable=True),
    sa.Column('entity_id', sa.Text(), nullable=True),
    sa.Column('ip', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_audit_log'))
    )
    op.create_index(op.f('ix_audit_log_user_id_at'), 'audit_log', ['user_id', 'at'], unique=False)
    op.create_table('mandi_prices',
    sa.Column('crop', sa.Text(), nullable=False),
    sa.Column('mandi_key', sa.Text(), nullable=False),
    sa.Column('mandi', sa.Text(), nullable=False),
    sa.Column('state', sa.Text(), server_default=sa.text("''"), nullable=False),
    sa.Column('price_date', sa.Date(), nullable=False),
    sa.Column('price', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=False),
    sa.Column('source', sa.Text(), nullable=False),
    sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint('price > 0', name=op.f('ck_mandi_prices_price_positive')),
    sa.PrimaryKeyConstraint('crop', 'mandi_key', 'price_date', name=op.f('pk_mandi_prices'))
    )
    op.create_index(op.f('ix_mandi_prices_crop_price_date'), 'mandi_prices', ['crop', 'price_date'], unique=False)
    op.create_index(op.f('ix_mandi_prices_mandi_key'), 'mandi_prices', ['mandi_key'], unique=False)
    op.create_table('meta',
    sa.Column('key', sa.Text(), nullable=False),
    sa.Column('value', sa.Text(), nullable=False),
    sa.PrimaryKeyConstraint('key', name=op.f('pk_meta'))
    )
    op.create_table('pools',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('crop', sa.Text(), nullable=False),
    sa.Column('grade', sa.Text(), nullable=False),
    sa.Column('buyer_ref', sa.Text(), nullable=True),
    sa.Column('buyer', sa.Text(), nullable=False),
    sa.Column('base_price', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=False),
    sa.Column('target_qty', sa.Numeric(precision=12, scale=3, asdecimal=False), nullable=False),
    sa.Column('base_pooled_qty', sa.Numeric(precision=12, scale=3, asdecimal=False), nullable=False),
    sa.Column('closes', sa.Text(), nullable=False),
    sa.Column('tiers_json', sa.Text(), nullable=False),
    sa.CheckConstraint('base_pooled_qty >= 0', name=op.f('ck_pools_base_pooled_qty_not_negative')),
    sa.CheckConstraint('base_price > 0', name=op.f('ck_pools_base_price_positive')),
    sa.CheckConstraint('target_qty > 0', name=op.f('ck_pools_target_qty_positive')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_pools'))
    )
    op.create_table('shared_trips',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('route', sa.Text(), nullable=False),
    sa.Column('when_text', sa.Text(), nullable=False),
    sa.Column('provider_id', sa.Text(), nullable=True),
    sa.Column('vehicle', sa.Text(), nullable=False),
    sa.Column('capacity_qtl', sa.Numeric(precision=12, scale=3, asdecimal=False), nullable=False),
    sa.Column('base_booked_qtl', sa.Numeric(precision=12, scale=3, asdecimal=False), nullable=False),
    sa.Column('distance_km', sa.Double(), nullable=False),
    sa.Column('rate_per_km', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=False),
    sa.Column('solo_vehicle', sa.Text(), nullable=False),
    sa.Column('solo_rate_per_km', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=False),
    sa.Column('solo_capacity_qtl', sa.Numeric(precision=12, scale=3, asdecimal=False), nullable=False),
    sa.CheckConstraint('base_booked_qtl >= 0', name=op.f('ck_shared_trips_base_booked_qtl_not_negative')),
    sa.CheckConstraint('capacity_qtl > 0', name=op.f('ck_shared_trips_capacity_qtl_positive')),
    sa.CheckConstraint('distance_km >= 0', name=op.f('ck_shared_trips_distance_km_not_negative')),
    sa.CheckConstraint('rate_per_km >= 0', name=op.f('ck_shared_trips_rate_per_km_not_negative')),
    sa.CheckConstraint('solo_capacity_qtl > 0', name=op.f('ck_shared_trips_solo_capacity_qtl_positive')),
    sa.CheckConstraint('solo_rate_per_km >= 0', name=op.f('ck_shared_trips_solo_rate_per_km_not_negative')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_shared_trips'))
    )
    op.create_table('users',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('phone', sa.Text(), nullable=False),
    sa.Column('phone_display', sa.Text(), nullable=False),
    sa.Column('role', sa.Text(), nullable=False),
    sa.Column('full_name', sa.Text(), nullable=False),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('password_hash', sa.Text(), nullable=False),
    sa.Column('location', sa.Text(), server_default=sa.text("''"), nullable=False),
    sa.Column('company', sa.Text(), nullable=True),
    sa.Column('fpo', sa.Text(), nullable=True),
    sa.Column('language', sa.Text(), server_default=sa.text("'English'"), nullable=False),
    sa.Column('profile_json', sa.Text(), server_default=sa.text("'{}'"), nullable=False),
    sa.Column('is_demo', sa.SmallInteger(), server_default=sa.text('0'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_login_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("language IN ('English', 'हिंदी', 'বাংলা', 'मराठी', 'తెలుగు', 'தமிழ்')", name=op.f('ck_users_language_allowed')),
    sa.CheckConstraint("role IN ('farmer', 'buyer', 'fpo_operator')", name=op.f('ck_users_role_allowed')),
    sa.CheckConstraint('is_demo IN (0, 1)', name=op.f('ck_users_is_demo_flag')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
    sa.UniqueConstraint('phone', name=op.f('uq_users_phone'))
    )
    op.create_table('admins',
    sa.Column('user_id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('granted_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_admins_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id', name=op.f('pk_admins'))
    )
    op.create_table('alert_events',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('alert_id', sa.BigInteger(), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('crop', sa.Text(), nullable=False),
    sa.Column('mandi', sa.Text(), nullable=False),
    sa.Column('price', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=False),
    sa.Column('price_date', sa.Date(), nullable=False),
    sa.Column('target_price', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=True),
    sa.Column('rise_pct', sa.Double(), nullable=True),
    sa.Column('dedupe_key', sa.Text(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("kind IN ('price_reached', 'forecast_target', 'forecast_rise')", name=op.f('ck_alert_events_kind_allowed')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_alert_events_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_alert_events')),
    sa.UniqueConstraint('alert_id', 'kind', 'dedupe_key', name=op.f('uq_alert_events_alert_id_kind_dedupe_key'))
    )
    op.create_index(op.f('ix_alert_events_user_id'), 'alert_events', ['user_id'], unique=False)
    op.create_table('bookings',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('type', sa.Text(), nullable=False),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('ref_id', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("type IN ('transport', 'storage')", name=op.f('ck_bookings_type_allowed')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_bookings_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_bookings')),
    sa.UniqueConstraint('user_id', 'type', 'name', name=op.f('uq_bookings_user_id_type_name'))
    )
    op.create_table('chat_blocks',
    sa.Column('blocker_id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('blocked_id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['blocked_id'], ['users.id'], name=op.f('fk_chat_blocks_blocked_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['blocker_id'], ['users.id'], name=op.f('fk_chat_blocks_blocker_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('blocker_id', 'blocked_id', name=op.f('pk_chat_blocks'))
    )
    op.create_table('conversations',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('farmer_id', sa.BigInteger(), nullable=False),
    sa.Column('buyer_id', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('ref', sa.Text(), nullable=False),
    sa.Column('crop', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("kind IN ('lot', 'order')", name=op.f('ck_conversations_kind_allowed')),
    sa.ForeignKeyConstraint(['buyer_id'], ['users.id'], name=op.f('fk_conversations_buyer_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['farmer_id'], ['users.id'], name=op.f('fk_conversations_farmer_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_conversations')),
    sa.UniqueConstraint('farmer_id', 'buyer_id', 'kind', 'ref', name=op.f('uq_conversations_farmer_id_buyer_id_kind_ref'))
    )
    op.create_index(op.f('ix_conversations_buyer_id'), 'conversations', ['buyer_id'], unique=False)
    op.create_index(op.f('ix_conversations_last_at'), 'conversations', ['last_at'], unique=False)
    op.create_table('crop_checks',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('crop', sa.Text(), nullable=False),
    sa.Column('source', sa.Text(), nullable=False),
    sa.Column('result_json', sa.Text(), nullable=False),
    sa.Column('thumbnail', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("source IN ('claude', 'demo')", name=op.f('ck_crop_checks_source_allowed')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_crop_checks_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_crop_checks'))
    )
    op.create_index(op.f('ix_crop_checks_user_id'), 'crop_checks', ['user_id'], unique=False)
    op.create_table('demands',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('buyer_id', sa.BigInteger(), nullable=False),
    sa.Column('crop', sa.Text(), nullable=False),
    sa.Column('quantity', sa.Numeric(precision=12, scale=3, asdecimal=False), nullable=False),
    sa.Column('grade', sa.Text(), server_default=sa.text("'Any'"), nullable=False),
    sa.Column('price', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=False),
    sa.Column('needed_by', sa.Date(), nullable=True),
    sa.Column('note', sa.Text(), server_default=sa.text("''"), nullable=False),
    sa.Column('status', sa.Text(), server_default=sa.text("'Open'"), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("grade IN ('Premium Quality', 'Grade A', 'Grade B', 'Any')", name=op.f('ck_demands_grade_allowed')),
    sa.CheckConstraint("status IN ('Open', 'Closed')", name=op.f('ck_demands_status_allowed')),
    sa.CheckConstraint('price > 0', name=op.f('ck_demands_price_positive')),
    sa.CheckConstraint('quantity > 0', name=op.f('ck_demands_quantity_positive')),
    sa.ForeignKeyConstraint(['buyer_id'], ['users.id'], name=op.f('fk_demands_buyer_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_demands'))
    )
    op.create_index(op.f('ix_demands_buyer_id'), 'demands', ['buyer_id'], unique=False)
    op.create_index(op.f('ix_demands_crop_status_created_at'), 'demands', ['crop', 'status', 'created_at'], unique=False)
    op.create_table('feedback',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=True),
    sa.Column('role', sa.Text(), nullable=True),
    sa.Column('rating', sa.SmallInteger(), nullable=False),
    sa.Column('category', sa.Text(), nullable=False),
    sa.Column('message', sa.Text(), nullable=False),
    sa.Column('page', sa.Text(), nullable=True),
    sa.Column('user_agent', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("category IN ('Bug', 'Idea', 'Praise', 'Confusing')", name=op.f('ck_feedback_category_allowed')),
    sa.CheckConstraint('rating BETWEEN 1 AND 5', name=op.f('ck_feedback_rating_range')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_feedback_user_id'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_feedback'))
    )
    op.create_index(op.f('ix_feedback_created_at'), 'feedback', ['created_at'], unique=False)
    op.create_table('fpo_shares',
    sa.Column('farmer_id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('fpo', sa.Text(), nullable=False),
    sa.Column('shared_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['farmer_id'], ['users.id'], name=op.f('fk_fpo_shares_farmer_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('farmer_id', name=op.f('pk_fpo_shares'))
    )
    op.create_index(op.f('ix_fpo_shares_fpo'), 'fpo_shares', ['fpo'], unique=False)
    op.create_table('fpo_verifications',
    sa.Column('user_id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('fpo', sa.Text(), nullable=False),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_fpo_verifications_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id', name=op.f('pk_fpo_verifications'))
    )
    op.create_table('grievances',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('type', sa.Text(), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('ref', sa.Text(), server_default=sa.text("''"), nullable=False),
    sa.Column('status', sa.Text(), server_default=sa.text("'Submitted'"), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("status IN ('Submitted', 'Under Review', 'Resolved')", name=op.f('ck_grievances_status_allowed')),
    sa.CheckConstraint("type IN ('Quality dispute', 'Payment delay', 'Logistics issue', 'Buyer unreachable', 'Other', 'Chat report', 'Contract dispute')", name=op.f('ck_grievances_type_allowed')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_grievances_user_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_grievances'))
    )
    op.create_index(op.f('ix_grievances_user_id'), 'grievances', ['user_id'], unique=False)
    op.create_table('kyc_applications',
    sa.Column('user_id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('pan', sa.Text(), nullable=True),
    sa.Column('gstin', sa.Text(), nullable=True),
    sa.Column('fssai', sa.Text(), nullable=True),
    sa.Column('fpo', sa.Text(), nullable=True),
    sa.Column('registration', sa.Text(), nullable=True),
    sa.Column('status', sa.Text(), nullable=False),
    sa.Column('note', sa.Text(), server_default=sa.text("''"), nullable=False),
    sa.Column('version', sa.Integer(), server_default=sa.text('1'), nullable=False),
    sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('reviewed_by', sa.BigInteger(), nullable=True),
    sa.CheckConstraint("kind IN ('buyer', 'fpo')", name=op.f('ck_kyc_applications_kind_allowed')),
    sa.CheckConstraint("status IN ('pending', 'approved', 'rejected')", name=op.f('ck_kyc_applications_status_allowed')),
    sa.ForeignKeyConstraint(['reviewed_by'], ['users.id'], name=op.f('fk_kyc_applications_reviewed_by'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_kyc_applications_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id', name=op.f('pk_kyc_applications'))
    )
    op.create_index(op.f('ix_kyc_applications_status'), 'kyc_applications', ['status'], unique=False)
    op.create_table('lots',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('crop', sa.Text(), nullable=False),
    sa.Column('quantity', sa.Numeric(precision=12, scale=3, asdecimal=False), nullable=False),
    sa.Column('unit', sa.Text(), server_default=sa.text("'Quintals'"), nullable=False),
    sa.Column('grade', sa.Text(), nullable=False),
    sa.Column('harvest_date', sa.Text(), server_default=sa.text("'Not set'"), nullable=False),
    sa.Column('location', sa.Text(), server_default=sa.text("''"), nullable=False),
    sa.Column('status', sa.Text(), server_default=sa.text("'Recommendation Ready'"), nullable=False),
    sa.Column('asking_price', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=True),
    sa.Column('photo', sa.Text(), nullable=True),
    sa.Column('accepted_option', sa.Text(), nullable=True),
    sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("grade IN ('Premium Quality', 'Grade A', 'Grade B')", name=op.f('ck_lots_grade_allowed')),
    sa.CheckConstraint("status IN ('Recommendation Ready', 'Offer Accepted', 'Pending Pickup', 'Payment Received', 'Sold')", name=op.f('ck_lots_status_allowed')),
    sa.CheckConstraint('asking_price > 0', name=op.f('ck_lots_asking_price_positive')),
    sa.CheckConstraint('quantity > 0', name=op.f('ck_lots_quantity_positive')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_lots_user_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_lots'))
    )
    op.create_index(op.f('ix_lots_status'), 'lots', ['status'], unique=False)
    op.create_index(op.f('ix_lots_user_id'), 'lots', ['user_id'], unique=False)
    op.create_table('notifications',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('title', sa.Text(), nullable=False),
    sa.Column('body', sa.Text(), server_default=sa.text("''"), nullable=False),
    sa.Column('link', sa.Text(), server_default=sa.text("''"), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_notifications_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_notifications'))
    )
    op.create_index(op.f('ix_notifications_user_id_read_at'), 'notifications', ['user_id', 'read_at'], unique=False)
    op.create_table('pool_contributions',
    sa.Column('pool_id', sa.Text(), nullable=False),
    sa.Column('user_id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('qty', sa.Numeric(precision=12, scale=3, asdecimal=False), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint('qty > 0', name=op.f('ck_pool_contributions_qty_positive')),
    sa.ForeignKeyConstraint(['pool_id'], ['pools.id'], name=op.f('fk_pool_contributions_pool_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_pool_contributions_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('pool_id', 'user_id', name=op.f('pk_pool_contributions'))
    )
    op.create_index(op.f('ix_pool_contributions_user_id'), 'pool_contributions', ['user_id'], unique=False)
    op.create_table('price_alerts',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('crop', sa.Text(), nullable=False),
    sa.Column('mandi', sa.Text(), nullable=True),
    sa.Column('mandi_key', sa.Text(), nullable=True),
    sa.Column('radius_km', sa.Double(), nullable=True),
    sa.Column('lat', sa.Double(), nullable=True),
    sa.Column('lon', sa.Double(), nullable=True),
    sa.Column('near', sa.Text(), server_default=sa.text("''"), nullable=False),
    sa.Column('target_price', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=True),
    sa.Column('watch_rise', sa.SmallInteger(), server_default=sa.text('1'), nullable=False),
    sa.Column('armed', sa.SmallInteger(), server_default=sa.text('1'), nullable=False),
    sa.Column('status', sa.Text(), server_default=sa.text("'active'"), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("status IN ('active', 'paused')", name=op.f('ck_price_alerts_status_allowed')),
    sa.CheckConstraint('(mandi_key IS NOT NULL AND radius_km IS NULL) OR (mandi_key IS NULL AND radius_km IS NOT NULL AND lat IS NOT NULL AND lon IS NOT NULL)', name=op.f('ck_price_alerts_market_or_radius')),
    sa.CheckConstraint('armed IN (0, 1)', name=op.f('ck_price_alerts_armed_flag')),
    sa.CheckConstraint('target_price > 0', name=op.f('ck_price_alerts_target_price_positive')),
    sa.CheckConstraint('watch_rise IN (0, 1)', name=op.f('ck_price_alerts_watch_rise_flag')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_price_alerts_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_price_alerts'))
    )
    op.create_index(op.f('ix_price_alerts_user_id'), 'price_alerts', ['user_id'], unique=False)
    op.create_table('price_reports',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('crop', sa.Text(), nullable=False),
    sa.Column('mandi', sa.Text(), nullable=False),
    sa.Column('price', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=False),
    sa.Column('quantity', sa.Numeric(precision=12, scale=3, asdecimal=False), nullable=True),
    sa.Column('report_day', sa.Date(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint('price > 0', name=op.f('ck_price_reports_price_positive')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_price_reports_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_price_reports')),
    sa.UniqueConstraint('user_id', 'crop', 'mandi', 'report_day', name=op.f('uq_price_reports_user_id_crop_mandi_report_day'))
    )
    op.create_index(op.f('ix_price_reports_crop_report_day'), 'price_reports', ['crop', 'report_day'], unique=False)
    op.create_table('push_subscriptions',
    sa.Column('endpoint', sa.Text(), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('p256dh', sa.Text(), nullable=False),
    sa.Column('auth', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_push_subscriptions_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('endpoint', name=op.f('pk_push_subscriptions'))
    )
    op.create_index(op.f('ix_push_subscriptions_user_id'), 'push_subscriptions', ['user_id'], unique=False)
    op.create_table('sessions',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('revoked', sa.SmallInteger(), server_default=sa.text('0'), nullable=False),
    sa.Column('ip', sa.Text(), nullable=True),
    sa.Column('user_agent', sa.Text(), nullable=True),
    sa.CheckConstraint('revoked IN (0, 1)', name=op.f('ck_sessions_revoked_flag')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_sessions_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_sessions'))
    )
    op.create_index(op.f('ix_sessions_expires_at'), 'sessions', ['expires_at'], unique=False)
    op.create_index(op.f('ix_sessions_user_id'), 'sessions', ['user_id'], unique=False)
    op.create_table('suspensions',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('by_admin', sa.BigInteger(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('lifted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('lifted_by', sa.BigInteger(), nullable=True),
    sa.ForeignKeyConstraint(['by_admin'], ['users.id'], name=op.f('fk_suspensions_by_admin'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['lifted_by'], ['users.id'], name=op.f('fk_suspensions_lifted_by'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_suspensions_user_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_suspensions'))
    )
    op.create_index(op.f('ix_suspensions_user_id_lifted_at'), 'suspensions', ['user_id', 'lifted_at'], unique=False)
    op.create_index('uq_suspensions_open_per_user', 'suspensions', ['user_id'], unique=True, postgresql_where=sa.text('lifted_at IS NULL'))
    op.create_table('trip_bookings',
    sa.Column('trip_id', sa.Text(), nullable=False),
    sa.Column('user_id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('qty', sa.Numeric(precision=12, scale=3, asdecimal=False), nullable=False),
    sa.Column('per_qtl', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=False),
    sa.Column('my_cost', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint('qty > 0', name=op.f('ck_trip_bookings_qty_positive')),
    sa.ForeignKeyConstraint(['trip_id'], ['shared_trips.id'], name=op.f('fk_trip_bookings_trip_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_trip_bookings_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('trip_id', 'user_id', name=op.f('pk_trip_bookings'))
    )
    op.create_index(op.f('ix_trip_bookings_user_id'), 'trip_bookings', ['user_id'], unique=False)
    op.create_table('user_activity',
    sa.Column('user_id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_user_activity_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id', 'day', name=op.f('pk_user_activity'))
    )
    op.create_index(op.f('ix_user_activity_day'), 'user_activity', ['day'], unique=False)
    op.create_table('chat_messages',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('conversation_id', sa.BigInteger(), nullable=False),
    sa.Column('sender_id', sa.BigInteger(), nullable=False),
    sa.Column('body', sa.Text(), server_default=sa.text("''"), nullable=False),
    sa.Column('quick', sa.Text(), nullable=True),
    sa.Column('image', sa.Text(), nullable=True),
    sa.Column('client_id', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], name=op.f('fk_chat_messages_conversation_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['sender_id'], ['users.id'], name=op.f('fk_chat_messages_sender_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_chat_messages')),
    sa.UniqueConstraint('sender_id', 'client_id', name=op.f('uq_chat_messages_sender_id_client_id'))
    )
    op.create_index(op.f('ix_chat_messages_conversation_id_id'), 'chat_messages', ['conversation_id', 'id'], unique=False)
    op.create_table('chat_reports',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('conversation_id', sa.BigInteger(), nullable=False),
    sa.Column('reporter_id', sa.BigInteger(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('grievance_id', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('review_action', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], name=op.f('fk_chat_reports_conversation_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['grievance_id'], ['grievances.id'], name=op.f('fk_chat_reports_grievance_id'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['reporter_id'], ['users.id'], name=op.f('fk_chat_reports_reporter_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_chat_reports'))
    )
    op.create_index(op.f('ix_chat_reports_conversation_id'), 'chat_reports', ['conversation_id'], unique=False)
    op.create_index(op.f('ix_chat_reports_grievance_id'), 'chat_reports', ['grievance_id'], unique=False)
    op.create_index('uq_chat_reports_open_per_reporter', 'chat_reports', ['conversation_id', 'reporter_id'], unique=True, postgresql_where=sa.text('reviewed_at IS NULL'))
    op.create_table('demand_responses',
    sa.Column('demand_id', sa.Text(), nullable=False),
    sa.Column('lot_id', sa.Text(), nullable=False),
    sa.Column('farmer_id', sa.BigInteger(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['demand_id'], ['demands.id'], name=op.f('fk_demand_responses_demand_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['farmer_id'], ['users.id'], name=op.f('fk_demand_responses_farmer_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['lot_id'], ['lots.id'], name=op.f('fk_demand_responses_lot_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('demand_id', 'lot_id', name=op.f('pk_demand_responses'))
    )
    op.create_index(op.f('ix_demand_responses_farmer_id'), 'demand_responses', ['farmer_id'], unique=False)
    op.create_table('grievance_events',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('grievance_id', sa.Text(), nullable=False),
    sa.Column('status', sa.Text(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('by_user', sa.BigInteger(), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.CheckConstraint("status IN ('Submitted', 'Under Review', 'Resolved')", name=op.f('ck_grievance_events_status_allowed')),
    sa.ForeignKeyConstraint(['by_user'], ['users.id'], name=op.f('fk_grievance_events_by_user'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['grievance_id'], ['grievances.id'], name=op.f('fk_grievance_events_grievance_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_grievance_events'))
    )
    op.create_index(op.f('ix_grievance_events_grievance_id'), 'grievance_events', ['grievance_id'], unique=False)
    op.create_table('grievance_staff',
    sa.Column('grievance_id', sa.Text(), nullable=False),
    sa.Column('assignee_id', sa.BigInteger(), nullable=True),
    sa.Column('assigned_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('escalated_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('escalation_note', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['assignee_id'], ['users.id'], name=op.f('fk_grievance_staff_assignee_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['grievance_id'], ['grievances.id'], name=op.f('fk_grievance_staff_grievance_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('grievance_id', name=op.f('pk_grievance_staff'))
    )
    op.create_index(op.f('ix_grievance_staff_assignee_id'), 'grievance_staff', ['assignee_id'], unique=False)
    op.create_table('offers',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('lot_id', sa.Text(), nullable=True),
    sa.Column('static_lot_ref', sa.Text(), nullable=True),
    sa.Column('listing_id', sa.Text(), nullable=True),
    sa.Column('buyer_id', sa.BigInteger(), nullable=False),
    sa.Column('farmer_id', sa.BigInteger(), nullable=True),
    sa.Column('buyer_name', sa.Text(), nullable=False),
    sa.Column('buyer_ref', sa.Text(), nullable=True),
    sa.Column('farmer_name', sa.Text(), nullable=False),
    sa.Column('crop', sa.Text(), nullable=False),
    sa.Column('quantity', sa.Numeric(precision=12, scale=3, asdecimal=False), nullable=False),
    sa.Column('unit', sa.Text(), nullable=False),
    sa.Column('price', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=False),
    sa.Column('amount', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=False),
    sa.Column('status', sa.Text(), server_default=sa.text("'Pending'"), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("status IN ('Pending', 'Accepted', 'Declined', 'Withdrawn')", name=op.f('ck_offers_status_allowed')),
    sa.CheckConstraint('amount > 0', name=op.f('ck_offers_amount_positive')),
    sa.CheckConstraint('price > 0', name=op.f('ck_offers_price_positive')),
    sa.CheckConstraint('quantity > 0', name=op.f('ck_offers_quantity_positive')),
    sa.ForeignKeyConstraint(['buyer_id'], ['users.id'], name=op.f('fk_offers_buyer_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['farmer_id'], ['users.id'], name=op.f('fk_offers_farmer_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['lot_id'], ['lots.id'], name=op.f('fk_offers_lot_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_offers'))
    )
    op.create_index(op.f('ix_offers_buyer_id_listing_id_status'), 'offers', ['buyer_id', 'listing_id', 'status'], unique=False)
    op.create_index(op.f('ix_offers_farmer_id'), 'offers', ['farmer_id'], unique=False)
    op.create_index(op.f('ix_offers_lot_id'), 'offers', ['lot_id'], unique=False)
    op.create_index('uq_offers_pending_per_buyer_listing', 'offers', ['buyer_id', 'listing_id'], unique=True, postgresql_where=sa.text("status = 'Pending'"))
    op.create_table('orders',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('lot_id', sa.Text(), nullable=False),
    sa.Column('farmer_id', sa.BigInteger(), nullable=False),
    sa.Column('buyer_id', sa.BigInteger(), nullable=True),
    sa.Column('offer_id', sa.Text(), nullable=True),
    sa.Column('crop', sa.Text(), nullable=False),
    sa.Column('quantity', sa.Numeric(precision=12, scale=3, asdecimal=False), nullable=False),
    sa.Column('unit', sa.Text(), nullable=False),
    sa.Column('buyer_name', sa.Text(), nullable=False),
    sa.Column('rate', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=False),
    sa.Column('amount', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=False),
    sa.Column('stage', sa.SmallInteger(), server_default=sa.text('0'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint('amount >= 0', name=op.f('ck_orders_amount_not_negative')),
    sa.CheckConstraint('quantity > 0', name=op.f('ck_orders_quantity_positive')),
    sa.CheckConstraint('rate >= 0', name=op.f('ck_orders_rate_not_negative')),
    sa.CheckConstraint('stage BETWEEN 0 AND 4', name=op.f('ck_orders_stage_range')),
    sa.ForeignKeyConstraint(['buyer_id'], ['users.id'], name=op.f('fk_orders_buyer_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['farmer_id'], ['users.id'], name=op.f('fk_orders_farmer_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['lot_id'], ['lots.id'], name=op.f('fk_orders_lot_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['offer_id'], ['offers.id'], name=op.f('fk_orders_offer_id'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_orders'))
    )
    op.create_index(op.f('ix_orders_buyer_id'), 'orders', ['buyer_id'], unique=False)
    op.create_index(op.f('ix_orders_farmer_id'), 'orders', ['farmer_id'], unique=False)
    op.create_index(op.f('ix_orders_lot_id'), 'orders', ['lot_id'], unique=False)
    op.create_index('uq_orders_live_per_lot', 'orders', ['lot_id'], unique=True, postgresql_where=sa.text('deleted_at IS NULL'))
    op.create_table('contracts',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('buyer_id', sa.BigInteger(), nullable=False),
    sa.Column('farmer_id', sa.BigInteger(), nullable=False),
    sa.Column('lot_ref', sa.Text(), nullable=True),
    sa.Column('crop', sa.Text(), nullable=False),
    sa.Column('quantity', sa.Numeric(precision=12, scale=3, asdecimal=False), nullable=False),
    sa.Column('grade', sa.Text(), nullable=False),
    sa.Column('price_type', sa.Text(), nullable=False),
    sa.Column('price', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=True),
    sa.Column('formula_mandi', sa.Text(), nullable=True),
    sa.Column('formula_mandi_key', sa.Text(), nullable=True),
    sa.Column('formula_pct', sa.Numeric(precision=6, scale=2, asdecimal=False), nullable=True),
    sa.Column('window_start', sa.Date(), nullable=False),
    sa.Column('window_end', sa.Date(), nullable=False),
    sa.Column('note', sa.Text(), server_default=sa.text("''"), nullable=False),
    sa.Column('status', sa.Text(), nullable=False),
    sa.Column('turn', sa.BigInteger(), nullable=True),
    sa.Column('version', sa.Integer(), server_default=sa.text('1'), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('order_id', sa.Text(), nullable=True),
    sa.Column('provisional', sa.SmallInteger(), server_default=sa.text('0'), nullable=False),
    sa.Column('delivered_on', sa.Date(), nullable=True),
    sa.Column('cancelled_by', sa.BigInteger(), nullable=True),
    sa.Column('defaulted_by', sa.BigInteger(), nullable=True),
    sa.Column('claim_by', sa.BigInteger(), nullable=True),
    sa.Column('claim_reason', sa.Text(), nullable=True),
    sa.Column('claim_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('claim_grievance', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("grade IN ('Premium Quality', 'Grade A', 'Grade B')", name=op.f('ck_contracts_grade_allowed')),
    sa.CheckConstraint("price_type IN ('fixed', 'formula')", name=op.f('ck_contracts_price_type_allowed')),
    sa.CheckConstraint("status IN ('offered', 'countered', 'accepted', 'active', 'declined', 'withdrawn', 'expired', 'completed', 'cancelled', 'defaulted')", name=op.f('ck_contracts_status_allowed')),
    sa.CheckConstraint('price > 0', name=op.f('ck_contracts_price_positive')),
    sa.CheckConstraint('provisional IN (0, 1)', name=op.f('ck_contracts_provisional_flag')),
    sa.CheckConstraint('quantity > 0', name=op.f('ck_contracts_quantity_positive')),
    sa.CheckConstraint('window_start <= window_end', name=op.f('ck_contracts_window_order')),
    sa.ForeignKeyConstraint(['buyer_id'], ['users.id'], name=op.f('fk_contracts_buyer_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['cancelled_by'], ['users.id'], name=op.f('fk_contracts_cancelled_by'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['claim_by'], ['users.id'], name=op.f('fk_contracts_claim_by'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['claim_grievance'], ['grievances.id'], name=op.f('fk_contracts_claim_grievance'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['defaulted_by'], ['users.id'], name=op.f('fk_contracts_defaulted_by'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['farmer_id'], ['users.id'], name=op.f('fk_contracts_farmer_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['lot_ref'], ['lots.id'], name=op.f('fk_contracts_lot_ref'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], name=op.f('fk_contracts_order_id'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['turn'], ['users.id'], name=op.f('fk_contracts_turn'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_contracts'))
    )
    op.create_index(op.f('ix_contracts_buyer_id'), 'contracts', ['buyer_id'], unique=False)
    op.create_index(op.f('ix_contracts_farmer_id'), 'contracts', ['farmer_id'], unique=False)
    op.create_index(op.f('ix_contracts_order_id'), 'contracts', ['order_id'], unique=False)
    op.create_index(op.f('ix_contracts_status_window_start'), 'contracts', ['status', 'window_start'], unique=False)
    op.create_table('order_events',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('order_id', sa.Text(), nullable=False),
    sa.Column('stage', sa.SmallInteger(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=True),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], name=op.f('fk_order_events_order_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_order_events_user_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_order_events'))
    )
    op.create_index(op.f('ix_order_events_order_id'), 'order_events', ['order_id'], unique=False)
    op.create_table('ratings',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('order_id', sa.Text(), nullable=False),
    sa.Column('rater_id', sa.BigInteger(), nullable=False),
    sa.Column('ratee_id', sa.BigInteger(), nullable=False),
    sa.Column('stars', sa.SmallInteger(), nullable=False),
    sa.Column('paid_on_time', sa.SmallInteger(), nullable=True),
    sa.Column('comment', sa.Text(), server_default=sa.text("''"), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint('paid_on_time IN (0, 1)', name=op.f('ck_ratings_paid_on_time_flag')),
    sa.CheckConstraint('rater_id <> ratee_id', name=op.f('ck_ratings_not_self')),
    sa.CheckConstraint('stars BETWEEN 1 AND 5', name=op.f('ck_ratings_stars_range')),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], name=op.f('fk_ratings_order_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['ratee_id'], ['users.id'], name=op.f('fk_ratings_ratee_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['rater_id'], ['users.id'], name=op.f('fk_ratings_rater_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ratings')),
    sa.UniqueConstraint('order_id', 'rater_id', name=op.f('uq_ratings_order_id_rater_id'))
    )
    op.create_index(op.f('ix_ratings_ratee_id'), 'ratings', ['ratee_id'], unique=False)
    op.create_index(op.f('ix_ratings_rater_id'), 'ratings', ['rater_id'], unique=False)
    op.create_table('sale_choices',
    sa.Column('order_id', sa.Text(), nullable=False),
    sa.Column('farmer_id', sa.BigInteger(), nullable=False),
    sa.Column('chosen_net', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=False),
    sa.Column('baseline_net', sa.Numeric(precision=12, scale=2, asdecimal=False), nullable=False),
    sa.Column('baseline_label', sa.Text(), nullable=False),
    sa.Column('quantity', sa.Numeric(precision=12, scale=3, asdecimal=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['farmer_id'], ['users.id'], name=op.f('fk_sale_choices_farmer_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], name=op.f('fk_sale_choices_order_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('order_id', name=op.f('pk_sale_choices'))
    )
    op.create_table('contract_events',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('contract_id', sa.Text(), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=True),
    sa.Column('action', sa.Text(), nullable=False),
    sa.Column('detail', sa.Text(), server_default=sa.text("'{}'"), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['contract_id'], ['contracts.id'], name=op.f('fk_contract_events_contract_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_contract_events_user_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_contract_events'))
    )
    op.create_index(op.f('ix_contract_events_contract_id_id'), 'contract_events', ['contract_id', 'id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_contract_events_contract_id_id'), table_name='contract_events')
    op.drop_table('contract_events')
    op.drop_table('sale_choices')
    op.drop_index(op.f('ix_ratings_rater_id'), table_name='ratings')
    op.drop_index(op.f('ix_ratings_ratee_id'), table_name='ratings')
    op.drop_table('ratings')
    op.drop_index(op.f('ix_order_events_order_id'), table_name='order_events')
    op.drop_table('order_events')
    op.drop_index(op.f('ix_contracts_status_window_start'), table_name='contracts')
    op.drop_index(op.f('ix_contracts_order_id'), table_name='contracts')
    op.drop_index(op.f('ix_contracts_farmer_id'), table_name='contracts')
    op.drop_index(op.f('ix_contracts_buyer_id'), table_name='contracts')
    op.drop_table('contracts')
    op.drop_index('uq_orders_live_per_lot', table_name='orders', postgresql_where=sa.text('deleted_at IS NULL'))
    op.drop_index(op.f('ix_orders_lot_id'), table_name='orders')
    op.drop_index(op.f('ix_orders_farmer_id'), table_name='orders')
    op.drop_index(op.f('ix_orders_buyer_id'), table_name='orders')
    op.drop_table('orders')
    op.drop_index('uq_offers_pending_per_buyer_listing', table_name='offers', postgresql_where=sa.text("status = 'Pending'"))
    op.drop_index(op.f('ix_offers_lot_id'), table_name='offers')
    op.drop_index(op.f('ix_offers_farmer_id'), table_name='offers')
    op.drop_index(op.f('ix_offers_buyer_id_listing_id_status'), table_name='offers')
    op.drop_table('offers')
    op.drop_index(op.f('ix_grievance_staff_assignee_id'), table_name='grievance_staff')
    op.drop_table('grievance_staff')
    op.drop_index(op.f('ix_grievance_events_grievance_id'), table_name='grievance_events')
    op.drop_table('grievance_events')
    op.drop_index(op.f('ix_demand_responses_farmer_id'), table_name='demand_responses')
    op.drop_table('demand_responses')
    op.drop_index('uq_chat_reports_open_per_reporter', table_name='chat_reports', postgresql_where=sa.text('reviewed_at IS NULL'))
    op.drop_index(op.f('ix_chat_reports_grievance_id'), table_name='chat_reports')
    op.drop_index(op.f('ix_chat_reports_conversation_id'), table_name='chat_reports')
    op.drop_table('chat_reports')
    op.drop_index(op.f('ix_chat_messages_conversation_id_id'), table_name='chat_messages')
    op.drop_table('chat_messages')
    op.drop_index(op.f('ix_user_activity_day'), table_name='user_activity')
    op.drop_table('user_activity')
    op.drop_index(op.f('ix_trip_bookings_user_id'), table_name='trip_bookings')
    op.drop_table('trip_bookings')
    op.drop_index('uq_suspensions_open_per_user', table_name='suspensions', postgresql_where=sa.text('lifted_at IS NULL'))
    op.drop_index(op.f('ix_suspensions_user_id_lifted_at'), table_name='suspensions')
    op.drop_table('suspensions')
    op.drop_index(op.f('ix_sessions_user_id'), table_name='sessions')
    op.drop_index(op.f('ix_sessions_expires_at'), table_name='sessions')
    op.drop_table('sessions')
    op.drop_index(op.f('ix_push_subscriptions_user_id'), table_name='push_subscriptions')
    op.drop_table('push_subscriptions')
    op.drop_index(op.f('ix_price_reports_crop_report_day'), table_name='price_reports')
    op.drop_table('price_reports')
    op.drop_index(op.f('ix_price_alerts_user_id'), table_name='price_alerts')
    op.drop_table('price_alerts')
    op.drop_index(op.f('ix_pool_contributions_user_id'), table_name='pool_contributions')
    op.drop_table('pool_contributions')
    op.drop_index(op.f('ix_notifications_user_id_read_at'), table_name='notifications')
    op.drop_table('notifications')
    op.drop_index(op.f('ix_lots_user_id'), table_name='lots')
    op.drop_index(op.f('ix_lots_status'), table_name='lots')
    op.drop_table('lots')
    op.drop_index(op.f('ix_kyc_applications_status'), table_name='kyc_applications')
    op.drop_table('kyc_applications')
    op.drop_index(op.f('ix_grievances_user_id'), table_name='grievances')
    op.drop_table('grievances')
    op.drop_table('fpo_verifications')
    op.drop_index(op.f('ix_fpo_shares_fpo'), table_name='fpo_shares')
    op.drop_table('fpo_shares')
    op.drop_index(op.f('ix_feedback_created_at'), table_name='feedback')
    op.drop_table('feedback')
    op.drop_index(op.f('ix_demands_crop_status_created_at'), table_name='demands')
    op.drop_index(op.f('ix_demands_buyer_id'), table_name='demands')
    op.drop_table('demands')
    op.drop_index(op.f('ix_crop_checks_user_id'), table_name='crop_checks')
    op.drop_table('crop_checks')
    op.drop_index(op.f('ix_conversations_last_at'), table_name='conversations')
    op.drop_index(op.f('ix_conversations_buyer_id'), table_name='conversations')
    op.drop_table('conversations')
    op.drop_table('chat_blocks')
    op.drop_table('bookings')
    op.drop_index(op.f('ix_alert_events_user_id'), table_name='alert_events')
    op.drop_table('alert_events')
    op.drop_table('admins')
    op.drop_table('users')
    op.drop_table('shared_trips')
    op.drop_table('pools')
    op.drop_table('meta')
    op.drop_index(op.f('ix_mandi_prices_mandi_key'), table_name='mandi_prices')
    op.drop_index(op.f('ix_mandi_prices_crop_price_date'), table_name='mandi_prices')
    op.drop_table('mandi_prices')
    op.drop_index(op.f('ix_audit_log_user_id_at'), table_name='audit_log')
    op.drop_table('audit_log')
    op.drop_index(op.f('ix_admin_audit_at'), table_name='admin_audit')
    op.drop_table('admin_audit')
