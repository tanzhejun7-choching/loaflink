from datetime import date

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field
from typing import Annotated, Optional
from datetime import datetime, timezone
from sqlalchemy import select

from ..models import Users
from .auth import db_dependency, user_dependency, bcrypt_context

router = APIRouter(
    prefix="/users",
    tags=["Users"]
)

# ========================================================================
# API Endpoints
# ========================================================================

# --------------------------------------
# Register a new user
# --------------------------------------
class UserRegister(BaseModel):
    username: str = Field(..., min_length=3, max_length=50, description="Username must be between 3 and 50 characters")
    password: str = Field(..., min_length=8, max_length=72, description="Password must be between 8 and 72 characters")
    email: Optional[str] = Field(None, pattern=r"^[\w\.-]+@[\w\.-]+\.\w+$", description="Valid email address")
    display_name: Optional[str] = Field(None, max_length=80, description="Display name for the user")
    profile_picture: Optional[str] = Field(None, max_length=200, description="URL to the user's profile picture")
    pronouns: Optional[str] = Field(None, max_length=40, description="User's preferred pronouns")
    first_name: Optional[str] = Field(None, max_length=50)
    last_name: Optional[str] = Field(None, max_length=50)
    birthday: Optional[datetime] = Field(None, description="User's birthday in YYYY-MM-DD format")
    nationality: Optional[str] = Field(None, max_length=80)
    bio: Optional[str] = Field(None, max_length=200)
    phone_number: Optional[str] = Field(None, max_length=15, examples=["+14165550000"], pattern=r"^\+?[0-9\s\-()]*$")
    website: Optional[str] = Field(None, max_length=200)
    location: Optional[str] = Field(None, max_length=100)


class UserProfileEditableFields(BaseModel):
    display_name: str | None = Field(..., max_length=80)
    profile_picture: str | None = Field(..., max_length=200)
    pronouns: str | None = Field(..., max_length=40)
    first_name: str | None = Field(..., max_length=50)
    last_name: str | None = Field(..., max_length=50)
    birthday: date | None
    nationality: str | None = Field(..., max_length=80)
    bio: str | None = Field(..., max_length=500)
    phone_number: str | None = Field(..., max_length=15)
    website: str | None = Field(..., max_length=255)
    location: str | None = Field(..., max_length=120)


class UserProfileFull(UserProfileEditableFields):
    user_id: int
    username: str
    email: Optional[str] = None


class UserProfileUpdate(UserProfileEditableFields):
    # Reject unknown fields such as user_id, username, or email.
    model_config = ConfigDict(extra="forbid")


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register_user(user: UserRegister,
                        db: db_dependency) -> dict[str, str]:
    if not user.username or not user.password:
        raise HTTPException(status_code=400,
                            detail="Username and password are both required")
    if len(user.username) < 3 or len(user.username) > 50:
        raise HTTPException(status_code=400,
                            detail="Username must be between 3 and 50 characters")
    if len(user.password.encode("utf-8")) > 72:
        raise HTTPException(status_code=422, detail="Password must not exceed 72 UTF-8 bytes")

    query = select(Users).where(Users.username == user.username)
    existing_user = db.execute(query).scalar_one_or_none()
    
    if existing_user:
        raise HTTPException(status_code=409,
                            detail="Username already registered")

    if user.email is not None:
        query = select(Users).where(Users.email == user.email)
        existing_email = db.execute(query).scalar_one_or_none()
        if existing_email:
            raise HTTPException(status_code=409, detail="Email already registered")

    new_user = Users(
        **user.model_dump(exclude={"password"}),
        hashed_password=bcrypt_context.hash(user.password),
        created_at=datetime.now(timezone.utc)
    )

    db.add(new_user)
    db.commit()

    return {"message": f"User {user.username} registered successfully"}



# --------------------------------------
# Get my profile
# --------------------------------------
@router.get("/my-profile", response_model=UserProfileFull)
async def get_my_profile(user: user_dependency,
                         db: db_dependency) -> UserProfileFull:
    query = select(Users).where(Users.user_id == user.user_id)
    existing_user = db.execute(query).scalar_one_or_none()
    
    if not existing_user:
        raise HTTPException(status_code=404, 
                            detail="User not found")
    

    
    return UserProfileFull(
        user_id=existing_user.user_id,
        username=existing_user.username,
        email=existing_user.email,
        display_name=existing_user.display_name,
        profile_picture=existing_user.profile_picture,
        pronouns=existing_user.pronouns,
        first_name=existing_user.first_name,
        last_name=existing_user.last_name,
        birthday=existing_user.birthday,
        nationality=existing_user.nationality,
        bio=existing_user.bio,
        phone_number=existing_user.phone_number,
        website=existing_user.website,
        location=existing_user.location
    )
    

# --------------------------------------
# Update my profile
# --------------------------------------
@router.put("/my-profile", response_model=UserProfileFull, status_code=status.HTTP_200_OK)
async def update_my_profile(updated_user: UserProfileUpdate,
                            user: user_dependency,
                            db: db_dependency) -> UserProfileFull:
    query = select(Users).where(Users.user_id == user.user_id)
    existing_user = db.execute(query).scalar_one_or_none()
    
    if not existing_user:
        raise HTTPException(status_code=404, 
                            detail="User not found")
    
    # Update fields
    for field, value in updated_user.model_dump(exclude_unset=True).items():
        setattr(existing_user, field, value)
    
    db.commit()
    db.refresh(existing_user)

    return UserProfileFull(
        user_id=existing_user.user_id,
        username=existing_user.username,
        email=existing_user.email,
        display_name=existing_user.display_name,
        profile_picture=existing_user.profile_picture,
        pronouns=existing_user.pronouns,
        first_name=existing_user.first_name,
        last_name=existing_user.last_name,
        birthday=existing_user.birthday,
        nationality=existing_user.nationality,
        bio=existing_user.bio,
        phone_number=existing_user.phone_number,
        website=existing_user.website,
        location=existing_user.location
    )
