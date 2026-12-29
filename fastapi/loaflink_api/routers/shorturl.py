import datetime
import secrets
import string
from enum import Enum
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, HTTPException, Path, Query, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from typing import Literal, Optional

from .auth import db_dependency, user_dependency
from ..models import Analytics, ShortCodeRegistry, ShortUrls, ShortUrlUsers


# Canonical public host used for shareable short links when no custom domain is set.
DEFAULT_SHORT_LINK_ORIGIN = "https://loaflinks.ca"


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

    original_url: str = Field(examples=["https://example.com/about"])
    title: Optional[str] = Field(
        default=None,
        max_length=64,
        examples=["About Us"],
        description="Optional title. Leave null when no title is needed.",
    )
    path_style: PathStyle = Field(
        default=PathStyle.automatic,
        examples=["automatic", "title", "destination", "custom"],
        description="Choose one path style. Custom requires custom_path.",
    )
    # Usually omitted; required only when path_style is "custom".
    custom_path: str | None = Field(
        default=None,
        max_length=64,
        examples=[None, "my-website"],
        description="Leave null for automatic/title/destination styles; required for custom.",
    )
    copy_format: CopyFormat = Field(
        default=CopyFormat.link,
        examples=["link", "title-link"],
        description="Choose one copy format.",
    )
    # Optional custom host; null uses LoafLink's canonical public host.
    domain: str | None = Field(
        default=None,
        max_length=253,
        examples=[None],
        description="Optional custom hostname. Leave null to use https://loaflinks.ca.",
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


def build_short_link(public_code: str, domain: str | None) -> str:
    """Build a directly usable URL from the saved public code."""
    code_path = quote(normalize_short_code(public_code), safe="/-._~")
    if domain:
        clean_domain = (
            domain.strip()
            .removeprefix("https://")
            .removeprefix("http://")
            .rstrip("/")
        )
        if clean_domain:
            return f"https://{clean_domain}/{code_path}"

    return f"{DEFAULT_SHORT_LINK_ORIGIN}/{code_path}"


def normalize_short_code(short_code: str) -> str:
    """Return the code without the old product-name path prefix."""
    return short_code.strip("/").removeprefix("loaflink/")


class ShortlinkResponse(ShortlinkCreate):
    model_config = ConfigDict(from_attributes=True)

    shortlink_id: int = Field(examples=[42])
    short_link: str = Field(examples=["https://loaflinks.ca/ab12cd3"])
    short_code: str = Field(examples=["ab12cd3"])
    created_at: datetime.datetime = Field(examples=["2026-01-01T12:00:00Z"])
    created_by_user_id: int | None = Field(examples=[1])
    upload_type: Literal["single", "batch"] = Field(
        examples=["single", "batch"],
        description="How this resource was first created. Reused resources keep their original value.",
    )


# --------------------------------------
# Create a short URL
# --------------------------------------
@router.post("/create", response_model=ShortlinkResponse,status_code=status.HTTP_201_CREATED)
async def create_short_url(user: user_dependency,
                       db:db_dependency,
                       request:ShortlinkCreate):
    return await create_short_url_with_source(user, db, request, "single")


async def create_short_url_with_source(
    user: user_dependency,
    db: db_dependency,
    request: ShortlinkCreate,
    upload_type: str,
    return_created: bool = False,
):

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
    created = link is None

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

            # Keep only the code in storage; the public domain identifies the product.
            public_code = normalize_short_code(short_code)
            short_link = build_short_link(
                public_code,
                request.domain,
            )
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
                upload_type=upload_type,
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

        # Rebuild from the canonical code so reused records also return a complete URL.
        public_code = normalize_short_code(link.short_code or short_code)
        link.short_link = build_short_link(
            public_code,
            link.domain,
        )

        # ADDED: Track this caller's saved link separately from the shared short_urls row.
        # The composite key prevents duplicates; the database fills created_at on insert.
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
    response_data.update(short_code=normalize_short_code(link.short_code or short_code))
    result = ShortlinkResponse.model_validate(response_data)
    return (result, created) if return_created else result

# ----------------------------------------------
# Get all short links saved by the current user
# ----------------------------------------------

class ShortlinkDetail(ShortlinkResponse):
    title: str | None = Field(default=None, max_length=80, examples=["About Us"])
    clicks: int = Field(ge=0, examples=[0])
    is_active: bool = Field(examples=[True])
    expires_at: datetime.datetime | None = Field(examples=[None])


class ShortlinkListResponse(BaseModel):
    page: int = Field(examples=[1])
    limit: int = Field(examples=[20])
    total: int = Field(examples=[1])
    items: list[ShortlinkDetail]


@router.get(
    "/all/detail",
    status_code=status.HTTP_200_OK,
    response_model=ShortlinkListResponse,
)
def get_all_shortlinks(
    user: user_dependency,
    db: db_dependency,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
) -> ShortlinkListResponse:

    click_counts = (
        select(
            Analytics.shortlink_id.label("shortlink_id"),
            func.count(Analytics.event_id).label("clicks"),
        )
        .where(Analytics.event_type == "click")
        .group_by(Analytics.shortlink_id)
        .subquery()
    )
    total = db.scalar(
        select(func.count(ShortUrls.shortlink_id))
        .join(ShortUrlUsers, ShortUrlUsers.shortlink_id == ShortUrls.shortlink_id)
        .where(ShortUrlUsers.user_id == user.user_id)
    ) or 0

    rows = db.execute(
        select(ShortUrls, func.coalesce(click_counts.c.clicks, 0))
        .join(ShortUrlUsers, ShortUrlUsers.shortlink_id == ShortUrls.shortlink_id)
        .outerjoin(click_counts, click_counts.c.shortlink_id == ShortUrls.shortlink_id)
        .where(ShortUrlUsers.user_id == user.user_id)
        .order_by(ShortUrls.created_at.desc(), ShortUrls.shortlink_id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
    ).all()

    # Fetch fallback codes in one query for legacy links missing short_urls.short_code.
    shortlink_ids = [link.shortlink_id for link, _ in rows]
    registry_codes = db.execute(
        select(ShortCodeRegistry.shortlink_id, ShortCodeRegistry.short_code).where(
            ShortCodeRegistry.shortlink_id.in_(shortlink_ids),
            ShortCodeRegistry.retired_at.is_(None),
        )
    ).all()
    codes_by_link_id = {shortlink_id: code for shortlink_id, code in registry_codes}

    response_items = []
    for link, clicks in rows:
        # Prefer the saved field and use the registry for legacy records only.
        short_code = link.short_code or codes_by_link_id.get(link.shortlink_id)
        if not short_code or not link.short_link:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Short link {link.shortlink_id} is missing its public code or URL",
            )
        short_code = normalize_short_code(short_code)

        # Validate ORM fields, then add the count and other detail-only fields.
        response_data = ShortlinkCreate.model_validate(
            link,
            from_attributes=True,
        ).model_dump()
        response_data.update(
            shortlink_id=link.shortlink_id,
            # Return the canonical absolute URL even for rows saved before this change.
            short_link=build_short_link(short_code, link.domain),
            short_code=short_code,
            created_at=link.created_at,
            created_by_user_id=link.created_by_user_id,
            clicks=clicks,
            is_active=link.is_active,
            expires_at=link.expires_at,
        )
        response_items.append(ShortlinkDetail(**response_data))

    return ShortlinkListResponse(
        page=page,
        limit=limit,
        total=total,
        items=response_items,
    )

# --------------------------------------
# Get a short URL
# --------------------------------------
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

    # Older rows may keep the former product-name prefix in their stored code.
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
    short_code = normalize_short_code(short_code)

    # Clicks belong to the shared link across all associated accounts.
    clicks = db.scalar(
        select(func.count(Analytics.event_id)).where(
            Analytics.shortlink_id == shortlink_id,
            Analytics.event_type == "click",
        )
    )
    # Convert the SQLAlchemy object to validated response fields, then add GET-only data.
    response_data = ShortlinkCreate.model_validate(link, from_attributes=True).model_dump()
    response_data.update(
        shortlink_id=link.shortlink_id,
        # Return the canonical absolute URL even for rows saved before this change.
        short_link=build_short_link(short_code, link.domain),
        short_code=short_code,
        created_at=link.created_at,
        created_by_user_id=link.created_by_user_id,
        clicks=clicks or 0,
        is_active=link.is_active,
        expires_at=link.expires_at,
    )
    return ShortlinkDetail(**response_data)

# --------------------------------------
# Redirect from a short link
# --------------------------------------

public_router = APIRouter(tags=["Redirect"])

@public_router.get("/{short_code:path}")
async def redirect_short_link(short_code: str, request: Request, db: db_dependency):
    """Record a successful click and redirect to the saved destination."""
    # The path parameter is only the public code, such as "vq52d9b".
    full_short_code = short_code.strip("/")
    link = db.execute(
        select(ShortUrls)
        .join(ShortCodeRegistry, ShortCodeRegistry.shortlink_id == ShortUrls.shortlink_id)
        .where(
            ShortCodeRegistry.short_code == full_short_code,
            ShortCodeRegistry.retired_at.is_(None),
        )
    ).scalar_one_or_none()

    # Keep old URLs working when their database code still has the former prefix.
    if link is None:
        link = db.execute(
            select(ShortUrls)
            .join(ShortCodeRegistry, ShortCodeRegistry.shortlink_id == ShortUrls.shortlink_id)
            .where(
                ShortCodeRegistry.short_code == f"loaflink/{full_short_code}",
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
    message: str = Field(examples=["Custom short link https://loaflinks.ca/menu was successfully deleted by creator user1."])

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
