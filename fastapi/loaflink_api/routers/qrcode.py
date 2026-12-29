import secrets
import string
from datetime import datetime, timezone
from enum import Enum
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Path, Query, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Literal
from sqlalchemy import func, or_, select

from ..models import Analytics, QRcodes
from .auth import db_dependency, user_dependency


router = APIRouter(prefix="/qr-codes", tags=["QR codes"])
QR_CODE_PATH = "/q/{tracking_code}"


class Pattern(str, Enum):
    square = "square"
    round = "round"
    dot = "dot"


class Corners(str, Enum):
    square = "square"
    round = "round"


class Color(str, Enum):
    brown = "#6b321d"
    teal = "#007c70"
    orange = "#c44412"
    blue = "#175bc4"
    black = "#000000"


class Frame(str, Enum):
    none = "none"
    border = "border"


class Caption(str, Enum):
    none = "none"
    text = "text"
    pill = "pill"
    arrow = "arrow"


class QRcodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    original_url: str = Field(
        ...,
        description="Absolute HTTP or HTTPS destination URL.",
        examples=["https://example.com/about"],
    )
    title: str | None = Field(
        default=None,
        max_length=80,
        examples=[None, "About page"],
    )
    pattern: Pattern = Field(Pattern.square, examples=["square", "round", "dot"])
    corners: Corners = Field(Corners.square, examples=["square", "round"])
    color: Color = Field(Color.brown, examples=["#6b321d", "#007c70", "#c44412", "#175bc4", "#000000"])
    frame: Frame = Field(Frame.none, examples=["none", "border"])
    caption: Caption = Field(Caption.none, examples=["none", "text", "pill", "arrow"])

    @field_validator("original_url")
    @classmethod
    def validate_original_url(cls, value: str) -> str:
        value = value.strip()
        parts = urlsplit(value)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
        ):
            raise ValueError(
                "Enter an absolute HTTP or HTTPS URL without embedded credentials"
            )
        return value


class QRcodeResponse(QRcodeRequest):
    model_config = ConfigDict(from_attributes=True)

    qrcode_id: int = Field(examples=[57])
    upload_type: Literal["single", "batch"] = Field(
        examples=["single", "batch"],
        description="How this resource was first created. Reused resources keep their original value.",
    )
    user_id: int = Field(examples=[1])
    qr_code_url: str = Field(
        description="Saved public scan path.",
        examples=["/q/qr123"],
    )
    tracking_code: str = Field(..., max_length=64, examples=["qr123"])
    scans: int = Field(default=0, ge=0, examples=[0])
    is_active: bool = Field(examples=[True])
    expires_at: datetime | None = Field(default=None, examples=[None])
    created_at: datetime = Field(examples=["2026-01-01T12:00:00Z"])


class QRcodeDeleteResponse(BaseModel):
    message: str


class QRcodeListResponse(BaseModel):
    page: int = Field(examples=[1])
    limit: int = Field(examples=[20])
    total: int = Field(examples=[1])
    items: list[QRcodeResponse]


# --------------------------------------
# Create a QR code
# --------------------------------------
@router.post(
    "/create",
    response_model=QRcodeResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_qrcode(
    request: QRcodeRequest,
    user: user_dependency,
    db: db_dependency,
) -> QRcodeResponse:
    return create_qrcode_with_source(request, user, db, "single")


def create_qrcode_with_source(
    request: QRcodeRequest,
    user: user_dependency,
    db: db_dependency,
    upload_type: str,
    return_created: bool = False,
) -> QRcodeResponse | tuple[QRcodeResponse, bool]:
    """Create a QR code or reuse the user's identical active configuration."""

    title = request.title.strip() if request.title else None

    # Reuse the newest matching code that can still redirect visitors.
    qrcode = db.execute(
        select(QRcodes)
        .where(
            QRcodes.user_id == user.user_id,
            QRcodes.original_url == request.original_url,
            QRcodes.title == title,
            QRcodes.pattern == request.pattern.value,
            QRcodes.corners == request.corners.value,
            QRcodes.color == request.color.value,
            QRcodes.frame == request.frame.value,
            QRcodes.caption == request.caption.value,
            QRcodes.is_active.is_(True),
            or_(
                QRcodes.expires_at.is_(None),
                QRcodes.expires_at > func.now(),
            ),
        )
        .order_by(QRcodes.qrcode_id.desc())
        .limit(1)
    ).scalar_one_or_none()

    created = qrcode is None
    if created:
        # Retry if the randomly generated tracking code is already taken.
        alphabet = string.ascii_lowercase + string.digits
        for _ in range(10):
            tracking_code = "".join(secrets.choice(alphabet) for _ in range(7))
            taken = db.execute(
                select(QRcodes.qrcode_id)
                .where(
                    QRcodes.tracking_code == tracking_code,
                )
            ).scalar_one_or_none()

            if taken is None:
                break
        else:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Could not allocate a tracking code",
            )

        qrcode = QRcodes(
            user_id=user.user_id,
            original_url=request.original_url,
            tracking_code=tracking_code,
            qr_code_url=QR_CODE_PATH.format(tracking_code=tracking_code),
            title=title,
            pattern=request.pattern.value,
            corners=request.corners.value,
            color=request.color.value,
            frame=request.frame.value,
            caption=request.caption.value,
            upload_type=upload_type,
        )
        db.add(qrcode)
        db.commit()
        db.refresh(qrcode)

    # A reused QR code may already have scans.
    scans = db.execute(
        select(func.count(Analytics.event_id))
        .where(
            Analytics.qrcode_id == qrcode.qrcode_id,
            Analytics.event_type == "scan",
        )
    ).scalar_one()

    response_data = QRcodeResponse.model_validate(qrcode).model_dump()
    response_data["scans"] = scans
    result = QRcodeResponse(**response_data)
    return (result, created) if return_created else result


# --------------------------------------
# Get all QR codes saved by the current user
# --------------------------------------
@router.get(
    "/all/detail",
    response_model=QRcodeListResponse,
    status_code=status.HTTP_200_OK,
)
def get_all_qrcodes(
    user: user_dependency,
    db: db_dependency,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
) -> QRcodeListResponse:
    # Aggregate scan counts once instead of querying analytics separately for every QR code.
    scan_counts = (
        select(
            Analytics.qrcode_id.label("qrcode_id"),
            func.count(Analytics.event_id).label("scans"),
        )
        .where(Analytics.event_type == "scan")
        .group_by(Analytics.qrcode_id)
        .subquery()
    )
    total = db.scalar(
        select(func.count(QRcodes.qrcode_id)).where(QRcodes.user_id == user.user_id)
    ) or 0
    rows = db.execute(
        select(QRcodes, func.coalesce(scan_counts.c.scans, 0))
        .outerjoin(scan_counts, scan_counts.c.qrcode_id == QRcodes.qrcode_id)
        .where(QRcodes.user_id == user.user_id)
        .order_by(QRcodes.created_at.desc(), QRcodes.qrcode_id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
    ).all()

    # A list endpoint returns an empty list when the user has not saved any QR codes.
    response_items = []
    for qrcode, scans in rows:
        response_data = QRcodeResponse.model_validate(qrcode).model_dump()
        response_data["scans"] = scans
        response_items.append(QRcodeResponse(**response_data))

    return QRcodeListResponse(
        page=page,
        limit=limit,
        total=total,
        items=response_items,
    )


# --------------------------------------
# Get a QR code by ID
# --------------------------------------
@router.get(
    "/{qrcode_id}/detail",
    response_model=QRcodeResponse,
    status_code=status.HTTP_200_OK,
)
def get_qrcode(
    user: user_dependency,
    db: db_dependency,
    qrcode_id: int = Path(ge=1),
) -> QRcodeResponse:
    """Return one QR code owned by the authenticated user."""

    # Filter by both ID and owner so users cannot read another account's QR code.
    qrcode = db.execute(
        select(QRcodes)
        .where(
            QRcodes.qrcode_id == qrcode_id,
            QRcodes.user_id == user.user_id,
        )
    ).scalar_one_or_none()

    if qrcode is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="QR code not found",
        )

    # Read the saved tracking path and count all scans for this QR code.
    scans = db.execute(
        select(func.count(Analytics.event_id))
        .where(
            Analytics.qrcode_id == qrcode.qrcode_id,
            Analytics.event_type == "scan",
        )
    ).scalar_one()

    return QRcodeResponse(
        qrcode_id=qrcode.qrcode_id,
        user_id=qrcode.user_id,
        original_url=qrcode.original_url,
        qr_code_url=qrcode.qr_code_url,
        tracking_code=qrcode.tracking_code,
        title=qrcode.title,
        pattern=qrcode.pattern,
        corners=qrcode.corners,
        color=qrcode.color,
        frame=qrcode.frame,
        caption=qrcode.caption,
        scans=scans,
        is_active=qrcode.is_active,
        expires_at=qrcode.expires_at,
        created_at=qrcode.created_at,
    )


# --------------------------------------
# Delete a saved QR code
# --------------------------------------
@router.delete("/{qrcode_id}/delete", response_model=QRcodeDeleteResponse, status_code=status.HTTP_200_OK)
def delete_qrcode(
    user: user_dependency,
    db: db_dependency,
    qrcode_id: int = Path(ge=1),
) -> QRcodeDeleteResponse:
    """Permanently delete a QR code owned by the signed-in user."""
    qrcode = db.execute(
        select(QRcodes)
        .where(
            QRcodes.qrcode_id == qrcode_id,
            QRcodes.user_id == user.user_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if qrcode is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="QR code not found or not owned by this user.",
        )

    # The database cascades deletion to this QR code's analytics events.
    db.delete(qrcode)
    db.commit()
    return QRcodeDeleteResponse(
        message=f"QR code {qrcode_id} was successfully deleted by owner {user.user_id}."
    )


# --------------------------------------
# Redirect from a QR code
# --------------------------------------
public_router = APIRouter(tags=["Redirect"])


@public_router.get(
    QR_CODE_PATH,
    response_class=RedirectResponse,
    status_code=status.HTTP_302_FOUND,
)
def redirect_qrcode(
    request: Request,
    db: db_dependency,
    tracking_code: str = Path(examples=["qr123"]),
) -> RedirectResponse:
    """Record a scan and redirect to the destination. For /q/qr123, enter only qr123."""

    path = QR_CODE_PATH.format(tracking_code=tracking_code)
    qrcode = db.execute(
        select(QRcodes)
        .where(
            QRcodes.qr_code_url == path,
        )
    ).scalar_one_or_none()

    if qrcode is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="QR code not found",
        )

    expired = (
        qrcode.expires_at is not None
        and qrcode.expires_at <= datetime.now(timezone.utc)
    )
    if not qrcode.is_active or expired:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="QR code is inactive or expired",
        )

    # Ignore malformed referrers and store only the hostname.
    try:
        referrer = urlsplit(request.headers.get("referer", "")).hostname
    except ValueError:
        referrer = None

    response = RedirectResponse(
        url=qrcode.original_url,
        status_code=status.HTTP_302_FOUND,
        headers={"Cache-Control": "no-store"},
    )

    db.add(
        Analytics(
            qrcode_id=qrcode.qrcode_id,
            event_type="scan",
            referrer=referrer,
        )
    )
    db.commit()
    return response
