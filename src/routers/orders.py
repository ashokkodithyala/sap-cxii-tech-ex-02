from fastapi import APIRouter, Query

from src.database import OrdersDatabase

router = APIRouter(prefix="/orders")
db = OrdersDatabase()


@router.get("/customer/{customer_id}")
def get_orders_by_customer(customer_id: str) -> list[dict]:
    return db.fetch_orders_for_customer(customer_id)


@router.get("/stats")
def get_order_stats() -> dict:
    return db.fetch_order_stats()


@router.get("/recent")
def get_recent_orders(days: int = Query(7, ge=1, le=365)) -> list[dict]:
    return db.fetch_recent_orders(days)
