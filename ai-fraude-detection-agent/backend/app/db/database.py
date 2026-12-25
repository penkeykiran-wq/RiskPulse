import os
from collections.abc import Generator
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# Load project-root .env if present (works regardless of cwd)
_ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"
load_dotenv(dotenv_path=_ROOT_ENV, override=False)
load_dotenv(override=False)

_RAW_DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://fraud_user:fraud_pass@localhost:5432/fraud_db",
).strip().strip('"').strip("'")
# SQLAlchemy 2.1 defaults bare postgres:// / postgresql:// to psycopg (v3), while requirements install psycopg2-binary.
if _RAW_DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = _RAW_DATABASE_URL.replace("postgres://", "postgresql+psycopg2://", 1)
elif _RAW_DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = _RAW_DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://", 1)
else:
    DATABASE_URL = _RAW_DATABASE_URL

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    # Import models so all tables are registered on Base.metadata before create_all.
    from app.db import models  # noqa: F401

    Base.metadata.create_all(bind=engine)

    # Idempotent lightweight migration for Phase 2 optional Customer.phone column.
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE customers ADD COLUMN IF NOT EXISTS phone VARCHAR(32)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_customers_phone ON customers (phone)"))
