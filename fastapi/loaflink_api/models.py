
import uuid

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
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy import Table
from datetime import date,datetime

# Shared base registers each mapped table in the same metadata.
from .database import Base

# PostgreSQL supplies this value when an insert omits the timestamp.
CURRENT_TIMESTAMP = text("CURRENT_TIMESTAMP")


class Users(Base):
    __tablename__="users"
    
    user_id: Mapped[int]=mapped_column(primary_key=True)
    username: Mapped[str]=mapped_column(unique=True,nullable=False)
    email: Mapped[str|None]=mapped_column(unique=True)
    hashed_password: Mapped[str|None]
    
    "Store the reset token hash and expiry for the account recovery flow."
    password_reset_token_hash: Mapped[str|None]=mapped_column(unique=True)
    password_reset_expires_at: Mapped[DateTime|None]=mapped_column(DateTime(timezone=True))
    
    "External identity, such as Google and its subject ID."
    auth_provider: Mapped[str|None]
    auth_provider_id: Mapped[str|None]
    
    first_name: Mapped[str|None]
    last_name: Mapped[str|None]
    birthday: Mapped[date|None]
    nationality: Mapped[str|None]
    bio: Mapped[str|None]
    phone_number: Mapped[str|None]
    website: Mapped[str|None]
    location: Mapped[str|None]
    
    is_active: Mapped[bool]= mapped_column(nullable=False,server_default=text("TRUE"))
    is_verified: Mapped[bool]= mapped_column(nullable=False,server_default=text("FALSE"))   
    
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)



class ShortUrls(Base):
    __tablename__ = "short_urls"
    __table_args__ = (
        CheckConstraint("upload_type IN ('single', 'batch')", name="short_urls_upload_type_check"),
        # A and B can both look up the same destination before either has saved a link.
        # Even if they generate different codes, only one automatic link can commit
        # for that destination. Its created_by_user_id identifies the caller who created it.
        Index(
            "idx_short_auto_dest",
            "original_url",
            unique=True,
            postgresql_where=text("path_style = 'automatic'"),
        ),
        # For non-automatic links, the destination and settings together identify
        # a duplicate. Different custom paths can point to the same destination.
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

    shortlink_id: Mapped[int] = mapped_column(primary_key=True)
    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.user_id", ondelete="SET NULL")
    )
    original_url: Mapped[str]
    short_code: Mapped[str | None] = mapped_column(Text, unique=True)
    short_link: Mapped[str] = mapped_column(Text, unique=True)
    domain: Mapped[str | None]
    path_style: Mapped[str] = mapped_column(Text, server_default=text("'automatic'"))
    custom_path: Mapped[str | None]
    title: Mapped[str | None]
    copy_format: Mapped[str] = mapped_column(Text, server_default=text("'link'"))
    upload_type: Mapped[str] = mapped_column(Text, server_default=text("'single'"))
    is_active: Mapped[bool] = mapped_column(server_default=text("TRUE"))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=CURRENT_TIMESTAMP
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=CURRENT_TIMESTAMP
    )

    created_by_user: Mapped[Users | None] = relationship()



# associate table between users and shorturls
class ShortUrlUsers(Base):
    __tablename__ = "short_url_users"
    __table_args__ = (
        Index("idx_short_url_users_link", "shortlink_id", "user_id"),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    shortlink_id: Mapped[int] = mapped_column(
        ForeignKey("short_urls.shortlink_id", ondelete="CASCADE"),
        primary_key=True,
    )

    user: Mapped[Users] = relationship()
    short_url: Mapped[ShortUrls] = relationship()


class ShortCodeRegistry(Base):
    __tablename__ = "short_code_registry"

    # Keep old public codes reserved after a link changes or is deleted.
    shortlink_id: Mapped[int|None]=mapped_column(ForeignKey("short_urls.shortlink_id", ondelete="SET NULL"))
    short_code: Mapped[str]=mapped_column(primary_key=True)
    # A null retirement time marks the current code.
    retired_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True), nullable=False, server_default=CURRENT_TIMESTAMP)

    short_url: Mapped[ShortUrls | None] = relationship()


class QRcodes(Base):
    __tablename__ = "qrcodes"
    __table_args__ = (
        CheckConstraint("upload_type IN ('single', 'batch')", name="qrcodes_upload_type_check"),
    )

    qrcode_id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"))
    original_url: Mapped[str]
    tracking_code: Mapped[str] = mapped_column(Text, unique=True)
    qr_code_url: Mapped[str] = mapped_column(
        Text, unique=True, comment="Public scan path including /q/, e.g. /q/qr123"
    )
    title: Mapped[str | None]
    pattern: Mapped[str] = mapped_column(Text, server_default=text("'square'"))
    corners: Mapped[str] = mapped_column(Text, server_default=text("'square'"))
    color: Mapped[str] = mapped_column(Text, server_default=text("'#6b321d'"))
    frame: Mapped[str] = mapped_column(Text, server_default=text("'none'"))
    caption: Mapped[str] = mapped_column(Text, server_default=text("'none'"))
    upload_type: Mapped[str] = mapped_column(Text, server_default=text("'single'"))
    qr_code_image: Mapped[str | None]
    is_active: Mapped[bool] = mapped_column(server_default=text("TRUE"))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=CURRENT_TIMESTAMP
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=CURRENT_TIMESTAMP
    )

    user: Mapped[Users] = relationship()


class Barcodes(Base):
    __tablename__ = "barcodes"
    __table_args__ = (
        CheckConstraint("upload_type IN ('single', 'batch')", name="barcodes_upload_type_check"),
    )

    barcode_id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"))
    original_url: Mapped[str]
    tracking_code: Mapped[str] = mapped_column(Text, unique=True)
    barcode_url: Mapped[str] = mapped_column(
        Text, unique=True, comment="Public scan path including /b/, e.g. /b/bar456"
    )
    title: Mapped[str | None]
    height: Mapped[str] = mapped_column(Text, server_default=text("'standard'"))
    color: Mapped[str] = mapped_column(Text, server_default=text("'#000000'"))
    frame: Mapped[str] = mapped_column(Text, server_default=text("'none'"))
    caption: Mapped[str | None]
    upload_type: Mapped[str] = mapped_column(Text, server_default=text("'single'"))
    barcode_image: Mapped[str | None]
    is_active: Mapped[bool] = mapped_column(server_default=text("TRUE"))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=CURRENT_TIMESTAMP
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=CURRENT_TIMESTAMP
    )

    user: Mapped[Users] = relationship()


class Analytics(Base):
    __tablename__ = "analytics"
    __table_args__ = (
        CheckConstraint(
            "num_nonnulls(shortlink_id, qrcode_id, barcode_id) = 1",
            name="analytics_one_resource_check",
        ),
    )

    event_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    # Each event belongs to one short link, QR code, or barcode.
    shortlink_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("short_urls.shortlink_id", name="fk_analytics_click_to_short_url", ondelete="CASCADE"),
    )
    qrcode_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("qrcodes.qrcode_id", name="fk_analytics_scan_to_qr_code", ondelete="CASCADE"),
    )
    barcode_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("barcodes.barcode_id", name="fk_analytics_scan_to_barcode", ondelete="CASCADE"),
    )
    event_type: Mapped[str]
    event_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=CURRENT_TIMESTAMP
    )
    referrer: Mapped[str | None]
    browser: Mapped[str | None]
    device_type: Mapped[str | None]

    short_url: Mapped[ShortUrls | None] = relationship()
    qrcode: Mapped[QRcodes | None] = relationship()
    barcode: Mapped[Barcodes | None] = relationship()

class AppGrants(Base):
    __tablename__ = "app_grants"

    grant_id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", name="app_grants_user_fkey", ondelete="CASCADE")
    )
    app_key: Mapped[str]
    scopes: Mapped[list[str]] = mapped_column(ARRAY(Text))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=CURRENT_TIMESTAMP
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[Users] = relationship()


class AppTokens(Base):
    __tablename__ = "app_tokens"

    token_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    grant_id: Mapped[int] = mapped_column(
        ForeignKey("app_grants.grant_id", name="app_tokens_grant_fkey", ondelete="CASCADE")
    )
    # Store the token digest for lookup.
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    token_type: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=CURRENT_TIMESTAMP
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    grant: Mapped[AppGrants] = relationship()

class AccountSessions(Base):
    __tablename__ = "account_sessions"

    session_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=CURRENT_TIMESTAMP
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    user: Mapped[Users] = relationship()


class BulkJobs(Base):
    __tablename__ = "bulk_jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="bulk_job_request_key"),
    )

    job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"))
    idempotency_key: Mapped[str]
    request_hash: Mapped[str]
    output_type: Mapped[str]
    batch_defaults: Mapped[dict[str, object]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'queued'"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=CURRENT_TIMESTAMP
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[Users] = relationship()


class BulkUploadRows(Base):
    __tablename__ = "bulk_upload_rows"

    # Row numbers are unique within each job.
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bulk_jobs.job_id", ondelete="CASCADE"), primary_key=True
    )
    row_number: Mapped[int] = mapped_column(primary_key=True)
    row_input: Mapped[dict[str, object]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, server_default=text("'queued'"))

    shortlink_id: Mapped[int | None] = mapped_column(ForeignKey("short_urls.shortlink_id", ondelete="SET NULL"))
    qrcode_id: Mapped[int | None] = mapped_column(ForeignKey("qrcodes.qrcode_id", ondelete="SET NULL"))
    barcode_id: Mapped[int | None] = mapped_column(ForeignKey("barcodes.barcode_id", ondelete="SET NULL"))
    error: Mapped[dict[str, object] | None] = mapped_column(JSONB(none_as_null=True))

    job: Mapped[BulkJobs] = relationship()
    short_url: Mapped[ShortUrls | None] = relationship()
    qrcode: Mapped[QRcodes | None] = relationship()
    barcode: Mapped[Barcodes | None] = relationship()
