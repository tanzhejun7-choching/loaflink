from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from starlette.middleware.sessions import SessionMiddleware

# Load settings before the routers import database and authentication modules.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")
from .routers import auth, users, shorturl, qrcode, barcode, analytics, bulkupload

from .database import Base, engine
from . import models  # Register model definitions with Base.metadata.


# Create registered tables that do not yet exist; existing tables are not updated.
Base.metadata.create_all(bind=engine)

# Create the API application and register its endpoint routers.
app = FastAPI()
app.add_middleware(
    SessionMiddleware,
    secret_key=auth.SECRET_KEY,
    session_cookie="google_oauth_session",
    max_age=600,
    same_site="lax",
    https_only=auth.GOOGLE_REDIRECT_URI.startswith("https://"),
)

app.include_router(auth.router)
app.include_router(users.router)

app.include_router(shorturl.router)
app.include_router(qrcode.router)
app.include_router(qrcode.public_router)
app.include_router(barcode.router)
app.include_router(barcode.public_router)

app.include_router(analytics.router)
app.include_router(bulkupload.router)

# The short-url public route accepts any path, so register it last.
# This keeps it from intercepting Analytics and the more specific QR-code/barcode routes.
app.include_router(shorturl.public_router)
