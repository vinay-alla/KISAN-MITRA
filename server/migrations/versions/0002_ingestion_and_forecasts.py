"""price ingestion runs and forecasts in the database

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('ingestion_runs',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('source', sa.Text(), nullable=False),
    sa.Column('trigger', sa.Text(), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('status', sa.Text(), nullable=False),
    sa.Column('first_day', sa.Date(), nullable=False),
    sa.Column('last_day', sa.Date(), nullable=False),
    sa.Column('requests', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('failed_requests', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('rows_fetched', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('rows_stored', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('rows_skipped', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('newest_price_date', sa.Date(), nullable=True),
    sa.Column('error', sa.Text(), nullable=True),
    sa.CheckConstraint("status IN ('running', 'ok', 'partial', 'failed')", name=op.f('ck_ingestion_runs_status_allowed')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ingestion_runs'))
    )
    op.create_index(op.f('ix_ingestion_runs_started_at'), 'ingestion_runs', ['started_at'], unique=False)
    op.create_table('forecast_runs',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('generated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('data_through', sa.Date(), nullable=False),
    sa.Column('source', sa.Text(), server_default=sa.text("''"), nullable=False),
    sa.Column('synthetic', sa.SmallInteger(), server_default=sa.text('0'), nullable=False),
    sa.Column('horizon_days', sa.Integer(), nullable=True),
    sa.Column('content_hash', sa.Text(), nullable=False),
    sa.Column('imported_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint('synthetic IN (0, 1)', name=op.f('ck_forecast_runs_synthetic_flag')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_forecast_runs')),
    sa.UniqueConstraint('content_hash', name=op.f('uq_forecast_runs_content_hash'))
    )
    op.create_index(op.f('ix_forecast_runs_generated_at'), 'forecast_runs', ['generated_at'], unique=False)
    op.create_table('forecast_series',
    sa.Column('run_id', sa.BigInteger(), nullable=False),
    sa.Column('crop', sa.Text(), nullable=False),
    sa.Column('mandi', sa.Text(), nullable=False),
    sa.Column('series_json', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['run_id'], ['forecast_runs.id'], name=op.f('fk_forecast_series_run_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('run_id', 'crop', 'mandi', name=op.f('pk_forecast_series'))
    )


def downgrade() -> None:
    op.drop_table('forecast_series')
    op.drop_index(op.f('ix_forecast_runs_generated_at'), table_name='forecast_runs')
    op.drop_table('forecast_runs')
    op.drop_index(op.f('ix_ingestion_runs_started_at'), table_name='ingestion_runs')
    op.drop_table('ingestion_runs')
