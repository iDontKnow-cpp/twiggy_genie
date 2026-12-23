from fastapi import FastAPI
from app.routes import restaurants, orders

app = FastAPI(title="Twiggy Genie API")

app.include_router(restaurants.router)
app.include_router(orders.router)


@app.get("/health")
def health_check():
    return {"status": "ok"}