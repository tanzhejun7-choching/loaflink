import os
from zoneinfo import ZoneInfo

from fastapi.params import Depends
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker, declarative_base

from typing import Annotated

# ---------- SQLAlchemy Database Configuration ----------
SQLALCHEMY_DATABASE_URL = os.environ["LOAFLINK_DATABASE_URL"]
engine = create_engine(SQLALCHEMY_DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# ---------- Toronto Timezone Configuration ----------
TORONTO_TIMEZONE = ZoneInfo("America/Toronto")

# ========================================================================
# Database Dependency
# ========================================================================
def get_db():
    """Provide a database session for each request and ensure it is closed afterward."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

db_dependency = Annotated[Session, Depends(get_db)]
