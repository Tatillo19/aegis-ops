import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.main import app


@pytest.mark.asyncio
async def test_health_endpoint():
    """Verifica que el endpoint /health responde correctamente y reporta estad?sticas."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "stats" in data


@pytest.mark.asyncio
async def test_ingest_rejects_invalid_webhook_secret():
    """Verifica que /incidents/ingest bloquea peticiones sin X-Webhook-Secret v?lido."""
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
    """Verifica que la b?squeda vectorial RAG devuelve resultados ordenados."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/policies/search", params={"q": "reembolso pedido enviado"})
    assert response.status_code == 200
    data = response.json()
    assert len(data["results"]) >= 1
    assert "title" in data["results"][0]
    assert "POL-" in data["results"][0]["title"]


@pytest.mark.asyncio
async def test_auth_login_and_rbac_enforcement():
    """Verifica autenticaci?n JWT y restricci?n RBAC para el rol AUDITOR."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        bad_login = await client.post(
            "/auth/login",
            json={"email": "admin@aegisops.io", "password": "wrong-password"},
        )
        assert bad_login.status_code == 401

        auditor_login = await client.post(
            "/auth/login",
            json={"email": "auditor@aegisops.io", "password": "Audit1234!"},
        )
        assert auditor_login.status_code == 200
        token = auditor_login.json()["access_token"]

        forbidden_action = await client.post(
            "/operations/reset-demo",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert forbidden_action.status_code == 403


@pytest.mark.asyncio
async def test_admin_can_reindex_rag_policies():
    """Verifica que el rol ADMIN puede re-indexar los vectores RAG en pgvector."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        login_res = await client.post(
            "/auth/login",
            json={"email": "admin@aegisops.io", "password": "Admin1234!"},
        )
        assert login_res.status_code == 200
        token = login_res.json()["access_token"]

        reindex_res = await client.post(
            "/operations/policies/reindex",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert reindex_res.status_code == 200
        body = reindex_res.json()
        assert body["reindexed_count"] >= 4
        assert "embedding_engine" in body


@pytest.mark.asyncio
async def test_finops_metrics_and_auditor_csv_export():
    """Verifica KPIs FinOps ampliados y exportaci?n CSV para el rol AUDITOR."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        met_res = await client.get("/operations/metrics")
        assert met_res.status_code == 200
        met = met_res.json()
        assert "estimated_savings_eur" in met
        assert "risk_breakdown" in met

        unauth_csv = await client.get("/operations/audit-export")
        assert unauth_csv.status_code == 401

        login_res = await client.post(
            "/auth/login",
            json={"email": "auditor@aegisops.io", "password": "Audit1234!"},
        )
        token = login_res.json()["access_token"]

        csv_res = await client.get(
            "/operations/audit-export",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert csv_res.status_code == 200
        assert "text/csv" in csv_res.headers["content-type"]
        assert "incident_id,created_at,source,customer_email" in csv_res.text
