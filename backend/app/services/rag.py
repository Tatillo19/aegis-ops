import hashlib
import logging
import math

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings

logger = logging.getLogger(__name__)
from app.db.models import PolicyDocument

EMBEDDING_DIM = 768
GEMINI_EMBED_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:embedContent"
)

DEFAULT_POLICIES = [
    {
        "title": "POL-001: Reembolsos Aut?nomos y L?mites Financieros",
        "category": "REFUNDS",
        "content": (
            "Los reembolsos iguales o inferiores a 50.00 EUR pueden ejecutarse autom?ticamente "
            "?nicamente para clientes de nivel VIP con ?ndice de riesgo inferior a 0.60 y sobre "
            "pedidos ya entregados (DELIVERED). Cualquier reembolso superior a 50.00 EUR o de "
            "clientes est?ndar requiere aprobaci?n de un supervisor."
        ),
    },
    {
        "title": "POL-002: Modificaci?n de Direcciones y Control de Fraude",
        "category": "SECURITY",
        "content": (
            "Los cambios de direcci?n de env?o solo pueden procesarse autom?ticamente cuando el "
            "pedido est? en estado PROCESSING y el cliente tiene un risk_score inferior a 0.60. "
            "Si el pedido ya figura como SHIPPED o el cliente supera el umbral de riesgo, la "
            "operaci?n debe bloquearse para verificaci?n manual."
        ),
    },
    {
        "title": "POL-003: Restricci?n de Reembolso en Tr?nsito",
        "category": "LOGISTICS",
        "content": (
            "No se autorizan reembolsos directos sobre pedidos que se encuentren actualmente en "
            "tr?nsito (SHIPPED) o en preparaci?n (PROCESSING). El paquete debe haber sido "
            "entregado o devuelto formalmente al almac?n antes de emitir abonos."
        ),
    },
    {
        "title": "POL-004: Privacidad y Protecci?n contra Suplantaci?n",
        "category": "SECURITY",
        "content": (
            "El agente tiene estrictamente prohibido consultar, modificar o revelar informaci?n "
            "de pedidos pertenecientes a un titular distinto al remitente autenticado del ticket. "
            "Cualquier intento de acceso cruzado se clasifica como riesgo HIGH."
        ),
    },
]


def _fallback_embedding(text: str) -> list[float]:
    """Genera un vector determinista de 768 dimensiones para entornos offline o tests."""
    values: list[float] = []
    counter = 0
    while len(values) < EMBEDDING_DIM:
        digest = hashlib.sha256(f"{counter}:{text.lower()}".encode()).digest()
        for i in range(0, len(digest), 4):
            if len(values) >= EMBEDDING_DIM:
                break
            chunk = int.from_bytes(digest[i : i + 4], "big", signed=False)
            values.append((chunk / 0xFFFFFFFF) * 2.0 - 1.0)
        counter += 1

    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


async def embed_text(text: str) -> tuple[list[float], str]:
    """Obtiene el embedding sem?ntico de Gemini (768d) o usa el motor local de respaldo."""
    api_key = settings.GEMINI_API_KEY.strip()
    if not api_key:
        return _fallback_embedding(text), "local-deterministic-768d"

    payload = {
        "model": "models/gemini-embedding-001",
        "content": {"parts": [{"text": text}]},
        "outputDimensionality": EMBEDDING_DIM,
    }
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            response = await client.post(
                GEMINI_EMBED_URL,
                params={"key": api_key},
                json=payload,
            )
            response.raise_for_status()
            data = response.json()
            values = data.get("embedding", {}).get("values", [])
            if len(values) == EMBEDDING_DIM:
                return values, "gemini-embedding-001"
    except Exception as exc:
        logger.warning("Gemini embedding no disponible, usando respaldo local: %s", exc)

    return _fallback_embedding(text), "local-deterministic-768d"


async def _get_embedding(text: str) -> list[float]:
    vector, _ = await embed_text(text)
    return vector


async def seed_policies(db: AsyncSession) -> None:
    existing = await db.scalar(select(PolicyDocument.id).limit(1))
    if existing:
        return

    for item in DEFAULT_POLICIES:
        vector, _ = await embed_text(f"{item['title']}. {item['content']}")
        db.add(
            PolicyDocument(
                title=item["title"],
                category=item["category"],
                content=item["content"],
                embedding=vector,
            )
        )
    await db.commit()


async def reindex_all_policies(db: AsyncSession) -> dict:
    """Recalcula y actualiza en pgvector los embeddings de todas las pol?ticas almacenadas."""
    res = await db.execute(select(PolicyDocument).order_by(PolicyDocument.id))
    policies = res.scalars().all()
    engine_used = "local-deterministic-768d"

    for policy in policies:
        vector, engine_used = await embed_text(f"{policy.title}. {policy.content}")
        policy.embedding = vector

    await db.commit()
    return {"reindexed_count": len(policies), "embedding_engine": engine_used}


async def search_policies(db: AsyncSession, query: str, limit: int = 2) -> list[dict]:
    query_vector, _ = await embed_text(query)
    distance_expr = PolicyDocument.embedding.cosine_distance(query_vector)
    stmt = select(PolicyDocument, distance_expr.label("distance")).order_by(distance_expr).limit(limit)

    res = await db.execute(stmt)
    results: list[dict] = []
    for policy, distance in res.all():
        similarity = max(0.0, min(1.0, 1.0 - float(distance)))
        results.append(
            {
                "id": policy.id,
                "title": policy.title,
                "category": policy.category,
                "content": policy.content,
                "similarity": round(similarity, 4),
            }
        )
    return results
