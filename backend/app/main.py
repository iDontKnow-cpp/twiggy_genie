import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from app import models
from app.agent import close_checkpointer_pool, setup_checkpointer
from app.migrations import ensure_compatibility_columns
from app.simulator import run_order_simulator
from app.database import (
    Base,
    DATABASE_URL,
    engine,
    get_direct_engine,
    is_postgres_url,
)
from mcp_server import server as mcp_server
from seed import seed_database
from routes import auth, cart, chat, orders, restaurants


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Run DDL (create_all) and checkpointer.setup() directly against Postgres,
    # bypassing PgBouncer transaction pooling.
    direct_engine = get_direct_engine()
    try:
        Base.metadata.create_all(bind=direct_engine)
        ensure_compatibility_columns(direct_engine)
        with Session(bind=direct_engine) as seed_session:
            seed_database(seed_session)
    finally:
        direct_engine.dispose()

    if DATABASE_URL and is_postgres_url(DATABASE_URL):
        await setup_checkpointer()

    simulator_task = asyncio.create_task(run_order_simulator())
    try:
        yield
    finally:
        simulator_task.cancel()
        try:
            await simulator_task
        except asyncio.CancelledError:
            pass
        await close_checkpointer_pool()
        engine.dispose()


app = FastAPI(title="Twiggy Genie API", version="1.0.0", lifespan=lifespan)

# Allow the React dev server to call this API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(restaurants.router)
app.include_router(cart.router)
app.include_router(orders.router)
app.include_router(chat.router)
app.include_router(mcp_server.router)


@app.get("/health")
def health_check():
    return {"status": "ok"}
