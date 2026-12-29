import os
from dataclasses import dataclass
from fastapi import APIRouter, Depends, Query, status, HTTPException, Request, Response
from fastapi.security import OAuth2PasswordRequestForm, OAuth2PasswordBearer
from typing import Annotated

from passlib.context import CryptContext
from jose import jwt
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from google.auth.exceptions import GoogleAuthError
from google.oauth2 import id_token as google_id_token
from google.auth.transport.requests import Request as GoogleRequest

from ..database import db_dependency
from ..models import AccountSessions, Users


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"]
    )

# ========================================================================
# Token Dependency
# ========================================================================
oauth2_bearer = OAuth2PasswordBearer(tokenUrl="auth/token", auto_error=False)
token_dependency = Annotated[str | None, Depends(oauth2_bearer)]

# ---------- JWT and Password Settings ----------
SECRET_KEY = os.environ["LOAFLINK_TOKEN_SECRET"]
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID")
ALGORITHM = "HS256"
SESSION_LIFETIME = timedelta(days=30)

bcrypt_context = CryptContext(schemes=["bcrypt"], bcrypt__truncate_error=True)

# ---------- Authentication Data Types ----------
# Token is the response body returned by POST /auth/token.
class Token(BaseModel):
    access_token: str = Field(examples=["your-access-token"])
    token_type: str = Field(examples=["bearer"])

def authenticate_user(db: db_dependency,
                      username: str,
                      password: str) -> Users:
    
    query = select(Users).where(Users.username == username)
    existing_user = db.execute(query).scalar_one_or_none()
    
    if (
        not existing_user or not existing_user.hashed_password
        or len(password.encode("utf-8")) > 72
        or not bcrypt_context.verify(password, existing_user.hashed_password)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )
    return existing_user

# ---------- Access Token Creation ----------
# Store the username in the JWT subject and the database ID in user_id.
def create_access_token(username: str,
                        user_id: int,
                        session_id: UUID,
                        expires_delta: timedelta | None = None) -> str:
    encode = {"sub": username, "user_id": user_id, "sid": str(session_id)}
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
        encode.update({"exp": expire})
    return jwt.encode(encode, SECRET_KEY, algorithm=ALGORITHM)

# --------------------------------------
# Login and Token Management
# --------------------------------------
class UserToken(BaseModel):
    access_token: str = Field(examples=["your-access-token"])
    token_type: str = Field("bearer", examples=["bearer"])
    expires_in: int = Field(examples=[2592000])


def issue_account_token(db, user: Users) -> UserToken:
    now = datetime.now(timezone.utc)
    session_id = uuid4()
    account_session = AccountSessions(
        session_id=session_id,
        user_id=user.user_id,
        expires_at=now + SESSION_LIFETIME,
    )
    db.add(account_session)
    db.commit()

    access_token = create_access_token(
        username=user.username,
        user_id=user.user_id,
        session_id=session_id,
        expires_delta=SESSION_LIFETIME,
    )
    return UserToken(
        access_token=access_token,
        token_type="bearer",
        expires_in=int(SESSION_LIFETIME.total_seconds()),
    )

@router.post("/token", response_model=UserToken, status_code=status.HTTP_200_OK)
async def login_for_access_token(db: db_dependency,
                                 form_data: OAuth2PasswordRequestForm = Depends()) -> UserToken:
    user = authenticate_user(db, form_data.username, form_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    return issue_account_token(db, user)

# ---------- Current Session Dependency ----------
@dataclass
class AuthenticatedSession:
    user: Users
    session: AccountSessions


def get_current_session(request: Request,
                        token: token_dependency,
                        db: db_dependency) -> AuthenticatedSession:
    # Prefer the Authorization header, then try the login cookie.
    token = token or request.cookies.get("access_token")
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing access token, please login first.",
        )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        user_id: int = payload.get("user_id")
        session_id: str = payload.get("sid")
        if username is None or user_id is None or session_id is None:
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

    try:
        parsed_session_id = UUID(session_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Invalid access token")

    session = db.get(AccountSessions, parsed_session_id)
    now = datetime.now(timezone.utc)
    if (session is None or session.user_id != user_id or session.revoked_at is not None
            or session.expires_at <= now):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Invalid or expired session")

    query = select(Users).where(Users.user_id == user_id)
    existing_user = db.execute(query).scalar_one_or_none()

    if existing_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    return AuthenticatedSession(user=existing_user, session=session)


authenticated_session_dependency = Annotated[
    AuthenticatedSession, Depends(get_current_session)
]


def get_current_user(auth: authenticated_session_dependency) -> Users:
    return auth.user

user_dependency = Annotated[Users, Depends(get_current_user)]



# --------------------------------------
# sign in with Google
# --------------------------------------
class GoogleSignInRequest(BaseModel):
    id_token: str = Field(..., min_length=1, examples=["your-google-id-token"])
    username: str | None = Field(None, min_length=3, max_length=50, examples=["user1"])


class GoogleUserResponse(BaseModel):
    user_id: int = Field(examples=[1])
    username: str = Field(examples=["user1"])
    email: str | None = Field(examples=["user@gmail.com"])
    is_verified: bool = Field(examples=[True])
    created_at: datetime = Field(examples=["2026-01-01T12:00:00Z"])


class GoogleSignInResponse(UserToken):
    user: GoogleUserResponse


@router.post("/google", response_model=GoogleSignInResponse)
async def sign_in_with_google(body: GoogleSignInRequest,
                              response: Response,
                              db: db_dependency) -> GoogleSignInResponse:
    if not GOOGLE_CLIENT_ID:
        raise HTTPException(503, "Google sign-in is not configured")

    try:
        claims = google_id_token.verify_oauth2_token(
            body.id_token, GoogleRequest(), GOOGLE_CLIENT_ID
        )
    except (ValueError, GoogleAuthError):
        raise HTTPException(401, "Invalid Google ID token")

    google_sub, email = claims.get("sub"), claims.get("email")
    if not google_sub or not email or claims.get("email_verified") is not True:
        raise HTTPException(401, "Google account must have a verified email")

    user_query = select(Users).where(
        Users.auth_provider == "google", Users.auth_provider_id == google_sub
    )
    user = db.execute(user_query).scalar_one_or_none()
    created = user is None

    if user is None:
        if db.execute(select(Users.user_id).where(Users.email == email)).scalar_one_or_none():
            raise HTTPException(409, "Email belongs to an existing account; link Google while signed in")
        if not body.username or any(char.isspace() for char in body.username):
            raise HTTPException(422, "A username without spaces or other whitespace is required for first-time Google sign-in")
        if db.execute(select(Users.user_id).where(Users.username == body.username)).scalar_one_or_none():
            raise HTTPException(409, "Username already registered")

        user = Users(username=body.username, email=email, auth_provider="google",
                     auth_provider_id=google_sub, is_verified=True)
        db.add(user)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "Google account, email, or username is already registered")

    if not user.is_active:
        raise HTTPException(401, "Account is inactive")

    token = issue_account_token(db, user)
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return GoogleSignInResponse(
        **token.model_dump(),
        user=GoogleUserResponse.model_validate(user, from_attributes=True),
    )


# --------------------------------------
# sign out
# --------------------------------------
@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(auth: authenticated_session_dependency,
                 db: db_dependency) -> Response:
    """Revoke this account session; the client should also clear local credentials."""
    auth.session.revoked_at = datetime.now(timezone.utc)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------
# Change password
# --------------------------------------
class ChangePasswordRequest(BaseModel):
    old_password: str = Field(..., min_length=8, max_length=72, examples=["OldPass123!"])
    new_password: str = Field(..., min_length=8, max_length=72, description="New password must not contain spaces or other whitespace", examples=["NewPass456!"])

    @field_validator("new_password", mode="before")
    @classmethod
    def reject_whitespace(cls, value):
        if isinstance(value, str) and any(char.isspace() for char in value):
            raise ValueError("Spaces and other whitespace are not allowed")
        return value

@router.put("/change-password", status_code=status.HTTP_200_OK)
async def change_password(request: ChangePasswordRequest,
                          user: user_dependency,
                          db: db_dependency) -> dict[str, str]:
    query = select(Users).where(Users.user_id == user.user_id)
    existing_user = db.execute(query).scalar_one_or_none()
    
    if not existing_user:
        raise HTTPException(status_code=404,
                            detail="User not found")

    if not bcrypt_context.verify(request.old_password, existing_user.hashed_password):
        raise HTTPException(status_code=401,
                            detail="Old password is incorrect")

    if len(request.new_password.encode("utf-8")) > 72:
        raise HTTPException(status_code=422,
                            detail="New password is too long. Please shorten it; non-English characters and emoji may count as more than one character.")

    if request.old_password == request.new_password:
        raise HTTPException(status_code=400,
                            detail="New password must be different from the old password")

    existing_user.hashed_password = bcrypt_context.hash(request.new_password)
    db.commit()

    return {"message": "Password changed successfully"}


# PENDING: Implement password reset functionality
# # --------------------------------------
# # Request a password reset
# # --------------------------------------
# @router.post("/request-password-reset", status_code=status.HTTP_200_OK)
# async def request_password_reset(db: db_dependency,
#                                  email: str = Query(..., pattern=r"^[\w\.-]+@[\w\.-]+\.\w+$", description="Valid email address")) -> dict[str, str]:
#     query = select(Users).where(Users.email == email)
#     existing_user = db.execute(query).scalar_one_or_none()
#
#     if not existing_user:
#         raise HTTPException(status_code=404,
#                             detail="User with this email not found")
#
#     # Here you would generate a reset token and send it via email.
#     # For demonstration purposes, we'll just return a success message.
#     return {"message": "Password reset request received. Please check your email for further instructions."}


# # --------------------------------------
# # Reset my password
# # --------------------------------------
# class ResetPasswordRequest(BaseModel):
#     reset_token: str = Field(..., description="Reset token sent to the user's email")
#     new_password: str = Field(..., min_length=8, max_length=72, description="New password must be between 8 and 72 characters")
#
# @router.post("/reset-password", status_code=status.HTTP_200_OK)
# async def reset_password(request: ResetPasswordRequest,
#                          db: db_dependency) -> dict[str, str]:
#     if not request.reset_token or not request.new_password:
#         raise HTTPException(status_code=400,
#                             detail="Reset token and new password are both required")
#     if len(request.new_password.encode("utf-8")) > 72:
#         raise HTTPException(status_code=422,
#                             detail="New password must not exceed 72 UTF-8 bytes")
#     if len(request.new_password) < 8:
#         raise HTTPException(status_code=422,
#                             detail="New password must be at least 8 characters long")
#
#     return {"message": "Password has been reset successfully."}
