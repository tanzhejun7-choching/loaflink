import os
from fastapi import APIRouter, Depends, status, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm, OAuth2PasswordBearer
from typing import Annotated, Optional

from httpx import request
from passlib.context import CryptContext
from jose import jwt
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError

from ..database import db_dependency
from ..models import Users


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"]
    )

# ========================================================================
# Token Dependency
# ========================================================================
oauth2_bearer = OAuth2PasswordBearer(tokenUrl="auth/token", auto_error=False)
token_dependency = Annotated[str | None, Depends(oauth2_bearer)]

# ========================================================================
# User Dependency
# ========================================================================
# ---------- JWT and Password Settings ----------
SECRET_KEY = os.environ["LOAFLINK_TOKEN_SECRET"]
ALGORITHM = "HS256"

bcrypt_context = CryptContext(schemes=["bcrypt"], bcrypt__truncate_error=True)

# ---------- Authentication Data Types ----------
# Token is the response body returned by POST /auth/token.
class Token(BaseModel):
    access_token: str
    token_type: str

def authenticate_user(db: db_dependency,
                      username: str,
                      password: str) -> Users:
    user = db.query(Users).filter(Users.username == username).first()
    if (
        not user or not user.hashed_password
        or len(password.encode("utf-8")) > 72
        or not bcrypt_context.verify(password, user.hashed_password)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )
    return user

# ---------- Access Token Creation ----------
# Store the username in the JWT subject and the database ID in user_id.
def create_access_token(username: str,
                        user_id: int,
                        expires_delta: timedelta | None = None) -> str:
    encode = {"sub": username, "user_id": user_id}
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
        encode.update({"exp": expire})
    return jwt.encode(encode, SECRET_KEY, algorithm=ALGORITHM)

# ---------- Current User Dependency ----------
def get_current_user(request: Request,
                     token: token_dependency,
                     db: db_dependency) -> Users:
    # Prefer the Authorization header, then try the login cookie.
    token = token or request.cookies.get("access_token")
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing access token",
        )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        user_id: int = payload.get("user_id")
        if username is None or user_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid access token",
            )

    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access token has expired",
        )
    except jwt.JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid access token",
        )

    user = db.query(Users).filter(Users.user_id == user_id).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    return user

user_dependency = Annotated[Users, Depends(get_current_user)]

# ========================================================================
# API Endpoints
# ========================================================================

# --------------------------------------
# Register a new user
# --------------------------------------
class UserRegister(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    password: str = Field(..., min_length=8, max_length=72)
    email: Optional[str] = Field(None, pattern=r"^[\w\.-]+@[\w\.-]+\.\w+$")
    display_name: Optional[str] = Field(None, max_length=80)
    profile_picture: Optional[str] = Field(None, max_length=200)
    pronouns: Optional[str] = Field(None, max_length=40)
    first_name: Optional[str] = Field(None, max_length=50)
    last_name: Optional[str] = Field(None, max_length=50)
    birthday: Optional[datetime] = Field(None, description="User's birthday in YYYY-MM-DD format")
    nationality: Optional[str] = Field(None, max_length=80)
    bio: Optional[str] = Field(None, max_length=200)
    phone_number: Optional[str] = Field(None, max_length=15, examples=["+14165550123"], pattern=r"^\+?[0-9\s\-()]*$")
    website: Optional[str] = Field(None, max_length=200)
    location: Optional[str] = Field(None, max_length=100)


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register_user(user: UserRegister,
                        db: db_dependency) -> dict[str, str]:
    if not user.username or not user.password:
        raise HTTPException(status_code=400,
                            detail="Username and password are required")
    if len(user.username) < 3 or len(user.username) > 50:
        raise HTTPException(status_code=400,
                            detail="Username must be between 3 and 50 characters")
    if len(user.password.encode("utf-8")) > 72:
        raise HTTPException(status_code=422, detail="Password must not exceed 72 UTF-8 bytes")

    existing_user = db.query(Users).filter(Users.username == user.username).first()
    if existing_user:
        raise HTTPException(status_code=409,
                            detail="Username already registered")

    if user.email is not None:
        existing_email = db.query(Users.user_id).filter(Users.email == user.email).first()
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
# Login and Token Management
# --------------------------------------
class UserToken(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    idle_expires_at: datetime | None = None

@router.post("/token", response_model=UserToken, status_code=status.HTTP_200_OK)
async def login_for_access_token(db: db_dependency,
                                 form_data: OAuth2PasswordRequestForm = Depends()) -> UserToken:
    user = authenticate_user(db, form_data.username, form_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    access_token_expires = timedelta(minutes=30)

    access_token = create_access_token(
        username=user.username,
        user_id=user.user_id,
        expires_delta=access_token_expires
    )

    return UserToken(
        access_token=access_token,
        token_type="bearer",
        expires_in=int(access_token_expires.total_seconds())
    )

# --------------------------------------
# sign in with Google
# --------------------------------------

# --------------------------------------
# sign out
# --------------------------------------
@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout() -> None:
    ...

# --------------------------------------
# Change password
# --------------------------------------
class ChangePasswordRequest(BaseModel):
    old_password: str = Field(..., min_length=8, max_length=72)
    new_password: str = Field(..., min_length=8, max_length=72)

@router.put("/change-password", status_code=status.HTTP_200_OK)
async def change_password(request: ChangePasswordRequest,
                          user: user_dependency,
                          db: db_dependency) -> dict[str, str]:
    existing_user = db.query(Users).filter(Users.user_id == user.user_id).first()
    if not existing_user:
        raise HTTPException(status_code=404,
                            detail="User not found")

    if not bcrypt_context.verify(request.old_password, existing_user.hashed_password):
        raise HTTPException(status_code=401,
                            detail="Old password is incorrect")

    if len(request.new_password.encode("utf-8")) > 72:
        raise HTTPException(status_code=422,
                            detail="New password must not exceed 72 UTF-8 bytes")

    if request.old_password == request.new_password:
        raise HTTPException(status_code=400,
                            detail="New password must be different from the old password")

    existing_user.hashed_password = bcrypt_context.hash(request.new_password)
    db.commit()

    return {"message": "Password changed successfully"}
