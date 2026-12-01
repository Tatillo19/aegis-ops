from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.db.models import Customer, Incident, Order
from app.db.seed import seed_initial_data
from app.db.session import AsyncSessionLocal, get_db, init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    async with AsyncSessionLocal() as session:
        await seed_initial_data(session)
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Plataforma de automatización empresarial con agentes IA, MCP y gobernanza Human-in-the-Loop.",
    lifespan=lifespan,
)


@app.get("/health", tags=["Sistema"])
async def health_check(db: AsyncSession = Depends(get_db)):
    customers_count = await db.scalar(select(func.count(Customer.id)))
    orders_count = await db.scalar(select(func.count(Order.id)))
    incidents_count = await db.scalar(select(func.count(Incident.id)))

    return {
        "status": "ok",
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "database": "connected (PostgreSQL 16 + pgvector)",
        "stats": {
            "customers": customers_count,
            "orders": orders_count,
            "incidents": incidents_count,
        },
    }