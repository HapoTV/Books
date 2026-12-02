import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import server


def test_liveness_does_not_depend_on_external_services():
    assert asyncio.run(server.health_live()) == {"status": "alive"}


def test_readiness_reports_missing_dependencies(monkeypatch):
    async def database_unavailable():
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(
        server,
        "db",
        SimpleNamespace(check_connection=database_unavailable),
    )
    monkeypatch.setattr(server, "_storage_ready", False)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(server.health_ready())

    assert exc.value.status_code == 503
    assert exc.value.detail == {
        "status": "not_ready",
        "checks": {"database": False, "storage": False},
    }


def test_readiness_succeeds_when_database_and_storage_are_ready(monkeypatch):
    async def database_available():
        return None

    monkeypatch.setattr(
        server,
        "db",
        SimpleNamespace(check_connection=database_available),
    )
    monkeypatch.setattr(server, "_storage_ready", True)

    assert asyncio.run(server.health_ready()) == {
        "status": "ready",
        "checks": {"database": True, "storage": True},
    }


def test_health_routes_are_public_and_registered(monkeypatch):
    async def database_available():
        return None

    monkeypatch.setattr(
        server,
        "db",
        SimpleNamespace(check_connection=database_available),
    )
    monkeypatch.setattr(server, "_storage_ready", True)

    client = TestClient(server.app)
    assert client.get("/api/health/live").json() == {"status": "alive"}
    assert client.get("/api/health/ready").json() == {
        "status": "ready",
        "checks": {"database": True, "storage": True},
    }
