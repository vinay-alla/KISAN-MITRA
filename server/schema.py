"""The PostgreSQL schema (SQLAlchemy 2). Changes reach a database through Alembic: server/migrations.

NOT USED BY THE RUNNING SERVER YET. It still creates and reads SQLite through server/db.py.

Choices that differ from the SQLite schema:
- money is NUMERIC(12,2), so one total cannot reach ₹1,000 crore (10^10); quantities are NUMERIC(12,3)
- times are TIMESTAMPTZ and calendar dates are DATE
- users, lots and orders are soft-deleted (deleted_at), and a user or lot that has trade records cannot be removed
- 0/1 flags stay small integers, because the server's queries compare them with 0 and 1
- harvest_date, pools.closes and shared_trips.when_text stay text: the API accepts or sends free text there

The allowed values below are written out rather than imported, so that a change to them shows up as a schema
change. server/tests/test_schema.py fails if they drift from the application's own lists.
"""
from sqlalchemy import (BigInteger, CheckConstraint, Date, DateTime, Double, ForeignKey, Identity, Index, Integer,
                        LargeBinary, MetaData, Numeric, SmallInteger, Text, UniqueConstraint, text)
from sqlalchemy.orm import DeclarativeBase, mapped_column

NAMING = {
    'pk': 'pk_%(table_name)s',
    'fk': 'fk_%(table_name)s_%(column_0_name)s',
    'uq': 'uq_%(table_name)s_%(column_0_N_name)s',
    'ix': 'ix_%(table_name)s_%(column_0_N_name)s',
    'ck': 'ck_%(table_name)s_%(constraint_name)s',
}

USER_ROLES = ('farmer', 'buyer', 'fpo_operator')
OTP_PURPOSES = ('signup', 'login', 'reset', 'verify', 'email', 'email_login')
KYC_DOCUMENT_KINDS = ('pan', 'gstin', 'fssai', 'registration', 'other')
KYC_DOCUMENT_TYPES = ('image/jpeg', 'image/png', 'application/pdf')
FILE_KINDS = ('lot_photo', 'chat_image', 'crop_thumbnail', 'kyc_document')
OUTBOX_CHANNELS = ('push',)
OUTBOX_STATUSES = ('pending', 'sent', 'gone', 'dead')       # gone: the browser dropped the subscription
PAYMENT_STATUSES = ('created', 'paid', 'failed', 'expired')
LANGUAGES = ('English', 'हिंदी', 'বাংলা', 'मराठी', 'తెలుగు', 'தமிழ்')
LOT_STATUSES = ('Recommendation Ready', 'Offer Accepted', 'Pending Pickup', 'Payment Received', 'Sold')
GRADES = ('Premium Quality', 'Grade A', 'Grade B')
OFFER_STATUSES = ('Pending', 'Accepted', 'Declined', 'Withdrawn')
LAST_ORDER_STAGE = 4
GRIEVANCE_TYPES = ('Quality dispute', 'Payment delay', 'Logistics issue', 'Buyer unreachable', 'Other',
                   'Chat report', 'Contract dispute')       # the last two are opened by the server itself
GRIEVANCE_STATUSES = ('Submitted', 'Under Review', 'Resolved')
FEEDBACK_CATEGORIES = ('Bug', 'Idea', 'Praise', 'Confusing')
CONTRACT_STATUSES = ('offered', 'countered', 'accepted', 'active', 'declined', 'withdrawn', 'expired', 'completed',
                     'cancelled', 'defaulted')


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


# ------------------------------------------------------------------ column and constraint shorthands

def money(**kw):
    return mapped_column(Numeric(12, 2, asdecimal=False), **kw)


def quantity_col(**kw):
    return mapped_column(Numeric(12, 3, asdecimal=False), **kw)


def required(kind, **kw):
    return mapped_column(kind, nullable=False, **kw)


def optional(kind, **kw):
    return mapped_column(kind, nullable=True, **kw)


def stamp(**kw):
    kw.setdefault('nullable', False)
    return mapped_column(DateTime(timezone=True), **kw)


def serial():
    return mapped_column(BigInteger, Identity(), primary_key=True)


def blank(**kw):
    return required(Text, server_default=text("''"), **kw)


def flag(default):
    return required(SmallInteger, server_default=text(str(default)))


def ref(target, ondelete='RESTRICT', kind=BigInteger, **kw):
    kw.setdefault('nullable', False)
    return mapped_column(kind, ForeignKey(target, ondelete=ondelete), **kw)


def user_ref(ondelete='RESTRICT', **kw):
    return ref('users.id', ondelete, **kw)


def one_of(column, values):
    listed = ', '.join("'" + v.replace("'", "''") + "'" for v in values)
    return CheckConstraint(f'{column} IN ({listed})', name=f'{column}_allowed')


def positive(column):
    return CheckConstraint(f'{column} > 0', name=f'{column}_positive')


def encrypted(column):
    """Only what vault.py wrote: a readable value is refused by the database itself."""
    return CheckConstraint(f"{column} LIKE 'enc:v1:%'", name=f'{column}_encrypted')


def not_negative(column):
    return CheckConstraint(f'{column} >= 0', name=f'{column}_not_negative')


def zero_or_one(column):
    return CheckConstraint(f'{column} IN (0, 1)', name=f'{column}_flag')


def only_while(name, columns, condition):
    """A unique index over the rows that match a condition: one live order per lot, and the like."""
    return Index(name, *columns, unique=True, postgresql_where=text(condition))


# ------------------------------------------------------------------ accounts and sessions

class Meta(Base):
    __tablename__ = 'meta'
    key = mapped_column(Text, primary_key=True)
    value = required(Text)


class User(Base):
    __tablename__ = 'users'
    id = serial()
    phone = required(Text, unique=True)
    phone_display = required(Text)
    role = required(Text)
    full_name = required(Text)
    name = required(Text)
    password_hash = required(Text)
    location = blank()
    company = optional(Text)
    fpo = optional(Text)
    language = required(Text, server_default=text("'English'"))
    profile_json = required(Text, server_default=text("'{}'"))
    is_demo = flag(0)
    created_at = stamp()
    last_login_at = stamp(nullable=True)
    deleted_at = stamp(nullable=True)
    phone_verified_at = stamp(nullable=True)       # a code sent to this number was entered
    onboarded_at = stamp(nullable=True)            # the first-run screens were completed
    policy_version = optional(Text)                # the privacy notice and terms this person accepted ...
    policy_accepted_at = stamp(nullable=True)      # ... and when
    email = optional(Text)                         # optional, only ever stored once a code sent to it was entered
    email_verified_at = stamp(nullable=True)
    __table_args__ = (one_of('role', USER_ROLES), one_of('language', LANGUAGES), zero_or_one('is_demo'))


class OtpCode(Base):
    """A one-time code sent to a phone. Only a keyed hash of the code is stored, and a code works once."""
    __tablename__ = 'otp_codes'
    id = serial()
    phone = required(Text)
    purpose = required(Text)
    code_hash = required(Text)
    created_at = stamp()
    expires_at = stamp()
    attempts = required(Integer, server_default=text('0'))
    consumed_at = stamp(nullable=True)
    ip = optional(Text)
    __table_args__ = (one_of('purpose', OTP_PURPOSES), not_negative('attempts'), Index(None, 'phone', 'created_at'), Index(None, 'expires_at'))


class Session(Base):
    __tablename__ = 'sessions'
    id = mapped_column(Text, primary_key=True)
    user_id = user_ref('CASCADE')
    created_at = stamp()
    expires_at = stamp()
    revoked = flag(0)
    ip = optional(Text)
    user_agent = optional(Text)
    second_factor_at = stamp(nullable=True)      # when an admin last showed a code in this session
    __table_args__ = (zero_or_one('revoked'), Index(None, 'user_id'), Index(None, 'expires_at'))


class Admin(Base):
    __tablename__ = 'admins'
    user_id = user_ref('CASCADE', primary_key=True, autoincrement=False)
    granted_at = stamp()


class AdminTotp(Base):
    __tablename__ = 'admin_totp'
    user_id = user_ref('CASCADE', primary_key=True, autoincrement=False)
    secret = optional(Text)            # encrypted (vault.py); null until a code from it has been confirmed
    pending = optional(Text)           # a new key that is not confirmed yet
    last_step = required(BigInteger, server_default=text('0'))      # the half-minute of the last code used: a code counts once
    created_at = stamp()
    confirmed_at = stamp(nullable=True)


class AdminRecoveryCode(Base):
    __tablename__ = 'admin_recovery_codes'
    id = serial()
    user_id = user_ref('CASCADE')
    code_hash = required(Text)
    created_at = stamp()
    used_at = stamp(nullable=True)
    __table_args__ = (Index(None, 'user_id'),)


class Suspension(Base):
    __tablename__ = 'suspensions'
    id = serial()
    user_id = user_ref()
    reason = required(Text)
    by_admin = user_ref(nullable=True)
    created_at = stamp()
    lifted_at = stamp(nullable=True)
    lifted_by = user_ref(nullable=True)
    __table_args__ = (Index(None, 'user_id', 'lifted_at'),
                      only_while('uq_suspensions_open_per_user', ['user_id'], 'lifted_at IS NULL'))


class File(Base):
    """One object in storage (see server/files.py). What refers to it (a lot, a chat message, a KYC document) holds the id;
    a row nothing refers to for an hour is an upload that never got attached, and the cleanup job removes it with its object."""
    __tablename__ = 'files'
    id = mapped_column(Text, primary_key=True)
    owner_id = user_ref('CASCADE')
    kind = required(Text)
    storage_key = required(Text)
    content_type = required(Text)
    size = required(Integer)
    sha256 = required(Text)
    width = optional(Integer)
    height = optional(Integer)
    created_at = stamp()
    __table_args__ = (one_of('kind', FILE_KINDS), one_of('content_type', KYC_DOCUMENT_TYPES), positive('size'),
                      UniqueConstraint('storage_key'), Index(None, 'owner_id'), Index(None, 'created_at'))


class KycDocument(Base):
    """A scan or photo a buyer or FPO attached to their KYC application. The bytes are in object storage (`file_id`) when the
    server has storage, in this row (`data`) when it does not or when the row is older than storage."""
    __tablename__ = 'kyc_documents'
    id = serial()
    user_id = user_ref('CASCADE')
    kind = required(Text)
    filename = required(Text)
    content_type = required(Text)
    size = required(Integer)
    sha256 = required(Text)
    data = optional(LargeBinary)
    file_id = ref('files.id', 'SET NULL', Text, nullable=True)
    uploaded_at = stamp()
    __table_args__ = (one_of('kind', KYC_DOCUMENT_KINDS), one_of('content_type', KYC_DOCUMENT_TYPES), positive('size'), Index(None, 'user_id'))


class KycApplication(Base):
    __tablename__ = 'kyc_applications'
    user_id = user_ref('CASCADE', primary_key=True, autoincrement=False)
    kind = required(Text)
    pan = optional(Text)
    gstin = optional(Text)
    fssai = optional(Text)
    fpo = optional(Text)
    registration = optional(Text)
    status = required(Text)
    note = blank()
    version = required(Integer, server_default=text('1'))
    submitted_at = stamp()
    reviewed_at = stamp(nullable=True)
    reviewed_by = user_ref(nullable=True)
    __table_args__ = (one_of('kind', ('buyer', 'fpo')), one_of('status', ('pending', 'approved', 'rejected')),
                      encrypted('pan'), encrypted('gstin'), Index(None, 'status'))


class UserActivity(Base):
    __tablename__ = 'user_activity'
    user_id = user_ref('CASCADE', primary_key=True, autoincrement=False)
    day = mapped_column(Date, primary_key=True)
    __table_args__ = (Index(None, 'day'),)


# ------------------------------------------------------------------ marketplace

class Lot(Base):
    __tablename__ = 'lots'
    id = mapped_column(Text, primary_key=True)
    user_id = user_ref()
    crop = required(Text)
    quantity = quantity_col(nullable=False)
    unit = required(Text, server_default=text("'Quintals'"))
    grade = required(Text)
    harvest_date = required(Text, server_default=text("'Not set'"))
    location = blank()
    status = required(Text, server_default=text("'Recommendation Ready'"))
    asking_price = money(nullable=True)
    photo = optional(Text)                  # a data URL: only what was stored before object storage; new photos are in `photo_file_id`
    photo_file_id = ref('files.id', 'SET NULL', Text, nullable=True)
    accepted_option = optional(Text)
    accepted_at = stamp(nullable=True)
    created_at = stamp()
    updated_at = stamp()
    deleted_at = stamp(nullable=True)
    __table_args__ = (positive('quantity'), positive('asking_price'), one_of('status', LOT_STATUSES),
                      one_of('grade', GRADES), Index(None, 'user_id'), Index(None, 'status'))


class Offer(Base):
    __tablename__ = 'offers'
    id = mapped_column(Text, primary_key=True)
    lot_id = ref('lots.id', 'CASCADE', Text, nullable=True)      # a real farmer lot, or ...
    static_lot_ref = optional(Text)                              # ... a built-in sample listing
    listing_id = optional(Text)                                  # the id the buyer saw in the marketplace
    buyer_id = user_ref()
    farmer_id = user_ref(nullable=True)
    buyer_name = required(Text)
    buyer_ref = optional(Text)
    farmer_name = required(Text)
    crop = required(Text)
    quantity = quantity_col(nullable=False)
    unit = required(Text)
    price = money(nullable=False)
    amount = money(nullable=False)
    status = required(Text, server_default=text("'Pending'"))
    created_at = stamp()
    updated_at = stamp()
    __table_args__ = (positive('quantity'), positive('price'), positive('amount'), one_of('status', OFFER_STATUSES),
                      Index(None, 'lot_id'), Index(None, 'buyer_id', 'listing_id', 'status'), Index(None, 'farmer_id'),
                      only_while('uq_offers_pending_per_buyer_listing', ['buyer_id', 'listing_id'], "status = 'Pending'"))


class Order(Base):
    __tablename__ = 'orders'
    id = mapped_column(Text, primary_key=True)
    lot_id = ref('lots.id', kind=Text)
    farmer_id = user_ref()
    buyer_id = user_ref(nullable=True)
    offer_id = ref('offers.id', 'SET NULL', Text, nullable=True)
    crop = required(Text)
    quantity = quantity_col(nullable=False)
    unit = required(Text)
    buyer_name = required(Text)
    rate = money(nullable=False)
    amount = money(nullable=False)
    stage = required(SmallInteger, server_default=text('0'))
    advance_paise = optional(BigInteger)        # set when the order is made, if online payment was on and there was an amount; NULL = no advance
    advance_paid_at = stamp(nullable=True)
    created_at = stamp()
    updated_at = stamp()
    deleted_at = stamp(nullable=True)
    # rate and amount may be 0: a formula-price contract with no market price yet opens its order that way
    __table_args__ = (positive('quantity'), not_negative('rate'), not_negative('amount'),
                      CheckConstraint(f'stage BETWEEN 0 AND {LAST_ORDER_STAGE}', name='stage_range'),
                      Index(None, 'farmer_id'), Index(None, 'buyer_id'), Index(None, 'lot_id'),
                      only_while('uq_orders_live_per_lot', ['lot_id'], 'deleted_at IS NULL'))


class OrderEvent(Base):
    __tablename__ = 'order_events'
    id = serial()
    order_id = ref('orders.id', 'CASCADE', Text)
    stage = required(SmallInteger)
    at = stamp()
    user_id = user_ref(nullable=True)
    __table_args__ = (Index(None, 'order_id'),)


class Demand(Base):
    __tablename__ = 'demands'
    id = mapped_column(Text, primary_key=True)
    buyer_id = user_ref('CASCADE')
    crop = required(Text)
    quantity = quantity_col(nullable=False)
    grade = required(Text, server_default=text("'Any'"))
    price = money(nullable=False)
    needed_by = optional(Date)
    note = blank()
    status = required(Text, server_default=text("'Open'"))
    created_at = stamp()
    __table_args__ = (positive('quantity'), positive('price'), one_of('status', ('Open', 'Closed')),
                      one_of('grade', (*GRADES, 'Any')), Index(None, 'crop', 'status', 'created_at'),
                      Index(None, 'buyer_id'))


class DemandResponse(Base):
    __tablename__ = 'demand_responses'
    demand_id = ref('demands.id', 'CASCADE', Text, primary_key=True)
    lot_id = ref('lots.id', 'CASCADE', Text, primary_key=True)
    farmer_id = user_ref('CASCADE')
    created_at = stamp()
    __table_args__ = (Index(None, 'farmer_id'),)


class Rating(Base):
    __tablename__ = 'ratings'
    id = serial()
    order_id = ref('orders.id', 'CASCADE', Text)
    rater_id = user_ref()
    ratee_id = user_ref()
    stars = required(SmallInteger)
    paid_on_time = optional(SmallInteger)
    comment = blank()
    created_at = stamp()
    __table_args__ = (UniqueConstraint('order_id', 'rater_id'), CheckConstraint('stars BETWEEN 1 AND 5', name='stars_range'),
                      zero_or_one('paid_on_time'), CheckConstraint('rater_id <> ratee_id', name='not_self'),
                      Index(None, 'ratee_id'), Index(None, 'rater_id'))


# ------------------------------------------------------------------ community

class Grievance(Base):
    __tablename__ = 'grievances'
    id = mapped_column(Text, primary_key=True)
    user_id = user_ref()
    type = required(Text)
    description = required(Text)
    ref = blank()
    status = required(Text, server_default=text("'Submitted'"))
    created_at = stamp()
    __table_args__ = (one_of('type', GRIEVANCE_TYPES), one_of('status', GRIEVANCE_STATUSES), Index(None, 'user_id'))


class GrievanceEvent(Base):
    __tablename__ = 'grievance_events'
    id = serial()
    grievance_id = ref('grievances.id', 'CASCADE', Text)
    status = required(Text)
    at = stamp()
    by_user = user_ref(nullable=True)
    note = optional(Text)
    __table_args__ = (one_of('status', GRIEVANCE_STATUSES), Index(None, 'grievance_id'))


class GrievanceStaff(Base):
    __tablename__ = 'grievance_staff'
    grievance_id = ref('grievances.id', 'CASCADE', Text, primary_key=True)
    assignee_id = user_ref(nullable=True)
    assigned_at = stamp(nullable=True)
    escalated_at = stamp(nullable=True)
    escalation_note = optional(Text)
    __table_args__ = (Index(None, 'assignee_id'),)


class Pool(Base):
    __tablename__ = 'pools'
    id = mapped_column(Text, primary_key=True)
    crop = required(Text)
    grade = required(Text)
    buyer_ref = optional(Text)
    buyer = required(Text)
    base_price = money(nullable=False)
    target_qty = quantity_col(nullable=False)
    base_pooled_qty = quantity_col(nullable=False)
    closes = required(Text)
    tiers_json = required(Text)
    __table_args__ = (positive('base_price'), positive('target_qty'), not_negative('base_pooled_qty'))


class PoolContribution(Base):
    __tablename__ = 'pool_contributions'
    pool_id = ref('pools.id', 'CASCADE', Text, primary_key=True)
    user_id = user_ref('CASCADE', primary_key=True, autoincrement=False)
    qty = quantity_col(nullable=False)
    updated_at = stamp()
    __table_args__ = (positive('qty'), Index(None, 'user_id'))


class SharedTrip(Base):
    __tablename__ = 'shared_trips'
    id = mapped_column(Text, primary_key=True)
    route = required(Text)
    when_text = required(Text)
    provider_id = optional(Text)
    vehicle = required(Text)
    capacity_qtl = quantity_col(nullable=False)
    base_booked_qtl = quantity_col(nullable=False)
    distance_km = required(Double)
    rate_per_km = money(nullable=False)
    solo_vehicle = required(Text)
    solo_rate_per_km = money(nullable=False)
    solo_capacity_qtl = quantity_col(nullable=False)
    __table_args__ = (positive('capacity_qtl'), not_negative('base_booked_qtl'), not_negative('distance_km'),
                      not_negative('rate_per_km'), not_negative('solo_rate_per_km'), positive('solo_capacity_qtl'))


class TripBooking(Base):
    __tablename__ = 'trip_bookings'
    trip_id = ref('shared_trips.id', 'CASCADE', Text, primary_key=True)
    user_id = user_ref('CASCADE', primary_key=True, autoincrement=False)
    qty = quantity_col(nullable=False)
    per_qtl = money(nullable=False)
    my_cost = money(nullable=False)
    created_at = stamp()
    __table_args__ = (positive('qty'), Index(None, 'user_id'))


class Booking(Base):
    __tablename__ = 'bookings'
    id = serial()
    user_id = user_ref('CASCADE')
    type = required(Text)
    name = required(Text)
    ref_id = optional(Text)
    created_at = stamp()
    __table_args__ = (UniqueConstraint('user_id', 'type', 'name'), one_of('type', ('transport', 'storage')))


class Notification(Base):
    __tablename__ = 'notifications'
    id = serial()
    user_id = user_ref('CASCADE')
    kind = required(Text)
    title = required(Text)
    body = blank()
    link = blank()
    created_at = stamp()
    read_at = stamp(nullable=True)
    __table_args__ = (Index(None, 'user_id', 'read_at'),)


class PriceReport(Base):
    __tablename__ = 'price_reports'
    id = serial()
    user_id = user_ref('CASCADE')
    crop = required(Text)
    mandi = required(Text)
    price = money(nullable=False)
    quantity = quantity_col(nullable=True)
    report_day = required(Date)
    created_at = stamp()
    __table_args__ = (UniqueConstraint('user_id', 'crop', 'mandi', 'report_day'), positive('price'),
                      Index(None, 'crop', 'report_day'))


class Feedback(Base):
    __tablename__ = 'feedback'
    id = serial()
    user_id = user_ref('SET NULL', nullable=True)
    role = optional(Text)
    rating = required(SmallInteger)
    category = required(Text)
    message = required(Text)
    page = optional(Text)
    user_agent = optional(Text)
    created_at = stamp()
    __table_args__ = (CheckConstraint('rating BETWEEN 1 AND 5', name='rating_range'),
                      one_of('category', FEEDBACK_CATEGORIES), Index(None, 'created_at'))


# ------------------------------------------------------------------ prices, alerts, push

class MandiPrice(Base):
    __tablename__ = 'mandi_prices'
    crop = mapped_column(Text, primary_key=True)
    mandi_key = mapped_column(Text, primary_key=True)
    mandi = required(Text)
    state = blank()
    price_date = mapped_column(Date, primary_key=True)
    price = money(nullable=False)
    source = required(Text)
    fetched_at = stamp()
    __table_args__ = (positive('price'), Index(None, 'crop', 'price_date'), Index(None, 'mandi_key'))


INGESTION_STATUSES = ('running', 'ok', 'partial', 'failed')


class IngestionRun(Base):
    """One attempt to fetch prices from an outside source. A run that did not finish is still on record, with its error."""
    __tablename__ = 'ingestion_runs'
    id = serial()
    source = required(Text)
    trigger = required(Text)                      # 'scheduled', 'backfill' or 'manual'
    started_at = stamp()
    finished_at = stamp(nullable=True)
    status = required(Text)
    first_day = mapped_column(Date, nullable=False)
    last_day = mapped_column(Date, nullable=False)
    requests = required(Integer, server_default=text('0'))
    failed_requests = required(Integer, server_default=text('0'))
    rows_fetched = required(Integer, server_default=text('0'))
    rows_stored = required(Integer, server_default=text('0'))
    rows_skipped = required(Integer, server_default=text('0'))
    newest_price_date = mapped_column(Date, nullable=True)
    error = optional(Text)
    __table_args__ = (one_of('status', INGESTION_STATUSES), Index(None, 'started_at'))


class ForecastRun(Base):
    """One forecast document (the file `python -m ml.train_forecast` writes), kept as imported. The newest by
    generated_at is the one that is served."""
    __tablename__ = 'forecast_runs'
    id = serial()
    generated_at = stamp()
    data_through = mapped_column(Date, nullable=False)
    source = blank()
    synthetic = flag(0)
    horizon_days = optional(Integer)
    content_hash = required(Text, unique=True)    # the same file imported twice is stored once
    imported_at = stamp()
    __table_args__ = (zero_or_one('synthetic'), Index(None, 'generated_at'))


class ForecastSeries(Base):
    __tablename__ = 'forecast_series'
    run_id = ref('forecast_runs.id', 'CASCADE', primary_key=True)
    crop = mapped_column(Text, primary_key=True)
    mandi = mapped_column(Text, primary_key=True)
    series_json = required(Text)                  # the series exactly as the model wrote it (points, band, back-test)


class PriceAlert(Base):
    __tablename__ = 'price_alerts'
    id = serial()
    user_id = user_ref('CASCADE')
    crop = required(Text)
    mandi = optional(Text)                  # one named market, or ...
    mandi_key = optional(Text)
    radius_km = optional(Double)            # ... any market within this distance of lat/lon
    lat = optional(Double)
    lon = optional(Double)
    near = blank()
    target_price = money(nullable=True)
    watch_rise = flag(1)
    armed = flag(1)                         # 0 after the target was reached, until the price drops again
    status = required(Text, server_default=text("'active'"))
    created_at = stamp()
    updated_at = stamp()
    __table_args__ = (one_of('status', ('active', 'paused')), positive('target_price'), zero_or_one('watch_rise'),
                      zero_or_one('armed'),
                      CheckConstraint('(mandi_key IS NOT NULL AND radius_km IS NULL) OR (mandi_key IS NULL AND '
                                      'radius_km IS NOT NULL AND lat IS NOT NULL AND lon IS NOT NULL)', name='market_or_radius'),
                      Index(None, 'user_id'))


class AlertEvent(Base):                     # history; deliberately kept when the alert is deleted
    __tablename__ = 'alert_events'
    id = serial()
    alert_id = required(BigInteger)         # no foreign key, for that reason
    user_id = user_ref('CASCADE')
    kind = required(Text)
    crop = required(Text)
    mandi = required(Text)
    price = money(nullable=False)
    price_date = required(Date)
    target_price = money(nullable=True)
    rise_pct = optional(Double)
    dedupe_key = required(Text)
    at = stamp()
    __table_args__ = (UniqueConstraint('alert_id', 'kind', 'dedupe_key'),
                      one_of('kind', ('price_reached', 'forecast_target', 'forecast_rise')), Index(None, 'user_id'))


class Outbox(Base):
    """A message that must reach someone, written in the same transaction as what caused it (server/outbox.py). One row per push
    subscription, so a retry never repeats a delivery that already worked. A worker delivers it, with back-off, and gives up
    after `OUTBOX_MAX_ATTEMPTS` (status `dead`, kept for an admin to see)."""
    __tablename__ = 'outbox'
    id = serial()
    channel = required(Text)
    user_id = user_ref('CASCADE')
    endpoint = optional(Text)
    payload = required(Text)
    dedupe_key = optional(Text)
    status = required(Text, server_default=text("'pending'"))
    attempts = required(Integer, server_default=text('0'))
    next_attempt_at = stamp()
    last_error = optional(Text)
    created_at = stamp()
    delivered_at = stamp(nullable=True)
    __table_args__ = (one_of('channel', OUTBOX_CHANNELS), one_of('status', OUTBOX_STATUSES), not_negative('attempts'),
                      Index(None, 'status', 'next_attempt_at'), Index(None, 'user_id'),
                      only_while('uq_outbox_dedupe', ['dedupe_key', 'endpoint'], 'dedupe_key IS NOT NULL'))


class PushSubscription(Base):
    __tablename__ = 'push_subscriptions'
    endpoint = mapped_column(Text, primary_key=True)
    user_id = user_ref('CASCADE')
    p256dh = required(Text)
    auth = required(Text)
    created_at = stamp()
    __table_args__ = (Index(None, 'user_id'),)


# ------------------------------------------------------------------ chat and crop health

class Conversation(Base):
    __tablename__ = 'conversations'
    id = serial()
    farmer_id = user_ref()
    buyer_id = user_ref()
    kind = required(Text)
    ref = required(Text)                    # a lot id or an order id, so no foreign key
    crop = required(Text)
    created_at = stamp()
    last_at = stamp()
    __table_args__ = (UniqueConstraint('farmer_id', 'buyer_id', 'kind', 'ref'), one_of('kind', ('lot', 'order')),
                      Index(None, 'buyer_id'), Index(None, 'last_at'))


class ChatMessage(Base):
    __tablename__ = 'chat_messages'
    id = serial()
    conversation_id = ref('conversations.id', 'CASCADE')
    sender_id = user_ref()
    body = blank()
    quick = optional(Text)
    image = optional(Text)                  # a data URL: only what was stored before object storage; new photos are in `image_file_id`
    image_file_id = ref('files.id', 'SET NULL', Text, nullable=True)
    client_id = required(Text)              # minted by the sender's phone so a retry cannot send twice
    created_at = stamp()
    read_at = stamp(nullable=True)
    __table_args__ = (UniqueConstraint('sender_id', 'client_id'), Index(None, 'conversation_id', 'id'))


class ChatBlock(Base):
    __tablename__ = 'chat_blocks'
    blocker_id = user_ref('CASCADE', primary_key=True, autoincrement=False)
    blocked_id = user_ref('CASCADE', primary_key=True, autoincrement=False)
    created_at = stamp()


class ChatReport(Base):
    __tablename__ = 'chat_reports'
    id = serial()
    conversation_id = ref('conversations.id', 'CASCADE')
    reporter_id = user_ref()
    reason = required(Text)
    grievance_id = ref('grievances.id', 'SET NULL', Text, nullable=True)
    created_at = stamp()
    reviewed_at = stamp(nullable=True)
    review_action = optional(Text)
    __table_args__ = (Index(None, 'conversation_id'), Index(None, 'grievance_id'),
                      only_while('uq_chat_reports_open_per_reporter', ['conversation_id', 'reporter_id'], 'reviewed_at IS NULL'))


class CropCheck(Base):                      # the photo itself is not kept, only a small thumbnail
    __tablename__ = 'crop_checks'
    id = serial()
    user_id = user_ref('CASCADE')
    crop = required(Text)
    source = required(Text)
    result_json = required(Text)
    thumbnail = optional(Text)              # as `photo` on a lot: older rows only
    thumbnail_file_id = ref('files.id', 'SET NULL', Text, nullable=True)
    created_at = stamp()
    __table_args__ = (one_of('source', ('claude', 'demo')), Index(None, 'user_id'))


# ------------------------------------------------------------------ payments (server/payments.py)

class Payment(Base):
    """The buyer's advance on an order, paid through Razorpay. Never marked paid on the browser's word alone: only a checked signature
    (the checkout answer or the webhook) or Razorpay's own record, fetched by the reconciliation job, does that."""
    __tablename__ = 'payments'
    id = serial()
    order_id = ref('orders.id', kind=Text)
    payer_id = user_ref()
    provider = required(Text, server_default=text("'razorpay'"))
    provider_order_id = required(Text)
    provider_payment_id = optional(Text)
    amount_paise = required(BigInteger)
    currency = required(Text, server_default=text("'INR'"))
    status = required(Text, server_default=text("'created'"))
    failure = optional(Text)
    created_at = stamp()
    updated_at = stamp()
    paid_at = stamp(nullable=True)
    __table_args__ = (one_of('status', PAYMENT_STATUSES), positive('amount_paise'), UniqueConstraint('provider_order_id'),
                      Index(None, 'order_id'), Index(None, 'status', 'created_at'),
                      only_while('uq_payments_provider_payment', ['provider_payment_id'], 'provider_payment_id IS NOT NULL'),
                      only_while('uq_payments_one_paid_per_order', ['order_id'], "status = 'paid'"))


class PaymentEvent(Base):
    """Every webhook Razorpay sent, by its own event id: a second delivery of the same event is recognised and does nothing."""
    __tablename__ = 'payment_events'
    id = serial()
    provider_event_id = required(Text)
    event_type = required(Text)
    provider_order_id = optional(Text)
    payload_sha256 = required(Text)
    outcome = optional(Text)
    received_at = stamp()
    __table_args__ = (UniqueConstraint('provider_event_id'),)


# ------------------------------------------------------------------ forward contracts

class Contract(Base):
    __tablename__ = 'contracts'
    id = mapped_column(Text, primary_key=True)
    buyer_id = user_ref()
    farmer_id = user_ref()
    lot_ref = ref('lots.id', 'SET NULL', Text, nullable=True)       # the marketplace lot the buyer started from
    crop = required(Text)
    quantity = quantity_col(nullable=False)
    grade = required(Text)
    price_type = required(Text)
    price = money(nullable=True)
    formula_mandi = optional(Text)
    formula_mandi_key = optional(Text)
    formula_pct = optional(Numeric(6, 2, asdecimal=False))
    window_start = required(Date)
    window_end = required(Date)
    note = blank()
    status = required(Text)
    turn = user_ref(nullable=True)                                  # whose answer is awaited while negotiating
    version = required(Integer, server_default=text('1'))
    expires_at = stamp()
    order_id = ref('orders.id', 'SET NULL', Text, nullable=True)
    provisional = flag(0)
    delivered_on = optional(Date)
    cancelled_by = user_ref(nullable=True)
    defaulted_by = user_ref(nullable=True)
    claim_by = user_ref(nullable=True)
    claim_reason = optional(Text)
    claim_at = stamp(nullable=True)
    claim_grievance = ref('grievances.id', kind=Text, nullable=True)
    created_at = stamp()
    updated_at = stamp()
    __table_args__ = (one_of('price_type', ('fixed', 'formula')), one_of('status', CONTRACT_STATUSES),
                      one_of('grade', GRADES), positive('quantity'), positive('price'), zero_or_one('provisional'),
                      CheckConstraint('window_start <= window_end', name='window_order'),
                      Index(None, 'buyer_id'), Index(None, 'farmer_id'), Index(None, 'status', 'window_start'),
                      Index(None, 'order_id'))


class ContractEvent(Base):
    __tablename__ = 'contract_events'
    id = serial()
    contract_id = ref('contracts.id', 'CASCADE', Text)
    user_id = user_ref(nullable=True)
    action = required(Text)
    detail = required(Text, server_default=text("'{}'"))
    at = stamp()
    __table_args__ = (Index(None, 'contract_id', 'id'),)


# ------------------------------------------------------------------ earnings

class SaleChoice(Base):
    __tablename__ = 'sale_choices'
    order_id = ref('orders.id', 'CASCADE', Text, primary_key=True)
    farmer_id = user_ref()
    chosen_net = money(nullable=False)
    baseline_net = money(nullable=False)
    baseline_label = required(Text)
    quantity = quantity_col(nullable=False)
    created_at = stamp()


class FpoShare(Base):
    __tablename__ = 'fpo_shares'
    farmer_id = user_ref('CASCADE', primary_key=True, autoincrement=False)
    fpo = required(Text)
    shared_at = stamp()
    __table_args__ = (Index(None, 'fpo'),)


class FpoVerification(Base):
    __tablename__ = 'fpo_verifications'
    user_id = user_ref('CASCADE', primary_key=True, autoincrement=False)
    fpo = required(Text)
    verified_at = stamp()


# ------------------------------------------------------------------ audit (no foreign keys: entries outlive accounts)

class AdminAudit(Base):
    __tablename__ = 'admin_audit'
    id = serial()
    at = stamp()
    admin_id = optional(BigInteger)
    admin_name = required(Text)
    action = required(Text)
    method = required(Text)
    path = required(Text)
    entity = optional(Text)
    entity_id = optional(Text)
    note = optional(Text)
    outcome = required(Text)
    ip = optional(Text)
    __table_args__ = (Index(None, 'at'),)


class AuditLog(Base):
    __tablename__ = 'audit_log'
    id = serial()
    at = stamp()
    user_id = optional(BigInteger)
    action = required(Text)
    entity = optional(Text)
    entity_id = optional(Text)
    ip = optional(Text)
    __table_args__ = (Index(None, 'user_id', 'at'),)


metadata = Base.metadata
