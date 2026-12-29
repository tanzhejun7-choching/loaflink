
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)
# PostgreSQL types for permission lists, batch data, and identifiers.
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import String
from datetime import date,datetime

# Shared base registers each mapped table in the same metadata.
from .database import Base

# PostgreSQL supplies this value when an insert omits the timestamp.
CURRENT_TIMESTAMP = text("CURRENT_TIMESTAMP")


# class Users(Base):
#     __tablename__ = "users"

#     user_id = Column(Integer, primary_key=True)
#     username = Column(Text, nullable=False, unique=True)
#     email = Column(Text, nullable=True, unique=True)
#     hashed_password = Column(Text)
#     # Store the reset token hash and expiry for the account recovery flow.
#     password_reset_token_hash = Column(Text, unique=True)
#     password_reset_expires_at = Column(DateTime(timezone=True))
#     # External identity, such as Google and its subject ID.
#     auth_provider = Column(Text)
#     auth_provider_id = Column(Text)
#     first_name = Column(Text)
#     last_name = Column(Text)
#     birthday = Column(Date)
#     nationality = Column(Text)
#     bio = Column(Text)
#     phone_number = Column(Text)
#     website = Column(Text)
#     location = Column(Text)
#     is_active = Column(Boolean, nullable=False, server_default=text("TRUE"))
#     is_verified = Column(Boolean, nullable=False, server_default=text("FALSE"))
#     created_at = Column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)
#     updated_at = Column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)


class ShortUrls(Base):
    __tablename__ = "short_urls"
    __table_args__ = (
        CheckConstraint(
            "upload_type IN ('single', 'batch')",
            name="short_urls_upload_type_check",
        ),
        Index(
            "idx_short_auto_dest",
            "original_url",
            unique=True,
            postgresql_where=text("path_style = 'automatic'"),
        ),
        Index(
            "idx_short_custom_config",
            "original_url",
            text("COALESCE(domain, '')"),
            "path_style",
            text("COALESCE(custom_path, '')"),
            text("COALESCE(title, '')"),
            "copy_format",
            unique=True,
            postgresql_where=text("path_style <> 'automatic' AND is_active"),
        ),
    )

    shortlink_id = Column(Integer, primary_key=True)
    # The account that first created this globally shareable link record.
    created_by_user_id = Column(Integer, ForeignKey("users.user_id", ondelete="SET NULL"))
    original_url = Column(Text, nullable=False)
    # Current code ending; short_code_registry keeps historical reservations.
    short_code = Column(Text, unique=True)
    # Generated short URL; absolute when a custom domain is supplied, otherwise a path.
    short_link = Column(Text, nullable=False, unique=True)
    domain = Column(Text)
    path_style = Column(Text, nullable=False, server_default=text("'automatic'"))
    custom_path = Column(Text)
    title = Column(Text)
    copy_format = Column(Text, nullable=False, server_default=text("'link'"))
    upload_type = Column(Text, nullable=False, server_default=text("'single'"))
    is_active = Column(Boolean, nullable=False, server_default=text("TRUE"))
    expires_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)


class ShortUrlUsers(Base):
    __tablename__ = "short_url_users"
    __table_args__ = (
        Index("idx_short_url_users_user_date", "user_id", text("created_at DESC")),
        Index("idx_short_url_users_link", "shortlink_id", "user_id"),
    )

    user_id = Column(Integer, ForeignKey("users.user_id", ondelete="CASCADE"), primary_key=True)
    shortlink_id = Column(
        Integer,
        ForeignKey("short_urls.shortlink_id", ondelete="CASCADE"),
        primary_key=True,
    )
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)


class ShortCodeRegistry(Base):
    __tablename__ = "short_code_registry"

    # Keep old public codes reserved after a link changes or is deleted.
    shortlink_id = Column(Integer, ForeignKey("short_urls.shortlink_id", ondelete="SET NULL"))
    short_code = Column(Text, primary_key=True)
    # A null retirement time marks the current code.
    retired_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)


class QRcodes(Base):
    __tablename__ = "qrcodes"
    __table_args__ = (
        CheckConstraint(
            "upload_type IN ('single', 'batch')",
            name="qrcodes_upload_type_check",
        ),
    )

    qrcode_id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    original_url = Column(Text, nullable=False)
    tracking_code = Column(Text, nullable=False, unique=True)
    qr_code_url = Column(
        Text, nullable=False, unique=True, comment="Public scan path including /q/, e.g. /q/qr123"
    )
    title = Column(Text)
    pattern = Column(Text, nullable=False, server_default=text("'square'"))
    corners = Column(
        Text,
        CheckConstraint("corners IN ('square', 'round')", name="qrcodes_corners_check"),
        nullable=False,
        server_default=text("'square'"),
    )
    color = Column(Text, nullable=False, server_default=text("'#6b321d'"))
    frame = Column(
        Text,
        CheckConstraint("frame IN ('none', 'border')", name="qrcodes_frame_check"),
        nullable=False,
        server_default=text("'none'"),
    )
    caption = Column(Text, nullable=False, server_default=text("'none'"))
    upload_type = Column(Text, nullable=False, server_default=text("'single'"))
    qr_code_image = Column(Text)
    is_active = Column(Boolean, nullable=False, server_default=text("TRUE"))
    expires_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)


class Barcodes(Base):
    __tablename__ = "barcodes"
    __table_args__ = (
        CheckConstraint(
            "upload_type IN ('single', 'batch')",
            name="barcodes_upload_type_check",
        ),
    )

    barcode_id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    original_url = Column(Text, nullable=False)
    tracking_code = Column(Text, nullable=False, unique=True)
    barcode_url = Column(
        Text, nullable=False, unique=True, comment="Public scan path including /b/, e.g. /b/bar456"
    )
    title = Column(Text)
    height = Column(Text, nullable=False, server_default=text("'standard'"))
    color = Column(Text, nullable=False, server_default=text("'#000000'"))
    frame = Column(
        Text,
        CheckConstraint("frame IN ('none', 'border')", name="barcodes_frame_check"),
        nullable=False,
        server_default=text("'none'"),
    )
    caption = Column(
        Text,
        CheckConstraint("char_length(caption) <= 200", name="barcodes_caption_length_check"),
    )
    upload_type = Column(Text, nullable=False, server_default=text("'single'"))
    barcode_image = Column(Text)
    is_active = Column(Boolean, nullable=False, server_default=text("TRUE"))
    expires_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)


class Analytics(Base):
    __tablename__ = "analytics"

    event_id = Column(BigInteger, primary_key=True)
    # Each event belongs to one link, QR code, or barcode.
    shortlink_id = Column(
        Integer,
        ForeignKey("short_urls.shortlink_id", name="analytics_shortlink_id_fkey", ondelete="CASCADE"),
    )
    qrcode_id = Column(
        Integer,
        ForeignKey("qrcodes.qrcode_id", name="analytics_qrcode_id_fkey", ondelete="CASCADE"),
    )
    barcode_id = Column(
        Integer,
        ForeignKey("barcodes.barcode_id", name="analytics_barcode_id_fkey", ondelete="CASCADE"),
    )
    event_type = Column(Text, nullable=False)
    event_date = Column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)
    referrer = Column(Text)
    browser = Column(Text)
    device_type = Column(Text)


class AppGrants(Base):
    __tablename__ = "app_grants"

    grant_id = Column(Integer, primary_key=True)
    user_id = Column(
        Integer,
        ForeignKey("users.user_id", name="app_grants_user_fkey", ondelete="CASCADE"),
        nullable=False,
    )
    app_key = Column(Text, nullable=False)
    scopes = Column(ARRAY(Text), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)
    revoked_at = Column(DateTime(timezone=True))


class AppTokens(Base):
    __tablename__ = "app_tokens"

    token_id = Column(BigInteger, primary_key=True)
    grant_id = Column(
        Integer,
        ForeignKey("app_grants.grant_id", name="app_tokens_grant_fkey", ondelete="CASCADE"),
        nullable=False,
    )
    # Persist the token digest for lookup without storing the issued credential.
    token_hash = Column(Text, nullable=False, unique=True)
    token_type = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True))


class AccountSessions(Base):
    __tablename__ = "account_sessions"

    session_id = Column(UUID(as_uuid=True), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False)
    revoked_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)
    expires_at = Column(DateTime(timezone=True), nullable=False)


class BulkJobs(Base):
    __tablename__ = "bulk_jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="bulk_job_request_key"),
    )

    job_id = Column(UUID(as_uuid=True), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False)
    idempotency_key = Column(Text, nullable=False)
    request_hash = Column(Text, nullable=False)
    output_type = Column(Text, nullable=False)
    # Shared settings fill blanks in individual upload rows.
    batch_defaults = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    status = Column(Text, nullable=False, server_default=text("'queued'"))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)
    completed_at = Column(DateTime(timezone=True))


class BulkUploadRows(Base):
    __tablename__ = "bulk_upload_rows"

    # Row numbers restart for each job, so both columns form the primary key.
    job_id = Column(
        UUID(as_uuid=True),
        ForeignKey("bulk_jobs.job_id", ondelete="CASCADE"),
        primary_key=True,
    )
    row_number = Column(Integer, primary_key=True)
    # Original URL and any settings provided for this row.
    row_input = Column(JSONB, nullable=False)
    status = Column(Text, nullable=False, server_default=text("'queued'"))
    # Interpret the result ID using the parent job's output type.
    output_item_id = Column(Integer)
    output_url = Column(Text)
    error = Column(JSONB)
