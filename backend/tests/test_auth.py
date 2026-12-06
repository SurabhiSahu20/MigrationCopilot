import pytest
from httpx import AsyncClient, ASGITransport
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
