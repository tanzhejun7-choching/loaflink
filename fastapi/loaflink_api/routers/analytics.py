from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Path, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, or_, select

from .auth import db_dependency, user_dependency
from ..models import Analytics, Barcodes, QRcodes, ShortUrls


router = APIRouter(
    prefix="/analytics",
    tags=["Analytics"],
)

# Dates are selected by Toronto calendar day; timestamps remain stored in UTC.
REPORTING_TIMEZONE = ZoneInfo("America/Toronto")


class AnalyticsEventResponse(BaseModel):
    """One click or scan event visible to the signed-in resource owner."""

    model_config = ConfigDict(from_attributes=True)

    event_id: int
    shortlink_id: int | None
    qrcode_id: int | None
    barcode_id: int | None
    event_type: str
    event_date: datetime
    referrer: str | None
    browser: str | None
    device_type: str | None


"""
Shared base query for the summary and per-resource analytics endpoints.
Each endpoint adds its date range and resource ownership filters to this
immutable SQLAlchemy statement with `.where(...)`.
"""
history_query = (
    select(Analytics)
    .outerjoin(
        ShortUrls,
        Analytics.shortlink_id == ShortUrls.shortlink_id,
    )
    .outerjoin(
        QRcodes,
        Analytics.qrcode_id == QRcodes.qrcode_id,
    )
    .outerjoin(
        Barcodes,
        Analytics.barcode_id == Barcodes.barcode_id,
    )
)

# ----------------------------------------------------------
# Fetch the history for shorturls, qr codes and barcodes
# ----------------------------------------------------------

@router.get(
    "/summary/{start_date}-to-{end_date}",
    status_code=status.HTTP_200_OK,
    response_model=list[AnalyticsEventResponse],
)
async def get_summary_history(
    user: user_dependency,
    db: db_dependency,
    start_date: date = Path(
        ...,
        description="First Toronto local calendar day to include, in YYYY-MM-DD format.",
        examples=["2026-12-01"],
    ),
    end_date: date = Path(
        ...,
        description="Last Toronto local calendar day to include, in YYYY-MM-DD format.",
        examples=["2026-12-07"],
    ),
):
    # Reject reversed date ranges before building the database query.
    if start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="start_date must be on or before end_date",
        )

    # Convert Toronto midnight boundaries to UTC for comparison with TIMESTAMPTZ.
    start_at = datetime.combine(
        start_date,
        time.min,
        tzinfo=REPORTING_TIMEZONE,
    ).astimezone(timezone.utc)
    end_before = datetime.combine(
        end_date + timedelta(days=1),
        time.min,
        tzinfo=REPORTING_TIMEZONE,
    ).astimezone(timezone.utc)

    # Filter analytics events using the requested date range.
    summary_history_query = history_query.where(
        Analytics.event_date >= start_at,
        Analytics.event_date < end_before,
        or_(
            and_(
                Analytics.event_type == "click",
                ShortUrls.created_by_user_id == user.user_id,
            ),
            and_(
                Analytics.event_type == "scan",
                QRcodes.user_id == user.user_id,
            ),
            and_(
                Analytics.event_type == "scan",
                Barcodes.user_id == user.user_id,
            ),
        ),
    )
    
    summary_history = db.execute(
        summary_history_query.order_by(Analytics.event_date.desc(), Analytics.event_id.desc())
    ).scalars().all()

    return summary_history

# --------------------------------------------------------------------
# Fetch click history for all short links created by the current user
# --------------------------------------------------------------------
@router.get(
    "/shorturl/{start_date}-to-{end_date}",
    status_code=status.HTTP_200_OK,
    response_model=list[AnalyticsEventResponse],
)
def get_shortlink_history(
    user: user_dependency,
    db: db_dependency,
    start_date: date = Path(
        ...,
        description="First Toronto local calendar day to include, in YYYY-MM-DD format.",
        examples=["2026-12-01"],
    ),
    end_date: date = Path(
        ...,
        description="Last Toronto local calendar day to include, in YYYY-MM-DD format.",
        examples=["2026-12-07"],
    ),
):
    # Reject reversed date ranges before building the database query.
    if start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="start_date must be on or before end_date",
        )

    # Convert Toronto midnight boundaries to UTC for comparison with TIMESTAMPTZ.
    start_at = datetime.combine(
        start_date,
        time.min,
        tzinfo=REPORTING_TIMEZONE,
    ).astimezone(timezone.utc)
    end_before = datetime.combine(
        end_date + timedelta(days=1),
        time.min,
        tzinfo=REPORTING_TIMEZONE,
    ).astimezone(timezone.utc)

    # Follow the short-link ownership rule used by the summary: all click
    # events for links created by this user, without a single-link ID.
    shorturl_history_query = history_query.where(
        Analytics.event_date >= start_at,
        Analytics.event_date < end_before,
        Analytics.event_type == "click",
        ShortUrls.created_by_user_id == user.user_id,
    )

    shorturl_history = db.execute(
        shorturl_history_query.order_by(Analytics.event_date.desc(), Analytics.event_id.desc())
    ).scalars().all()

    return shorturl_history


# --------------------------------------------------------------
# Fetch scan history for all QR codes owned by the current user
# --------------------------------------------------------------
@router.get(
    "/qrcode/{start_date}-to-{end_date}",
    status_code=status.HTTP_200_OK,
    response_model=list[AnalyticsEventResponse],
)
def get_qrcode_history(
    user: user_dependency,
    db: db_dependency,
    start_date: date = Path(
        ...,
        description="First Toronto local calendar day to include, in YYYY-MM-DD format.",
        examples=["2026-12-01"],
    ),
    end_date: date = Path(
        ...,
        description="Last Toronto local calendar day to include, in YYYY-MM-DD format.",
        examples=["2026-12-07"],
    ),
):
    # Reject reversed date ranges before building the database query.
    if start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="start_date must be on or before end_date",
        )

    # Convert Toronto midnight boundaries to UTC for comparison with TIMESTAMPTZ.
    start_at = datetime.combine(
        start_date,
        time.min,
        tzinfo=REPORTING_TIMEZONE,
    ).astimezone(timezone.utc)
    end_before = datetime.combine(
        end_date + timedelta(days=1),
        time.min,
        tzinfo=REPORTING_TIMEZONE,
    ).astimezone(timezone.utc)

    qrcode_history_query = history_query.where(
        Analytics.event_date >= start_at,
        Analytics.event_date < end_before,
        Analytics.event_type == "scan",
        QRcodes.user_id == user.user_id,
    )
    qrcode_history = db.execute(
        qrcode_history_query.order_by(
            Analytics.event_date.desc(),
            Analytics.event_id.desc(),
        )
    ).scalars().all()

    return qrcode_history


# --------------------------------------------------------------
# Fetch scan history for all barcodes owned by the current user
# --------------------------------------------------------------
@router.get(
    "/barcode/{start_date}-to-{end_date}",
    status_code=status.HTTP_200_OK,
    response_model=list[AnalyticsEventResponse],
)
def get_barcode_history(
    user: user_dependency,
    db: db_dependency,
    start_date: date = Path(
        ...,
        description="First Toronto local calendar day to include, in YYYY-MM-DD format.",
        examples=["2026-12-01"],
    ),
    end_date: date = Path(
        ...,
        description="Last Toronto local calendar day to include, in YYYY-MM-DD format.",
        examples=["2026-12-07"],
    ),
):
    # Reject reversed date ranges before building the database query.
    if start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="start_date must be on or before end_date",
        )

    # Convert Toronto midnight boundaries to UTC for comparison with TIMESTAMPTZ.
    start_at = datetime.combine(
        start_date,
        time.min,
        tzinfo=REPORTING_TIMEZONE,
    ).astimezone(timezone.utc)
    end_before = datetime.combine(
        end_date + timedelta(days=1),
        time.min,
        tzinfo=REPORTING_TIMEZONE,
    ).astimezone(timezone.utc)

    barcode_history_query = history_query.where(
        Analytics.event_date >= start_at,
        Analytics.event_date < end_before,
        Analytics.event_type == "scan",
        Barcodes.user_id == user.user_id,
    )
    barcode_history = db.execute(
        barcode_history_query.order_by(
            Analytics.event_date.desc(),
            Analytics.event_id.desc(),
        )
    ).scalars().all()

    return barcode_history
