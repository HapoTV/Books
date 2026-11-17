import asyncio

import httpx
import pytest
from fastapi import HTTPException

import email_util


def test_send_email_uses_configured_resend_sender(monkeypatch):
    calls = []

    async def send_via_resend(*args):
        calls.append(args)
        return "resend-message-id"

    monkeypatch.setattr(email_util, "RESEND_API_KEY", "test-key")
    monkeypatch.setattr(email_util, "EMAIL_FROM_EMAIL", "noreply@mail.hapohub.co.za")
    monkeypatch.setattr(email_util, "EMAIL_REPLY_TO", "accounts@hapogroup.co.za")
    monkeypatch.setattr(email_util, "EMAIL_CC", "accounts@hapogroup.co.za")
    monkeypatch.setattr(email_util, "_send_via_resend", send_via_resend)

    result = asyncio.run(
        email_util.send_email(
            to="customer@example.com",
            subject="Test",
            html="<p>Test email</p>",
        )
    )

    assert result == "resend-message-id"
    assert len(calls) == 1
    assert calls[0][0:4] == (
        "customer@example.com",
        "Test",
        "<p>Test email</p>",
        "accounts@hapogroup.co.za",
    )
    assert calls[0][4] == ["accounts@hapogroup.co.za"]


def test_send_email_requires_resend_configuration(monkeypatch):
    monkeypatch.setattr(email_util, "RESEND_API_KEY", None)
    monkeypatch.setattr(email_util, "EMAIL_FROM_EMAIL", None)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            email_util.send_email(
                to="customer@example.com",
                subject="Test",
                html="<p>Test email</p>",
            )
        )

    assert exc.value.status_code == 503


def test_resend_failure_is_reported_without_provider_fallback(monkeypatch):
    async def fail_resend(*_args):
        request = httpx.Request("POST", "https://api.resend.com/emails")
        response = httpx.Response(401, request=request)
        raise httpx.HTTPStatusError("unauthorized", request=request, response=response)

    monkeypatch.setattr(email_util, "RESEND_API_KEY", "test-key")
    monkeypatch.setattr(email_util, "EMAIL_FROM_EMAIL", "noreply@mail.hapohub.co.za")
    monkeypatch.setattr(email_util, "_send_via_resend", fail_resend)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            email_util.send_email(
                to="customer@example.com",
                subject="Test",
                html="<p>Test email</p>",
            )
        )

    assert exc.value.status_code == 502
