import asyncio
from types import SimpleNamespace

from starlette.responses import Response

import server


def test_logout_revokes_access_tokens_and_clears_auth_cookies(monkeypatch):
    updates = []

    class Users:
        async def update_one(self, query, update):
            updates.append((query, update))

    monkeypatch.setattr(server, "db", SimpleNamespace(users=Users()))
    response = Response()

    result = asyncio.run(server.logout(response, {"id": "0123456789abcdef01234567"}))

    assert result == {"ok": True}
    assert updates == [
        (
            {"_id": server.ObjectId("0123456789abcdef01234567")},
            {"$inc": {"token_version": 1}},
        )
    ]

    cookies = response.headers.getlist("set-cookie")
    assert len(cookies) == 2
    for name in ("access_token", "refresh_token"):
        cookie = next(value for value in cookies if value.startswith(f"{name}="))
        assert "Max-Age=0" in cookie
        assert "path=/" in cookie.lower()
        assert "secure" in cookie.lower()
        assert "httponly" in cookie.lower()
        assert "samesite=none" in cookie.lower()
