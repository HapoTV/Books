import asyncio
from types import SimpleNamespace

import server


def test_application_lifespan_preserves_startup_and_shutdown(monkeypatch):
    calls = []

    async def connect():
        calls.append("connect")

    async def close():
        calls.append("close")

    async def seed():
        calls.append("seed")

    def init_storage():
        calls.append("storage")

    monkeypatch.setattr(server, "db", SimpleNamespace(connect=connect, close=close))
    monkeypatch.setattr(server, "seed", seed)
    monkeypatch.setattr(server, "init_storage", init_storage)

    fastapi_app = server.app.app

    async def run_lifespan():
        async with fastapi_app.router.lifespan_context(fastapi_app):
            assert calls == ["connect", "seed", "storage"]

    asyncio.run(run_lifespan())
    assert calls == ["connect", "seed", "storage", "close"]
