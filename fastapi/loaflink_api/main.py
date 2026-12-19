from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI

# Load settings before the routers import database and authentication modules.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from .routers import auth


app = FastAPI()

app.include_router(auth.router)
