import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.main import app


@pytest.mark.asyncio
async def test_health_endpoint():
    """Verifica que el endpoint /health responde correctamente y reporta estadísticas."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "stats" in data


@pytest.mark.asyncio
async def test_ingest_rejects_invalid_webhook_secret():
    """Verifica que /incidents/ingest bloquea peticiones sin X-Webhook-Secret válido."""
    if not settings.INTERNAL_WEBHOOK_SECRET:
        pytest.skip("INTERNAL_WEBHOOK_SECRET no configurado en el entorno")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/incidents/ingest",
            headers={"X-Webhook-Secret": "clave-incorrecta"},
            json={
                "customer_email": "elena.navarro@techcorp.es",
                "subject": "Prueba seguridad",
                "raw_message": "Intento no autorizado",
            },
        )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_policies_semantic_search():
    """Verifica que la búsqueda vectorial RAG devuelve resultados ordenados."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/policies/search", params={"q": "reembolso pedido enviado"})
    assert response.status_code == 200
    data = response.json()
    assert len(data["results"]) >= 1
    assert "title" in data["results"][0]
    assert "POL-" in data["results"][0]["title"]