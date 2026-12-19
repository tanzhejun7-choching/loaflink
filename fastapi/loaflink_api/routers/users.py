# from datetime import date

# from fastapi import APIRouter, HTTPException, Response, status
# from pydantic import BaseModel, Field

# from ..models import Users

# router = APIRouter(
#     prefix="/users",
#     tags=["Users"]
# )


# class UserRegister(BaseModel):
#     username: str = Field(..., min_length=3, max_length=50)
#     password: str = Field(..., min_length=8, max_length=72)


# class UserProfile(BaseModel):
#     username: str
#     email: str | None = None
#     display_name: str | None = None
#     profile_picture: str | None = None
#     pronouns: str | None = None
#     first_name: str | None = None
#     last_name: str | None = None
#     birthday: date | None = None
#     nationality: str | None = None
#     bio: str | None = None
#     phone_number: str | None = None
#     website: str | None = None
#     location: str | None = None



# @router.get("/", response_model=UserProfile, status_code=status.HTTP_200_OK)
# def get_user_profile(user: user_dependency) -> Users:
#     """Get the signed-in user's profile."""
#     return user
