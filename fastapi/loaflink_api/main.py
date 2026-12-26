from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI

# Load settings before the routers import database and authentication modules.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from .routers import auth, users, shorturl, qrcode, barcode, analytics


app = FastAPI()

app.include_router(auth.router)
app.include_router(users.router)

app.include_router(shorturl.router)
app.include_router(qrcode.router)
app.include_router(qrcode.public_router)
app.include_router(barcode.router)
app.include_router(barcode.public_router)

app.include_router(analytics.router)

# The short-link public route accepts any path, so register it last.
# This keeps it from intercepting Analytics and the more specific QR-code/barcode routes.
app.include_router(shorturl.public_router)
