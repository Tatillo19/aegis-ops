from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import router as auth_router
from app.api.incidents import router as incidents_router
from app.api.operations import router as operations_router
from app.core.config import settings
from app.db.models import Customer, Incident, Order, PolicyDocument
from app.db.seed import seed_initial_data
from app.db.session import AsyncSessionLocal, get_db, init_db
from app.services.rag import search_policies, seed_policies

DASHBOARD_PATH = Path(__file__).resolve().parent / "ui" / "dashboard.html"


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    async with AsyncSessionLocal() as session:
        await seed_initial_data(session)
        await seed_policies(session)
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Plataforma de automatización empresarial con agentes IA, MCP y gobernanza Human-in-the-Loop.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(incidents_router)
app.include_router(operations_router)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def serve_dashboard():
    return HTMLResponse(content=DASHBOARD_PATH.read_text(encoding="utf-8"))


@app.get("/health", tags=["Sistema"])
async def health_check(db: AsyncSession = Depends(get_db)):
    customers_count = await db.scalar(select(func.count(Customer.id)))
    orders_count = await db.scalar(select(func.count(Order.id)))
    policies_count = await db.scalar(select(func.count(PolicyDocument.id)))
    incidents_count = await db.scalar(select(func.count(Incident.id)))

    return {
        "status": "ok",
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "database": "connected (PostgreSQL 16 + pgvector)",
        "stats": {
            "customers": customers_count,
            "orders": orders_count,
            "policies": policies_count,
            "incidents": incidents_count,
        },
    }


@app.get("/policies/search", tags=["RAG"])
async def query_policies(
    q: str = Query(..., description="Consulta en lenguaje natural sobre normas de negocio"),
    limit: int = Query(2, ge=1, le=4),
    db: AsyncSession = Depends(get_db),
):
    results = await search_policies(db, query=q, limit=limit)
    return {"query": q, "results": results}