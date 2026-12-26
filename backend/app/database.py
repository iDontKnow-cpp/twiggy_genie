import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is not set in .env")

# Direct Postgres URL for DDL (create_all), seed.py, migrations, and checkpointer.setup().
# Falls back to DATABASE_URL so local dev without PgBouncer keeps working.
DIRECT_DATABASE_URL = os.getenv("DIRECT_DATABASE_URL") or DATABASE_URL


def normalize_sqlalchemy_url(url: str) -> str:
    """Use the psycopg 3 driver prefix for Postgres URLs; leave SQLite URLs as-is."""
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql+psycopg2://"):
        return url.replace("postgresql+psycopg2://", "postgresql+psycopg://", 1)
    return url


def is_postgres_url(url: str) -> bool:
    return url.startswith("postgresql") or url.startswith("postgres://")


runtime_url = normalize_sqlalchemy_url(DATABASE_URL)

# Conservative per-pod pool settings for PgBouncer transaction pooling.
# In psycopg 3, prepare_threshold=None DISABLES prepared statements (never use 0!).
if is_postgres_url(runtime_url):
    engine = create_engine(
        runtime_url,
        pool_size=2,
        max_overflow=3,
        pool_timeout=30,
        pool_pre_ping=True,
        connect_args={"prepare_threshold": None},
    )
else:
    engine = create_engine(runtime_url)


def get_direct_engine():
    """Return a SQLAlchemy engine pointing directly to Postgres (for DDL/setup only)."""
    direct_url = normalize_sqlalchemy_url(DIRECT_DATABASE_URL)
    return create_engine(direct_url, pool_pre_ping=True)


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
