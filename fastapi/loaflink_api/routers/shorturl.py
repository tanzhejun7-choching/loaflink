import datetime
import secrets
import string
from enum import Enum
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, HTTPException, Path, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from typing import Optional

from .auth import db_dependency, user_dependency
from ..models import Analytics, ShortCodeRegistry, ShortUrls, ShortUrlUsers


router = APIRouter(
    prefix="/short-links",
    tags=["Short Links"]
)


# --------------------------------------
# Create short URL
# --------------------------------------
class PathStyle(str, Enum):
    automatic = "automatic"
    title = "title"
    destination = "destination"
    custom = "custom"

class CopyFormat(str, Enum):
    link = "link"
    title_link = "title-link"

class ShortlinkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    original_url: str
    title: Optional[str] = Field(
        default=None,
        max_length=64,
        examples=[None],
        description="Optional title. Leave null when no title is needed.",
    )
    path_style: PathStyle = PathStyle.automatic
    # Usually omitted; required only when path_style is "custom".
    custom_path: str | None = Field(
        default=None,
        max_length=64,
        examples=[None, "my-website"],
        description="Leave null for automatic/title/destination styles; required for custom.",
    )
    copy_format: CopyFormat = CopyFormat.link
    # Optional domain; null keeps the generated link on the shared /loaflink path.
    domain: str | None = Field(
        default=None,
        max_length=253,
        examples=[None],
        description="Optional custom domain. Leave null to use /loaflink/{short_code}.",
    )

    @field_validator("original_url")
    @classmethod
    def validate_original_url(cls, value: str) -> str:
        value = value.strip()
        parts = urlsplit(value)
        if (parts.scheme not in {"http", "https"} or not parts.hostname
                or parts.username is not None or parts.password is not None):
            raise ValueError("Enter an absolute HTTP or HTTPS URL without embedded credentials")
        return value

    @model_validator(mode="after")
    def validate_custom_path(self):
        if self.path_style == PathStyle.custom:
            if self.custom_path is None or not self.custom_path.strip():
                raise ValueError("custom_path is required for custom path_style")
        elif self.custom_path is not None:
            raise ValueError("custom_path is only allowed when path_style is custom")
        return self


class ShortlinkResponse(ShortlinkCreate):
    model_config = ConfigDict(from_attributes=True)

    shortlink_id: int
    short_link: str
    short_code: str
    created_at: datetime.datetime
    created_by_user_id: int | None



@router.post("/create", response_model=ShortlinkResponse,status_code=status.HTTP_201_CREATED)
async def create_short_url(user: user_dependency,
                       db:db_dependency,
                       request:ShortlinkCreate):

    # Automatic links reuse by destination; customized links reuse by full configuration.
    existing_query = select(ShortUrls).where(
        ShortUrls.original_url == request.original_url,
        ShortUrls.is_active.is_(True),
    )
    if request.path_style == PathStyle.automatic:
        existing_query = existing_query.where(ShortUrls.path_style == PathStyle.automatic)
    else:
        existing_query = existing_query.where(
            ShortUrls.path_style == request.path_style,
            ShortUrls.domain == request.domain,
            ShortUrls.custom_path == request.custom_path,
            ShortUrls.title == request.title,
            ShortUrls.copy_format == request.copy_format,
        )
    link = db.execute(existing_query).scalar_one_or_none()

    try:
        if link is None:
            # Generate a random code or derive a readable ending from the selected style.
            if request.path_style == PathStyle.custom:
                short_code = request.custom_path.strip()
            elif request.path_style == PathStyle.title:
                short_code = (request.title or "").strip().lower().replace(" ", "-")
            elif request.path_style == PathStyle.destination:
                destination_host = urlsplit(request.original_url).hostname or "link"
                short_code = destination_host.removeprefix("www.").split(".")[0].lower()
            else:
                alphabet = string.ascii_lowercase + string.digits
                short_code = "".join(secrets.choice(alphabet) for _ in range(7))

            if request.path_style in {PathStyle.title, PathStyle.destination}:
                # Keep only URL-safe ASCII slug characters and cap code length.
                short_code = "".join(
                    char if char.isalnum() or char in "-_" else "-"
                    for char in short_code
                ).strip("-")[:64]
                if not short_code:
                    short_code = "".join(
                        secrets.choice(string.ascii_lowercase + string.digits)
                        for _ in range(7)
                    )

            # The public code is the full route path, including the product prefix.
            public_code = f"loaflink/{short_code}"
            code_path = quote(public_code, safe="/-._~")
            if request.domain:
                domain = request.domain.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
                short_link = f"https://{domain}/{code_path}"
            else:
                # Keep the public URL short and independent of the account using it.
                short_link = f"/{code_path}"
            link = ShortUrls(
                created_by_user_id=user.user_id,
                original_url=request.original_url,
                short_code=public_code,
                short_link=short_link,
                domain=request.domain,
                path_style=request.path_style.value,
                custom_path=request.custom_path.strip() if request.custom_path else None,
                title=request.title.strip() if request.title else None,
                copy_format=request.copy_format.value,
            )
            db.add(link)
            # Flush assigns the record ID and can raise on a code already in use.
            db.flush()
            db.add(ShortCodeRegistry(short_code=public_code, shortlink_id=link.shortlink_id))
        else:
            # Reuse the current public ending belonging to the shared link record.
            short_code = db.execute(
                select(ShortCodeRegistry.short_code).where(
                    ShortCodeRegistry.shortlink_id == link.shortlink_id,
                    ShortCodeRegistry.retired_at.is_(None),
                )
            ).scalar_one_or_none()
            if short_code is None:
                raise HTTPException(status_code=409, detail="This short link has no active code")
            if link.short_code != short_code:
                link.short_code = short_code

        # Every user who creates or reuses the link gets their own association row.
        if db.get(ShortUrlUsers, (user.user_id, link.shortlink_id)) is None:
            db.add(ShortUrlUsers(user_id=user.user_id, shortlink_id=link.shortlink_id))

        db.commit()
    except IntegrityError:
        # Code conflicts can happen during flush or commit, including concurrent creates.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The requested short code or link configuration is already in use.",
        )

    db.refresh(link)
    # `created_by_user_id` belongs to the saved link; the caller's `user_id` is
    # represented separately by the short_url_users association row.
    response_data = {
        field_name: getattr(link, field_name)
        for field_name in ShortlinkResponse.model_fields
        if hasattr(link, field_name)
    }
    response_data.update(
        short_code=(
            short_code
            if short_code.startswith("loaflink/")
            else f"loaflink/{short_code}"
        ),
    )
    return ShortlinkResponse.model_validate(response_data)


# --------------------------------------
# Get a short URL
# --------------------------------------
class ShortlinkDetail(ShortlinkResponse):
    title: str | None = Field(default=None, max_length=80)
    clicks: int = Field(ge=0)
    is_active: bool
    expires_at: datetime.datetime | None


@router.get("/{shortlink_id}/detail", response_model=ShortlinkDetail)
def get_short_url(
    user: user_dependency,
    db: db_dependency,
    shortlink_id: int = Path(..., ge=1),
):
    """Read a saved short link without following it or recording a click."""
    # Both the creator and users who reused the link have an association row.
    link = db.execute(
        select(ShortUrls)
        .join(ShortUrlUsers, ShortUrlUsers.shortlink_id == ShortUrls.shortlink_id)
        .where(
            ShortUrls.shortlink_id == shortlink_id,
            ShortUrlUsers.user_id == user.user_id,
        )
    ).scalar_one_or_none()
    if link is None:
        raise HTTPException(status_code=404, detail="Short link not found")

    # Older records may only have a code in the registry or lack the public prefix.
    short_code = link.short_code
    if not short_code:
        short_code = db.scalar(
            select(ShortCodeRegistry.short_code).where(
                ShortCodeRegistry.shortlink_id == shortlink_id,
                ShortCodeRegistry.retired_at.is_(None),
            )
        )
    if not short_code or not link.short_link:
        raise HTTPException(status_code=409, detail="Short link is missing its public code or URL")
    if not short_code.startswith("loaflink/"):
        short_code = f"loaflink/{short_code}"

    # Clicks belong to the shared link across all associated accounts.
    clicks = db.scalar(
        select(func.count(Analytics.event_id)).where(
            Analytics.shortlink_id == shortlink_id,
            Analytics.event_type == "click",
        )
    )
    return ShortlinkDetail(
        shortlink_id=link.shortlink_id,
        created_by_user_id=link.created_by_user_id,
        original_url=link.original_url,
        short_link=link.short_link,
        short_code=short_code,
        title=link.title,
        path_style=link.path_style,
        custom_path=link.custom_path,
        copy_format=link.copy_format,
        domain=link.domain,
        clicks=clicks,
        is_active=link.is_active,
        expires_at=link.expires_at,
        created_at=link.created_at,
    )


# --------------------------------------
# Redirect from a short link
# --------------------------------------

public_router = APIRouter(tags=["Redirect"])

@public_router.get("/{short_code:path}")
async def redirect_short_link(short_code: str, request: Request, db: db_dependency):
    """Record a successful click and redirect to the saved destination."""
    # The path parameter is the complete public code, such as "loaflink/vq52d9b".
    full_short_code = short_code.strip("/")
    link = db.execute(
        select(ShortUrls)
        .join(ShortCodeRegistry, ShortCodeRegistry.shortlink_id == ShortUrls.shortlink_id)
        .where(
            ShortCodeRegistry.short_code == full_short_code,
            ShortCodeRegistry.retired_at.is_(None),
        )
    ).scalar_one_or_none()

    # Support links created before short_code began storing the full public path.
    if link is None:
        link = db.execute(
            select(ShortUrls)
            .join(ShortCodeRegistry, ShortCodeRegistry.shortlink_id == ShortUrls.shortlink_id)
            .where(
                ShortCodeRegistry.short_code == full_short_code.removeprefix("loaflink/"),
                ShortCodeRegistry.retired_at.is_(None),
            )
        ).scalar_one_or_none()

    if link is None:
        raise HTTPException(status_code=404, detail="Short link not found")

    now = datetime.datetime.now(datetime.timezone.utc)
    if not link.is_active or (link.expires_at is not None and link.expires_at <= now):
        raise HTTPException(status_code=410, detail="Short link is no longer active")

    # Save the click before redirecting so analytics are recorded reliably.
    db.add(
        Analytics(
            shortlink_id=link.shortlink_id,
            event_type="click",
            referrer=request.headers.get("referer"),
            browser=request.headers.get("user-agent"),
        )
    )
    db.commit()
    return RedirectResponse(url=link.original_url, status_code=status.HTTP_302_FOUND)



# --------------------------------------
# Delete a saved short link
# --------------------------------------

class ShortlinkDeleteResponse(BaseModel):
    message: str

@router.delete("/{shortlink_id}/delete", response_model=ShortlinkDeleteResponse, status_code=status.HTTP_200_OK)
def delete_short_link(
    user: user_dependency,
    db: db_dependency,
    shortlink_id: int = Path(
        ...,
        ge=1,
        description=(
            "Only the creator can delete a custom short link. "
            "Automatically generated short links cannot be deleted."
        ),
    ),
) -> ShortlinkDeleteResponse:
    """Delete a custom short link created by the signed-in user."""
    # Require both custom style and original ownership for deletion.
    shortlink = db.execute(
        select(ShortUrls)
        .where(
            ShortUrls.shortlink_id == shortlink_id,
            ShortUrls.created_by_user_id == user.user_id,
            ShortUrls.path_style == PathStyle.custom.value,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if shortlink is None:
        # Do not reveal whether another user's short link exists.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Custom short link not found or not deletable by this user.",
        )

    # Retire the current code before deleting its link; the registry keeps it reserved.
    current_code = db.execute(
        select(ShortCodeRegistry).where(
            ShortCodeRegistry.shortlink_id == shortlink_id,
            ShortCodeRegistry.retired_at.is_(None),
        )
    ).scalar_one_or_none()
    if current_code is not None:
        current_code.retired_at = datetime.datetime.now(datetime.timezone.utc)

    # Database foreign-key actions remove account associations and click analytics.
    db.delete(shortlink)
    db.commit()

    return ShortlinkDeleteResponse(
        message=(
            f"Custom short link {shortlink.short_link} was successfully deleted "
            f"by creator {user.username}."
        )
    )
