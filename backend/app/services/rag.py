import hashlib
import math

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import PolicyDocument

EMBEDDING_DIM = 768

INITIAL_POLICIES = [
    {
        "title": "POL-001: Política de Reembolsos Automáticos",
        "category": "REFUNDS",
        "content": (
            "Los clientes con nivel VIP o ENTERPRISE y risk_score inferior a 0.20 pueden recibir "
            "reembolsos automáticos sin intervención humana únicamente si el importe es igual o inferior "
            "a 50.00 EUR y el pedido está en estado DELIVERED. Cualquier reembolso superior a 50.00 EUR "
            "requiere aprobación humana obligatoria (AWAITING_APPROVAL)."
        ),
        "metadata_json": {"max_auto_refund_eur": 50.0, "allowed_tiers": ["VIP", "ENTERPRISE"]},
    },
    {
        "title": "POL-002: Detección de Fraude y Clientes de Alto Riesgo",
        "category": "SECURITY",
        "content": (
            "Si un cliente tiene un risk_score igual o superior a 0.60, o solicita un cambio de dirección "
            "de entrega cuando el pedido ya está enviado, la incidencia debe clasificarse como riesgo HIGH "
            "y bloquearse cualquier ejecución automática para revisión manual de seguridad."
        ),
        "metadata_json": {"high_risk_threshold": 0.60, "auto_execute": False},
    },
    {
        "title": "POL-003: Incidencias de Pedidos en Tránsito",
        "category": "LOGISTICS",
        "content": (
            "Un pedido en estado SHIPPED (en tránsito) no puede reembolsarse directamente mientras el "
            "paquete siga en reparto. Debe abrirse una verificación logística o esperar confirmación de "
            "entrega, salvo autorización explícita de un supervisor humano."
        ),
        "metadata_json": {"blocked_order_statuses": ["SHIPPED"]},
    },
    {
        "title": "POL-004: Garantía de Accesorios y Defectos de Fábrica",
        "category": "WARRANTY",
        "content": (
            "Los accesorios tecnológicos (cables, adaptadores, periféricos menores) con importe inferior "
            "a 30.00 EUR cuentan con garantía de sustitución o reembolso directo durante los primeros "
            "30 días tras la entrega si el cliente reporta fallo técnico y no presenta indicadores de fraude."
        ),
        "metadata_json": {"warranty_days": 30, "fast_track_limit_eur": 30.0},
    },
]


def _fallback_embedding(text: str) -> list[float]:
    """Genera un vector determinista de 768 dimensiones si falla la conexión externa."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    raw = [((digest[i % len(digest)] / 255.0) * 2.0 - 1.0) for i in range(EMBEDDING_DIM)]
    norm = math.sqrt(sum(x * x for x in raw)) or 1.0
    return [x / norm for x in raw]


async def get_embedding(text: str) -> list[float]:
    """Convierte texto en un vector de 768 dimensiones usando Gemini Embedding API."""
    if not settings.GEMINI_API_KEY:
        return _fallback_embedding(text)

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-embedding-001:embedContent?key={settings.GEMINI_API_KEY}"
    )
    payload = {
        "model": "models/gemini-embedding-001",
        "content": {"parts": [{"text": text}]},
        "outputDimensionality": EMBEDDING_DIM,
    }

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(url, json=payload)
            response.raise_for_status()
            return response.json()["embedding"]["values"]
    except Exception:
        return _fallback_embedding(text)


async def seed_policies(db: AsyncSession) -> None:
    """Vectoriza e inserta las políticas corporativas si la tabla está vacía."""
    existing = await db.execute(select(PolicyDocument).limit(1))
    if existing.scalar_one_or_none() is not None:
        return

    for item in INITIAL_POLICIES:
        vector = await get_embedding(f"{item['title']}\n{item['content']}")
        db.add(
            PolicyDocument(
                title=item["title"],
                category=item["category"],
                content=item["content"],
                embedding=vector,
                metadata_json=item["metadata_json"],
            )
        )

    await db.commit()


async def search_policies(db: AsyncSession, query: str, limit: int = 2) -> list[dict]:
    """Busca las políticas más relevantes mediante similitud coseno en pgvector."""
    query_vector = await get_embedding(query)
    distance_expr = PolicyDocument.embedding.cosine_distance(query_vector)

    stmt = (
        select(PolicyDocument, distance_expr.label("distance"))
        .order_by(distance_expr)
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()

    return [
        {
            "id": doc.id,
            "title": doc.title,
            "category": doc.category,
            "content": doc.content,
            "similarity": round(1.0 - float(distance), 4),
            "metadata": doc.metadata_json,
        }
        for doc, distance in rows
    ]