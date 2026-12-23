import os
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

load_dotenv()  # loads DATABASE_URL from your .env file

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is not set in .env")

# 1. engine: the actual connection to your PostgreSQL container
engine = create_engine(DATABASE_URL)

# 2. SessionLocal: factory that creates a fresh session for each request
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# 3. Base: parent class that all tables in app/models.py inherit from
class Base(DeclarativeBase):
    pass

# 4. get_db: FastAPI helper that opens a session, hands it to a route, and always closes it
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()