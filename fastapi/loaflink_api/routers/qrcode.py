from enum import Enum
from datetime import datetime, timezone
import secrets
import string
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Path, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, or_, select

from ..models import Analytics, QRcodes, Users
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
    cat = "cat"


class Color(str, Enum):
    brown = "#6b321d"
    teal = "#007c70"
    orange = "#c44412"
    blue = "#175bc4"
    black = "#000000"


class Frame(str, Enum):
    none = "none"
    border = "border"
    cat = "cat"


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
    title: str | None = Field(default=None, max_length=80, examples=[None, "About page"])
    pattern: Pattern = Pattern.square
    corners: Corners = Corners.square
    color: Color = Color.brown
    frame: Frame = Frame.none
    caption: Caption = Caption.none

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
            raise ValueError("Enter an absolute HTTP or HTTPS URL without embedded credentials")
        return value

class QRcodeResponse(QRcodeRequest):
    qrcode_id: int
    user_id: int
    qr_code_url: str = Field(description="Saved public scan path.", examples=["/q/qr123"])
    tracking_code: str = Field(..., max_length=64, examples=["qr123"])
    scans: int = Field(default=0, ge=0)
    is_active: bool
    expires_at: datetime | None = None
    created_at: datetime


# --------------------------------------
# Create a QR code
# --------------------------------------
@router.post("/create", response_model=QRcodeResponse, status_code=status.HTTP_201_CREATED)
async def create_qrcode(
    request: QRcodeRequest,
    user: user_dependency,
    db: db_dependency,
):
    """Create a QR code or reuse the user's identical active configuration."""
    # Confirm the authenticated account still exists before creating the resource.
    existing_user = db.execute(
        select(Users).where(Users.user_id == user.user_id)
    ).scalar_one_or_none()
    if existing_user is None:
        raise HTTPException(status_code=404, detail="User not found")

    title = request.title.strip() if request.title else None

    # Reuse the newest matching code that can still redirect visitors.
    qrcode = db.execute(
        select(QRcodes).where(
            QRcodes.user_id == user.user_id,
            QRcodes.original_url == request.original_url,
            QRcodes.title == title,
            QRcodes.pattern == request.pattern.value,
            QRcodes.corners == request.corners.value,
            QRcodes.color == request.color.value,
            QRcodes.frame == request.frame.value,
            QRcodes.caption == request.caption.value,
            QRcodes.is_active.is_(True),
            or_(QRcodes.expires_at.is_(None), QRcodes.expires_at > func.now()),
        ).order_by(QRcodes.qrcode_id.desc()).limit(1)
    ).scalar_one_or_none()

    if qrcode is None:
        # Retry if the randomly generated tracking code is already taken.
        alphabet = string.ascii_lowercase + string.digits
        for _ in range(10):
            tracking_code = "".join(secrets.choice(alphabet) for _ in range(7))
            taken = db.execute(
                select(QRcodes.qrcode_id).where(QRcodes.tracking_code == tracking_code)
            ).scalar_one_or_none()
            if taken is None:
                break
        else:
            raise HTTPException(status_code=503, detail="Could not allocate a tracking code")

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
        )
        db.add(qrcode)
        db.commit()
        db.refresh(qrcode)

    # A reused QR code may already have scans.
    scans = db.execute(
        select(func.count(Analytics.event_id)).where(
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
# Get a QR code
# --------------------------------------
@router.get("/{qrcode_id}", response_model=QRcodeResponse)
async def get_qrcode(
    user: user_dependency,
    db: db_dependency,
    qrcode_id: int = Path(..., ge=1),
):
    """Return one QR code owned by the authenticated user."""
    # Filter by both ID and owner so users cannot read another account's QR code.
    qrcode = db.execute(
        select(QRcodes).where(
            QRcodes.qrcode_id == qrcode_id,
            QRcodes.user_id == user.user_id,
        )
    ).scalar_one_or_none()
    if qrcode is None:
        raise HTTPException(status_code=404, detail="QR code not found")

    # Read the saved tracking path and count all scans for this QR code.
    scans = db.execute(
        select(func.count(Analytics.event_id)).where(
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
# Redirect from a QR code
# --------------------------------------
public_router = APIRouter(tags=["Public QR codes"])


@public_router.get(
    QR_CODE_PATH,
    response_class=RedirectResponse,
    status_code=status.HTTP_302_FOUND,
    responses={
        302: {"description": "Redirect to the saved destination", "headers": {
            "Location": {"schema": {"type": "string", "format": "uri"}}
        }},
        404: {"description": "Unknown QR code path"},
        410: {"description": "Inactive or expired QR code"},
    },
)
def redirect_qrcode(
    request: Request,
    db: db_dependency,
    tracking_code: str = Path(
        description="For /q/qr123 enter only qr123. Open the saved qr_code_url directly in a browser.",
        examples=["qr123"],
    ),
) -> RedirectResponse:
    """Record one scan and redirect the visitor without requiring sign-in."""
    # Match the stored path without the host or query string.
    path = QR_CODE_PATH.format(tracking_code=tracking_code)
    qrcode = db.scalar(select(QRcodes).where(QRcodes.qr_code_url == path))
    if qrcode is None:
        raise HTTPException(status_code=404, detail="QR code not found")

    now = datetime.now(timezone.utc)
    if not qrcode.is_active or (qrcode.expires_at is not None and qrcode.expires_at <= now):
        raise HTTPException(status_code=410, detail="QR code is inactive or expired")

    # Only store the referring host. Malformed optional metadata must not block a scan.
    try:
        referrer = urlsplit(request.headers.get("referer", "")).hostname
    except ValueError:
        referrer = None

    response = RedirectResponse(
        url=qrcode.original_url,
        status_code=status.HTTP_302_FOUND,
        headers={"Cache-Control": "no-store"},
    )
    db.add(Analytics(qrcode_id=qrcode.qrcode_id, event_type="scan", referrer=referrer))
    db.commit()
    return response
