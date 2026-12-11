import asyncio
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

import email_util
import server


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


def test_public_document_download_uses_attachment_disposition(monkeypatch):
    token = "a" * 64
    record = {
        "token": token,
        "entity_id": "entity-1",
        "doc_type": "invoice",
        "doc_id": "invoice-1",
        "doc_kind": "invoice",
    }
    invoice = {"id": "invoice-1", "contact_id": "contact-1"}
    contact = {"id": "contact-1"}

    class Collection:
        def __init__(self, value):
            self.value = value

        async def find_one(self, *_args, **_kwargs):
            return self.value

    async def fetch_entity(_entity_id):
        return {"id": "entity-1"}

    monkeypatch.setattr(
        server,
        "db",
        SimpleNamespace(
            document_tokens=Collection(record),
            invoices=Collection(invoice),
            contacts=Collection(contact),
        ),
    )
    monkeypatch.setattr(server, "_fetch_entity", fetch_entity)
    monkeypatch.setattr(server, "_invoice_pdf", lambda *_args, **_kwargs: (b"%PDF-test", "INV-001"))

    response = asyncio.run(server.public_document(token))

    assert response.media_type == "application/pdf"
    assert response.headers["content-disposition"] == 'attachment; filename="INV-001.pdf"'


def test_email_templates_use_the_redesigned_shared_brand_and_shell():
    login_code = email_util.render_otp_email("306144")
    password_reset = email_util.render_password_reset_otp_email("123456")
    invitation = email_util.render_invitation_email(
        "New Member",
        "member@example.com",
        "https://books.example.com/#invite=secure-token",
    )
    invoice = email_util.render_email("Example Company", "Invoice", "Your invoice", [])
    statement = email_util.render_statement_email(
        "Example Company", "New Member", "Your statement", [], "0.00", "ZAR", "2026-11-26"
    )

    for html in (login_code, password_reset, invitation, invoice, statement):
        assert "background:#EEF2FA" in html
        assert "border-radius:20px" in html
        assert "backdrop-filter:blur(20px)" in html
        assert "ACCOUNTS" in html

    assert ">Books</span>" in login_code
    assert "background:rgba(226,235,255,0.74)" in login_code
    assert "306144" in login_code and "5 minutes" in login_code
    assert "123456" in password_reset and "choose a new password" in password_reset
    assert "5 minutes" in password_reset
    assert "Accept invitation" in invitation
    assert 'href="https://books.example.com/#invite=secure-token"' in invitation
    assert "Example Company" in invoice and "Example Company" in statement
