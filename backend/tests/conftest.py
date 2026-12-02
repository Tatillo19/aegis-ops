import os
from pathlib import Path

import pytest_asyncio

# Solo aplicamos valores por defecto si no existe un archivo .env local (por ejemplo, en CI)
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
if not ENV_FILE.exists():
    os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://aegis:aegis_secret@localhost:5433/aegisops")
    os.environ.setdefault("INTERNAL_WEBHOOK_SECRET", "test-secret-key-aegis")

os.environ.setdefault("GEMINI_API_KEY", "")
os.environ.setdefault("GROQ_API_KEY", "")

from app.db.seed import seed_initial_data
from app.db.session import AsyncSessionLocal, init_db
from app.services.rag import seed_policies


@pytest_asyncio.fixture(scope="session", autouse=True)
async def setup_test_database():
    """Inicializa tablas, extensión pgvector y datos semilla antes de ejecutar la suite."""
    await init_db()
    async with AsyncSessionLocal() as session:
        await seed_initial_data(session)
        await seed_policies(session)
    yield