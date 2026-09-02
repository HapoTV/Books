"""Emergent-managed Resend email helper with the required safety gate."""
import os
import re
import base64
import ipaddress
import logging
import httpx
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlparse
from fastapi import HTTPException

logger = logging.getLogger("hapo.email")

EMAIL_BASE_URL = "https://integrations.emergentagent.com"  # constant — do NOT env
EMAIL_KEY = os.environ.get("EMERGENT_EMAIL_KEY", "")
EMAIL_FROM_NAME = os.environ.get("EMAIL_FROM_NAME", "Hapo Group")
EMAIL_REPLY_TO = os.environ.get("EMAIL_REPLY_TO")
EMAIL_FROM_EMAIL = os.environ.get("EMAIL_FROM_EMAIL")
RESEND_API_KEY = os.environ.get("RESEND_API_KEY")
EMAIL_CC = os.environ.get("EMAIL_CC")

_SHORTENERS = ("bit.ly", "tinyurl.com", "t.co", "is.gd", "cutt.ly", "goo.gl", "rebrand.ly")
_CRED_ASK = ("reply with your password", "reply with the code", "send your password", "cvv",
             "send us your password", "enter your password below", "confirm your card number",
             "your full card number", "seed phrase", "recovery phrase", "verify your card",
             "social security number", "confirm your bank details")
_HOSTISH = re.compile(r"\b(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,})", re.I)


def _host_ok(host: str) -> bool:
    if not host or "xn--" in host:
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    return not any(host == s or host.endswith("." + s) for s in _SHORTENERS)


def _same_site(shown: str, real: str) -> bool:
    return shown == real or real.endswith("." + shown) or shown.endswith("." + real)


class _EmailScan(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.urls, self.anchors = set(), [], []
        self._href, self._text = None, []

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag.lower())
        self.urls += [v for k, v in attrs if k.lower() in ("href", "src") and v]
        if tag.lower() == "a":
            self._href = dict((k.lower(), v) for k, v in attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._href is not None:
            self.anchors.append((self._href, "".join(self._text)))
            self._href, self._text = None, []


def _assert_safe_email(subject: str, html: str) -> None:
    scan = _EmailScan(); scan.feed(html)
    if scan.tags & {"form", "input", "textarea", "select"}:
        raise ValueError("No forms or input fields in email (G2)")
    body = f"{subject}\n{html}".lower()
    for p in _CRED_ASK:
        if p in body:
            raise ValueError(f"Email asks the recipient for credentials: {p!r} (G2)")
    for url in scan.urls:
        low = url.strip().lower()
        if low.startswith(("mailto:", "tel:", "cid:", "#")):
            continue
        if not low.startswith("https://"):
            raise ValueError(f"Email links/assets must be absolute https: {url!r} (G3)")
        host = urlparse(low).hostname or ""
        if not _host_ok(host) or urlparse(low).username is not None:
            raise ValueError(f"Shortened, numeric-host or credential-bearing URL: {url!r} (G3)")
    for href, text in scan.anchors:
        real = urlparse(href.strip().lower()).hostname or ""
        if not real:
            continue
        for m in _HOSTISH.finditer(text):
            if not _same_site(m.group(1).lower(), real):
                raise ValueError(f"Anchor text {m.group(1)!r} != real link host {real!r} (G3)")


async def _send_via_resend(to, subject, html, reply, cc_list, attachment_bytes, attachment_name):
    """Send from the customer's own verified domain via their Resend account."""
    payload = {"from": f"{EMAIL_FROM_NAME} <{EMAIL_FROM_EMAIL}>", "to": [to], "subject": subject, "html": html}
    if reply:
        payload["reply_to"] = reply
    if cc_list:
        payload["cc"] = cc_list
    if attachment_bytes and attachment_name:
        payload["attachments"] = [{"filename": attachment_name,
                                    "content": base64.b64encode(attachment_bytes).decode("ascii")}]
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post("https://api.resend.com/emails",
                                 headers={"Authorization": f"Bearer {RESEND_API_KEY}"}, json=payload)
    resp.raise_for_status()
    return resp.json().get("id")


async def send_email(*, to: str, subject: str, html: str, reply_to: str = None,
                     attachment_bytes: bytes = None, attachment_name: str = None, cc: bool = True) -> str:
    _assert_safe_email(subject, html)
    reply = reply_to or EMAIL_REPLY_TO
    # cc keeps the accounts inbox copied on client-facing mail; suppressed (cc=False)
    # for sensitive one-to-one mail like login OTP codes.
    cc_list = [EMAIL_CC] if (cc and EMAIL_CC and EMAIL_CC != to) else None
    # Preferred: the owner's own verified domain (real From = noreply@hapohub.co.za).
    # Falls back to the managed sender so email keeps working if Resend is misconfigured.
    if RESEND_API_KEY and EMAIL_FROM_EMAIL:
        try:
            return await _send_via_resend(to, subject, html, reply, cc_list, attachment_bytes, attachment_name)
        except httpx.HTTPStatusError as e:
            logger.error(f"Resend send failed ({e.response.status_code}) {e.response.text}; falling back to managed sender")
        except Exception as e:
            logger.error(f"Resend send error: {e}; falling back to managed sender")
    payload = {"to": [to], "subject": subject, "html": html, "from_name": EMAIL_FROM_NAME}
    if reply:
        payload["contact_email"] = reply
    if cc_list:
        payload["cc"] = cc_list
    if attachment_bytes and attachment_name:
        payload["attachments"] = [{
            "filename": attachment_name,
            "content": base64.b64encode(attachment_bytes).decode("ascii"),
        }]
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(f"{EMAIL_BASE_URL}/api/v1/email/send",
                                     headers={"X-Email-Key": EMAIL_KEY}, json=payload)
        resp.raise_for_status()
        return resp.json().get("id")
    except httpx.HTTPStatusError as e:
        code = e.response.status_code
        logger.error(f"Email send failed: {code} {e.response.text}")
        if code == 429:
            raise HTTPException(status_code=429, detail="Email service is busy — please retry in a minute.")
        if code == 422:
            raise HTTPException(status_code=400, detail="The recipient email address looks undeliverable.")
        raise HTTPException(status_code=502, detail="Failed to send email — please try again.")
    except Exception as e:
        logger.error(f"Email send error: {e}")
        raise HTTPException(status_code=500, detail="Failed to send email.")


def render_email(entity_name: str, heading: str, message: str, meta_rows: list,
                 logo_url: str = None, download_url: str = None,
                 download_label: str = "Download PDF") -> str:
    """Unified branded HTML email for every Hapo company: logo header, message,
    meta table and a first-party download button. `message` is escaped — callers
    pass text, never markup (G4). `logo_url`/`download_url` are first-party https."""
    safe_msg = escape(message or "").replace("\n", "<br/>")
    rows = "".join(
        f'<tr><td style="padding:6px 16px 6px 0;color:#52525B;font-size:13px">{escape(str(k))}</td>'
        f'<td style="padding:6px 0;color:#111;font-size:13px;font-weight:bold;text-align:right">{escape(str(v))}</td></tr>'
        for k, v in meta_rows)
    if logo_url:
        brand = (f'<img src="{escape(logo_url)}" alt="{escape(entity_name)}" '
                 'style="max-height:52px;max-width:220px;display:block" />')
    else:
        brand = (f'<div style="color:#002FA7;font-size:22px;font-weight:bold;'
                 f'letter-spacing:-0.5px">{escape(entity_name)}</div>')
    button = ""
    if download_url:
        button = (
            '<div style="margin:26px 0 8px 0">'
            f'<a href="{escape(download_url)}" style="background:#002FA7;color:#ffffff;'
            'text-decoration:none;padding:13px 30px;border-radius:6px;font-size:14px;'
            f'font-weight:bold;display:inline-block">{escape(download_label)}</a></div>')
    return (
        '<div style="background:#F4F4F5;padding:24px 0;font-family:Arial,Helvetica,sans-serif">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="max-width:600px;margin:auto;background:#ffffff;border:1px solid #E4E4E7;'
        'border-radius:8px">'
        '<tr><td style="padding:26px 30px;border-bottom:3px solid #002FA7">'
        f'{brand}</td></tr>'
        '<tr><td style="padding:28px 30px">'
        f'<div style="color:#111;font-size:18px;font-weight:bold;margin-bottom:16px">{escape(heading)}</div>'
        f'<div style="color:#333;font-size:14px;line-height:1.6">{safe_msg}</div>'
        f'{button}'
        '<table role="presentation" width="100%" style="margin:20px 0 4px 0;border-top:1px solid #E4E4E7;'
        f'border-bottom:1px solid #E4E4E7">{rows}</table>'
        '</td></tr>'
        '<tr><td style="padding:20px 30px;background:#FAFAFA;border-top:1px solid #E4E4E7;'
        'border-radius:0 0 8px 8px">'
        f'<p style="color:#888;font-size:12px;margin:0;line-height:1.5">Sent by '
        f'{escape(EMAIL_FROM_NAME)}. Use the button above to download your PDF copy. '
        'We never ask for your password or card details by email.</p>'
        '</td></tr></table></div>')
