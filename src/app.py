from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.routers import health, orders, ai as ai_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    orders.db.initialize()
    ai_router.semantic_index.build_index(orders.db.fetch_all_orders())
    yield


app = FastAPI(title="Order ETL + AI Query Service", lifespan=lifespan)

app.include_router(health.router)
app.include_router(orders.router)
app.include_router(ai_router.router)
