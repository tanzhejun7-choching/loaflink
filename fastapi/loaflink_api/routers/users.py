from datetime import date, datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from ..models import Users
from .auth import db_dependency, user_dependency, bcrypt_context

router = APIRouter(
    prefix="/users",
    tags=["Users"]
)


# --------------------------------------
# Register a new user
# --------------------------------------
class UserRegister(BaseModel):
    username: str = Field(..., min_length=3, max_length=50, description="Username must be 3 to 50 characters without spaces or other whitespace", examples=["user1"])
    password: str = Field(..., min_length=8, max_length=72, description="Password must be 8 to 72 characters without spaces or other whitespace", examples=["user1111"])
    email: Optional[str] = Field(None, pattern=r"^[\w\.-]+@[\w\.-]+\.\w+$", description="Valid email address", examples=["user@example.com"])
    first_name: Optional[str] = Field(None, max_length=50, examples= ["Tom"])
    last_name: Optional[str] = Field(None, max_length=50, examples= ["Smith"])
    birthday: Optional[date] = Field(None, description="User's birthday in YYYY-MM-DD format", examples=["2000-10-11"])
    nationality: Optional[str] = Field(None, max_length=80, examples=["Canada"])
    bio: Optional[str] = Field(None, max_length=200, examples= ["Hey, I'm Tom."])
    phone_number: Optional[str] = Field(None, max_length=15, examples=["+14165550000"], pattern=r"^\+?[0-9\s\-()]*$")
    website: Optional[str] = Field(None, max_length=200, examples=["https://www.tomsmith.com"])
    location: Optional[str] = Field(None, max_length=100, examples=["Toronto"])

    @field_validator("username", "password", mode="before")
    @classmethod
    def reject_whitespace(cls, value):
        if isinstance(value, str) and any(char.isspace() for char in value):
            raise ValueError("Spaces and other whitespace are not allowed")
        return value


class UserProfileEditableFields(BaseModel):
    first_name: Optional[str] = Field(None, max_length=50, examples=["Tom"])
    last_name: Optional[str] = Field(None, max_length=50, examples=["Smith"])
    birthday: Optional[date] = Field(None, description="User's birthday in YYYY-MM-DD format", examples=["2000-10-11"])
    nationality: Optional[str] = Field(None, max_length=80, examples=["Canada"])
    bio: Optional[str] = Field(None, max_length=200, examples=["Hey, I'm Tom."])
    phone_number: Optional[str] = Field(None, max_length=15, examples=["+14165550000"], pattern=r"^\+?[0-9\s\-()]*$")
    website: Optional[str] = Field(None, max_length=200, examples=["https://www.tomsmith.com"])
    location: Optional[str] = Field(None, max_length=100, examples=["Toronto"])


class UserProfileFull(UserProfileEditableFields):
    user_id: int = Field(description="User ID assigned by the database.", examples=[1])
    username: str = Field(description="Read-only account name shown on the profile.", examples=["user1"])
    email: Optional[str] = Field(None, description="Email address associated with the account.", examples=["user@example.com"])


class UserProfileUpdate(UserProfileEditableFields):
    # Reject unknown fields such as user_id, username, or email.
    model_config = ConfigDict(extra="forbid")


# --------------------------------------
# Register a new user
# --------------------------------------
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
        raise HTTPException(status_code=422, detail="Password is too long. Please shorten it; non-English characters and emoji may count as more than one character.")

    query = select(Users).where(Users.username == user.username)
    existing_user = db.execute(query).scalar_one_or_none()
    
    if existing_user:
        raise HTTPException(status_code=409,
                            detail="Username already registered")

    if user.email:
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

    return UserProfileFull.model_validate(existing_user, from_attributes=True)
    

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

    return UserProfileFull.model_validate(existing_user, from_attributes=True)
