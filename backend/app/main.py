from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import models  # noqa: F401
from app.database import Base, engine
from routes import orders, restaurants


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield
    engine.dispose()


app = FastAPI(title="Twiggy Genie API", lifespan=lifespan)

app.include_router(restaurants.router)
app.include_router(orders.router)


@app.get("/health")
def health_check():
    return {"status": "ok"}