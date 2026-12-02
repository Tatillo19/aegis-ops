@pytest.mark.asyncio
async def test_auth_login_and_rbac_enforcement():
    """Verifica autenticación JWT y restricción RBAC para el rol AUDITOR."""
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