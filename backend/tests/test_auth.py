import pytest
from httpx import AsyncClient, ASGITransport
from app.config import settings
from app.main import app

@pytest.mark.asyncio
async def test_auth_login_controller_and_cookies():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Test controller login
        res = await client.post("/api/auth/login", json={
            "role": "controller",
            "password": "test-fixture-only-controller"
        })
        assert res.status_code == 200
        data = res.json()
        assert data["role"] == "controller"
        assert "token" not in data
        assert "session_token" in res.cookies

        # Test GET /api/auth/me with cookie
        me_res = await client.get("/api/auth/me", cookies=res.cookies)
        assert me_res.status_code == 200
        assert me_res.json()["user_id"] == "usr_controller_01"

@pytest.mark.asyncio
async def test_auth_login_invalid_password():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post("/api/auth/login", json={
            "role": "controller",
            "password": "wrong_password"
        })
        assert res.status_code == 401


@pytest.mark.asyncio
async def test_demo_login_from_configured_compose_gateway(monkeypatch):
    gateway = "172.31.253.1"
    monkeypatch.setattr(settings, "DEMO_DOCKER_GATEWAY", gateway)
    request = {"role": "specialist", "password": settings.DEMO_SPECIALIST_PASSWORD}

    for peer, hostname, status in (
        (gateway, "127.0.0.1", 200),
        ("172.31.253.2", "127.0.0.1", 403),
        (gateway, "example.test", 403),
    ):
        transport = ASGITransport(app=app, client=(peer, 40000))
        async with AsyncClient(transport=transport, base_url=f"http://{hostname}") as client:
            assert (await client.post("/api/auth/login", json=request)).status_code == status
