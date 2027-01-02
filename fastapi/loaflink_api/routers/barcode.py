from datetime import datetime, timezone
from enum import Enum
from urllib.parse import urlsplit
from sqlalchemy import func, or_, select

from fastapi import APIRouter, HTTPException, Path, Query, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Literal

import secrets
import string

from .auth import db_dependency, user_dependency
from ..models import Barcodes, Analytics

router = APIRouter(prefix="/barcode", tags=["Bar code"])
BAR_CODE_PATH = "/b/{tracking_code}"


class Height(str, Enum):
    short = "short"
    standard = "standard"
    tall = "tall"


class Color(str, Enum):
    brown = "#6b321d"
    teal = "#007c70"
    orange = "#c44412"
    blue = "#175bc4"
    black = "#000000"


class Frame(str, Enum):
    none = "none"
    border = "border"


class BarcodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    original_url: str = Field(
        description="Absolute HTTP or HTTPS destination URL.",
        examples=["https://example.com/about"],
    )
    title: str | None = Field(default=None, max_length=80, examples=["About page"])
    height: Height = Field(Height.standard, examples=["short", "standard", "tall"])
    color: Color = Field(Color.black, examples=["#6b321d", "#007c70", "#c44412", "#175bc4", "#000000"])
    frame: Frame = Field(Frame.none, examples=["none", "border"])
    caption: str | None = Field(default=None, max_length=200, examples=["Scan for menu"])

    @field_validator("original_url")
    @classmethod
    def validate_original_url(cls, value: str) -> str:
        value = value.strip()
        parts = urlsplit(value)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or any(char.isspace() for char in value)
            or parts.username is not None
            or parts.password is not None
        ):
            raise ValueError(
                "Enter an absolute HTTP or HTTPS URL without embedded credentials"
            )
        # Reading .port also rejects non-numeric and out-of-range ports.
        _ = parts.port
        return value


class BarcodeResponse(BarcodeRequest):
    model_config = ConfigDict(from_attributes=True)

    barcode_id: int = Field(gt=0, examples=[68])
    upload_type: Literal["single", "batch"] = Field(
        examples=["single", "batch"],
        description="How this resource was first created. Reused resources keep their original value.",
    )
    user_id: int = Field(examples=[1])
    tracking_code: str = Field(min_length=1, max_length=64, examples=["bar456"])
    barcode_url: str = Field(
        description="Saved public scan path, including the /b/ prefix.",
        examples=["/b/bar456"],
    )
    barcode_image: str | None = Field(default=None, examples=[None])
    scans: int = Field(default=0, ge=0, examples=[0])
    is_active: bool = Field(examples=[True])
    expires_at: datetime | None = Field(default=None, examples=[None])
    created_at: datetime = Field(examples=["2026-01-01T12:00:00Z"])
    updated_at: datetime = Field(examples=["2026-01-01T12:00:00Z"])


class BarcodeDeleteResponse(BaseModel):
    message: str


class BarcodeListResponse(BaseModel):
    page: int = Field(examples=[1])
    limit: int = Field(examples=[20])
    total: int = Field(examples=[1])
    items: list[BarcodeResponse]


# --------------------------------------
# Create a barcode
# --------------------------------------
@router.post(
    "/create",
    response_model=BarcodeResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_barcode(
    request: BarcodeRequest,
    user: user_dependency,
    db: db_dependency,
) -> BarcodeResponse:
    return create_barcode_with_source(request, user, db, "single")


def create_barcode_with_source(
    request: BarcodeRequest,
    user: user_dependency,
    db: db_dependency,
    upload_type: str,
    return_created: bool = False,
) -> BarcodeResponse | tuple[BarcodeResponse, bool]:
    title = request.title.strip() if request.title else None

    # Reuse the newest active, unexpired barcode with identical settings for this user.
    barcode = db.execute(
        select(Barcodes)
        .where(
            Barcodes.user_id == user.user_id,
            Barcodes.original_url == request.original_url,
            Barcodes.title == title,
            Barcodes.height == request.height.value,
            Barcodes.color == request.color.value,
            Barcodes.frame == request.frame.value,
            Barcodes.caption == request.caption,
            Barcodes.is_active.is_(True),
            or_(
                Barcodes.expires_at.is_(None),
                Barcodes.expires_at > func.now(),
            )
        )
        .order_by(Barcodes.barcode_id.desc())
        .limit(1)
    ).scalar_one_or_none()

    created = barcode is None
    if created:
        # Generate a globally unique seven-character code for the public scan path.
        alphabet = string.ascii_lowercase + string.digits
        for _ in range(10):
            tracking_code = "".join(secrets.choice(alphabet) for _ in range(7))
            taken = db.execute(
                select(Barcodes.barcode_id).where(
                    Barcodes.tracking_code == tracking_code
                )
            ).scalar_one_or_none()
            if taken is None:
                break
        else:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Could not allocate a tracking code",
            )

        # Save the generated path with the barcode so redirects can resolve it later.
        barcode = Barcodes(
            user_id=user.user_id,
            original_url=request.original_url,
            tracking_code=tracking_code,
            barcode_url=BAR_CODE_PATH.format(tracking_code=tracking_code),
            title=title,
            height=request.height.value,
            color=request.color.value,
            frame=request.frame.value,
            caption=request.caption,
            upload_type=upload_type,
        )
        db.add(barcode)

        # Flush assigns the new ID. Commit either creation or reuse with its scan count.
        db.flush()

    # Count successful scans for this barcode rather than QR-code events.
    scans = db.execute(
        select(func.count(Analytics.event_id))
        .where(
            Analytics.barcode_id == barcode.barcode_id,
            Analytics.event_type == "scan",
        )
    ).scalar_one()

    db.commit()
    db.refresh(barcode)

    # Read response fields from the saved SQLAlchemy row and add the analytics count.
    response_data = BarcodeResponse.model_validate(barcode).model_dump()
    response_data["scans"] = scans
    result = BarcodeResponse(**response_data)
    return (result, created) if return_created else result

# --------------------------------------
# Get all barcodes saved by the current user
# --------------------------------------
@router.get(
    "/all/detail",
    response_model=BarcodeListResponse,
    status_code=status.HTTP_200_OK,
)
def get_all_barcodes(
    user: user_dependency,
    db: db_dependency,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
) -> BarcodeListResponse:
    # Aggregate scan counts once instead of querying analytics separately for every barcode.
    scan_counts = (
        select(
            Analytics.barcode_id.label("barcode_id"),
            func.count(Analytics.event_id).label("scans"),
        )
        .where(Analytics.event_type == "scan")
        .group_by(Analytics.barcode_id)
        .subquery()
    )
    total = db.scalar(
        select(func.count(Barcodes.barcode_id)).where(Barcodes.user_id == user.user_id)
    ) or 0
    rows = db.execute(
        select(Barcodes, func.coalesce(scan_counts.c.scans, 0))
        .outerjoin(scan_counts, scan_counts.c.barcode_id == Barcodes.barcode_id)
        .where(Barcodes.user_id == user.user_id)
        .order_by(Barcodes.created_at.desc(), Barcodes.barcode_id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
    ).all()

    # A list endpoint returns an empty list when the user has not saved any barcodes.
    response_items = []
    for barcode, scans in rows:
        response_data = BarcodeResponse.model_validate(barcode).model_dump()
        response_data["scans"] = scans
        response_items.append(BarcodeResponse(**response_data))

    return BarcodeListResponse(
        page=page,
        limit=limit,
        total=total,
        items=response_items,
    )


# --------------------------------------
# Get a barcode by ID
# --------------------------------------
@router.get(
    "/{barcode_id}/detail",
    response_model=BarcodeResponse,
    status_code=status.HTTP_200_OK,
)
def get_barcode(
    user: user_dependency,
    db: db_dependency,
    barcode_id: int = Path(..., gt=0),
) -> BarcodeResponse:
    # Changed by Codex: query by both ID and owner to prevent cross-account access.
    barcode = db.execute(
        select(Barcodes).where(
            Barcodes.barcode_id == barcode_id,
            Barcodes.user_id == user.user_id,
        )
    ).scalar_one_or_none()
    if barcode is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Barcode not found",
        )

    # Added by Codex: scan totals are stored in analytics, not in the barcode row.
    scans = db.execute(
        select(func.count(Analytics.event_id)).where(
            Analytics.barcode_id == barcode.barcode_id,
            Analytics.event_type == "scan",
        )
    ).scalar_one()

    # Build the response from the barcode row, then attach its analytics total.
    response_data = BarcodeResponse.model_validate(barcode).model_dump()
    response_data["scans"] = scans
    return BarcodeResponse(**response_data)


# --------------------------------------
# Delete a saved barcode
# --------------------------------------
@router.delete("/{barcode_id}/delete", response_model=BarcodeDeleteResponse, status_code=status.HTTP_200_OK)
def delete_barcode(
    user: user_dependency,
    db: db_dependency,
    barcode_id: int = Path(..., gt=0),
) -> BarcodeDeleteResponse:
    """Permanently delete a barcode owned by the signed-in user."""
    barcode = db.execute(
        select(Barcodes)
        .where(
            Barcodes.barcode_id == barcode_id,
            Barcodes.user_id == user.user_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if barcode is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Barcode not found or not owned by this user.",
        )

    # The database cascades deletion to this barcode's analytics events.
    db.delete(barcode)
    db.commit()
    return BarcodeDeleteResponse(
        message=f"Barcode {barcode_id} was successfully deleted by owner {user.user_id}."
    )


# --------------------------------------
# Redirect from a Barcode
# --------------------------------------
# Public barcode scans use their own path so they remain separate from account APIs.
public_router = APIRouter(tags=["Redirect"])

@public_router.get(
    BAR_CODE_PATH,
    response_class=RedirectResponse,
    status_code=status.HTTP_302_FOUND,
)
def redirect_barcode(
    request: Request,
    db: db_dependency,
    tracking_code: str = Path(examples=["bar456"]),
) -> RedirectResponse:
    """Record a successful scan and redirect to the saved destination."""
    # Match the complete saved path, including its /b/ prefix.
    barcode_url = BAR_CODE_PATH.format(tracking_code=tracking_code)
    barcode = db.execute(
        select(Barcodes).where(Barcodes.barcode_url == barcode_url)
    ).scalar_one_or_none()
    if barcode is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Barcode not found",
        )

    expired = (
        barcode.expires_at is not None
        and barcode.expires_at <= datetime.now(timezone.utc)
    )
    if not barcode.is_active or expired:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Barcode is inactive or expired",
        )

    # Save only the referring hostname. Ignore a malformed Referer header.
    try:
        referrer = urlsplit(request.headers.get("referer", "")).hostname
    except ValueError:
        referrer = None

    response = RedirectResponse(
        url=barcode.original_url,
        status_code=status.HTTP_302_FOUND,
        headers={"Cache-Control": "no-store"},
    )
    db.add(
        Analytics(
            barcode_id=barcode.barcode_id,
            event_type="scan",
            referrer=referrer,
        )
    )
    db.commit()
    return response

