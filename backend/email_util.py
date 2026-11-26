"""Resend email helper with the required safety gate."""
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

EMAIL_FROM_NAME = os.environ.get("EMAIL_FROM_NAME", "Hapo Books")
EMAIL_REPLY_TO = os.environ.get("EMAIL_REPLY_TO")
EMAIL_FROM_EMAIL = os.environ.get("EMAIL_FROM_EMAIL")
RESEND_API_KEY = os.environ.get("RESEND_API_KEY")
EMAIL_CC = os.environ.get("EMAIL_CC")
OTP_EXPIRY_MINUTES = 5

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


def _assert_safe_email(subject: str, html: str, *, allow_local_http_links: bool = False) -> None:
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
        parsed = urlparse(low)
        is_local_http = (
            allow_local_http_links
            and parsed.scheme == "http"
            and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            and parsed.username is None
            and parsed.password is None
        )
        if not low.startswith("https://") and not is_local_http:
            raise ValueError(f"Email links/assets must be absolute https: {url!r} (G3)")
        if is_local_http:
            continue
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
                     attachment_bytes: bytes = None, attachment_name: str = None, cc: bool = True,
                     allow_local_http_links: bool = False) -> str:
    _assert_safe_email(subject, html, allow_local_http_links=allow_local_http_links)
    if not RESEND_API_KEY or not EMAIL_FROM_EMAIL:
        raise HTTPException(
            status_code=503,
            detail="Resend email is not configured. Set RESEND_API_KEY and EMAIL_FROM_EMAIL.",
        )
    reply = reply_to or EMAIL_REPLY_TO
    cc_list = [EMAIL_CC] if (cc and EMAIL_CC and EMAIL_CC != to) else None
    try:
        return await _send_via_resend(to, subject, html, reply, cc_list, attachment_bytes, attachment_name)
    except httpx.HTTPStatusError as e:
        code = e.response.status_code
        logger.error(f"Email send failed: {code} {e.response.text}")
        if code == 429:
            raise HTTPException(status_code=429, detail="Email service is busy — please retry in a minute.")
        if code == 422:
            raise HTTPException(status_code=400, detail="The recipient email address looks undeliverable.")
        raise HTTPException(status_code=502, detail="Failed to send email — please try again.")
    except httpx.RequestError as e:
        logger.error(f"Email send error: {e}")
        raise HTTPException(status_code=502, detail="Failed to send email through Resend.") from e


_EMAIL_FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"


def _email_wrap(entity_name: str, logo_url: str, inner: str, preheader: str = "", accent: str = "#002FA7") -> str:
    """Shared modern shell: soft-grey canvas, rounded white card, accent header,
    tidy footer with the accounts contact. All markup server-side (G4)."""
    if logo_url:
        brand = (f'<img src="{escape(logo_url)}" alt="{escape(entity_name)}" '
                 'style="max-height:40px;max-width:190px;display:block;border:0" />')
    else:
        brand = (f'<span style="font-family:{_EMAIL_FONT};font-size:19px;font-weight:800;'
                 f'color:{accent};letter-spacing:-0.3px">{escape(entity_name)}</span>')
    contact = escape(EMAIL_REPLY_TO or "")
    contact_line = (f'Questions? Email <a href="mailto:{contact}" '
                    f'style="color:{accent};text-decoration:none;font-weight:600">{contact}</a><br/>' if contact else "")
    pre = (f'<span style="display:none!important;visibility:hidden;opacity:0;color:transparent;'
           f'height:0;width:0;overflow:hidden">{escape(preheader)}</span>' if preheader else "")
    return (
        f'<!DOCTYPE html><html><body style="margin:0;padding:0;background:#EEF2FA">{pre}'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="background:#EEF2FA;background-image:radial-gradient(ellipse at 12% 0%,#DBE7FF 0%,transparent 42%),'
        f'radial-gradient(ellipse at 88% 100%,#DFF3F3 0%,transparent 45%);padding:40px 12px;'
        f'font-family:{_EMAIL_FONT}"><tr><td align="center">'
        f'<table role="presentation" width="560" cellpadding="0" cellspacing="0" '
        f'style="max-width:560px;width:100%;background:#FFFFFF;background:rgba(255,255,255,0.84);'
        f'border:1px solid rgba(255,255,255,0.94);border-radius:20px;'
        f'box-shadow:0 24px 65px rgba(38,63,112,0.16),inset 0 1px 0 rgba(255,255,255,0.9);'
        f'backdrop-filter:blur(20px) saturate(150%);-webkit-backdrop-filter:blur(20px) saturate(150%)">'
        f'<tr><td style="height:5px;padding:0;background:{accent};font-size:0;line-height:0">&nbsp;</td></tr>'
        f'<tr><td style="padding:24px 34px;background:#F8FAFF;background:rgba(248,250,255,0.72);'
        f'border-bottom:1px solid rgba(221,231,247,0.78)">'
        f'<table role="presentation" width="100%"><tr>'
        f'<td align="left">{brand}</td>'
        f'<td align="right"><span style="display:inline-block;padding:7px 10px;border-radius:999px;'
        f'background:#EDF2FF;font-family:{_EMAIL_FONT};font-size:10px;font-weight:700;'
        f'letter-spacing:1.2px;color:{accent}">ACCOUNTS</span></td>'
        f'</tr></table></td></tr>'
        f'<tr><td style="padding:38px 34px">{inner}</td></tr>'
        f'<tr><td style="padding:22px 34px;background:#F8FAFF;background:rgba(248,250,255,0.72);'
        f'border-top:1px solid rgba(221,231,247,0.78);'
        f'border-radius:0 0 20px 20px">'
        f'<p style="margin:0;font-family:{_EMAIL_FONT};font-size:12px;line-height:1.7;color:#98A2B3">'
        f'{contact_line}'
        f'Sent by {escape(EMAIL_FROM_NAME)}. We\'ll never ask for your password or card details by email.'
        f'</p></td></tr>'
        f'</table></td></tr></table></body></html>')


def render_email(entity_name: str, heading: str, message: str, meta_rows: list,
                 logo_url: str = None, download_url: str = None,
                 download_label: str = "Download PDF", accent: str = "#002FA7",
                 pay_url: str = None, pay_label: str = "Pay now") -> str:
    """Branded transactional email for invoices/quotes/bills: heading, message,
    prominent CTAs and a meta table. `message` is escaped (G4)."""
    safe_msg = escape(message or "").replace("\n", "<br/>")
    cells = []
    if pay_url:
        cells.append(_cta(pay_url, pay_label, accent, primary=True))
    if download_url:
        cells.append(_cta(download_url, download_label, accent, primary=not pay_url))
    button = ('<table role="presentation" cellpadding="0" cellspacing="0" style="margin:6px 0 4px"><tr>'
              + '<td style="width:10px"></td>'.join(cells) + '</tr></table>') if cells else ""
    rows = "".join(
        f'<tr><td style="padding:11px 0;border-top:1px solid #EEF1F6;font-family:{_EMAIL_FONT};'
        f'font-size:13px;color:#667085">{escape(str(k))}</td>'
        f'<td style="padding:11px 0;border-top:1px solid #EEF1F6;font-family:{_EMAIL_FONT};'
        f'font-size:13px;color:#0B0B0F;font-weight:700;text-align:right">{escape(str(v))}</td></tr>'
        for k, v in meta_rows)
    inner = (
        f'<h1 style="margin:0 0 14px;font-family:{_EMAIL_FONT};font-size:22px;font-weight:800;'
        f'color:#0B0B0F;letter-spacing:-0.5px">{escape(heading)}</h1>'
        f'<div style="font-family:{_EMAIL_FONT};font-size:15px;line-height:1.7;color:#3F3F46">{safe_msg}</div>'
        f'<div style="margin:24px 0 8px">{button}</div>'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="background:#F7F8FA;border:1px solid #EEF1F6;border-radius:12px;padding:4px 18px;margin-top:14px">'
        f'{rows}</table>')
    return _email_wrap(entity_name, logo_url, inner, preheader=heading, accent=accent)


def _cta(url, label, accent, primary=True):
    bg = accent if primary else "#ffffff"
    fg = "#ffffff" if primary else accent
    return (f'<td style="border-radius:9px;background:{bg};border:2px solid {accent}">'
            f'<a href="{escape(url)}" style="display:inline-block;padding:12px 26px;'
            f'font-family:{_EMAIL_FONT};font-size:14px;font-weight:700;color:{fg};'
            f'text-decoration:none;letter-spacing:0.2px">{escape(label)} &rarr;</a></td>')


def render_statement_email(entity_name: str, contact_name: str, message: str, rows: list,
                           total_due: str, currency: str, as_of: str,
                           logo_url: str = None, accent: str = "#002FA7",
                           box_label: str = "TOTAL OUTSTANDING", summary: list = None) -> str:
    """Customer statement: open invoices table with per-invoice pay links.
    rows = [{number, date, due, total, balance, overdue, pay_url}]."""
    safe_msg = escape(message or "").replace("\n", "<br/>")
    th = (f'style="padding:9px 6px;font-family:{_EMAIL_FONT};font-size:10px;font-weight:700;'
          f'letter-spacing:1px;color:#98A2B3;text-align:left;border-bottom:1px solid #E6E8EC"')
    td = f'padding:10px 6px;font-family:{_EMAIL_FONT};font-size:13px;color:#0B0B0F;border-bottom:1px solid #EEF1F6'
    body = ""
    for r in rows:
        due_color = "#B42318" if r.get("overdue") else "#667085"
        pay = (f'<a href="{escape(r["pay_url"])}" style="color:{accent};font-weight:700;text-decoration:none">Pay</a>'
               if r.get("pay_url") else "")
        body += (f'<tr><td style="{td};font-weight:700">{escape(r["number"])}</td>'
                 f'<td style="{td};color:{due_color}">{escape(r["due"])}</td>'
                 f'<td style="{td};text-align:right">{escape(r["total"])}</td>'
                 f'<td style="{td};text-align:right;font-weight:700">{escape(r["balance"])}</td>'
                 f'<td style="{td};text-align:right">{pay}</td></tr>')
    summary_html = "".join(
        f'<tr><td style="padding:8px 0;border-top:1px solid #EEF1F6;font-family:{_EMAIL_FONT};font-size:13px;color:#667085">'
        f'{escape(k)}</td><td style="padding:8px 0;border-top:1px solid #EEF1F6;font-family:{_EMAIL_FONT};font-size:13px;'
        f'color:#0B0B0F;font-weight:700;text-align:right">{escape(currency)} {escape(v)}</td></tr>' for k, v in (summary or []))
    summary_tbl = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:-8px 0 20px">'
                   f'{summary_html}</table>') if summary else ""
    open_tbl = (
        (f'<div style="font-family:{_EMAIL_FONT};font-size:11px;font-weight:700;letter-spacing:1.4px;color:#98A2B3;'
         f'margin-bottom:4px">UNPAID INVOICES</div>' if summary else "")
        + f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
        f'<tr><th {th}>INVOICE</th><th {th}>DUE</th><th {th}>TOTAL</th><th {th}>BALANCE</th><th {th}></th></tr>'
        f'{body}</table>') if rows else ""
    inner = (
        f'<h1 style="margin:0 0 6px;font-family:{_EMAIL_FONT};font-size:22px;font-weight:800;'
        f'color:#0B0B0F;letter-spacing:-0.5px">Statement of Account</h1>'
        f'<div style="font-family:{_EMAIL_FONT};font-size:13px;color:#98A2B3;margin-bottom:16px">'
        f'{escape(contact_name)} &middot; {escape(as_of if " to " in as_of else "as at " + as_of)}</div>'
        f'<div style="font-family:{_EMAIL_FONT};font-size:15px;line-height:1.7;color:#3F3F46">{safe_msg}</div>'
        f'<div style="margin:22px 0;background:#F7F8FA;border:1px solid #EEF1F6;border-radius:12px;padding:18px 20px">'
        f'<div style="font-family:{_EMAIL_FONT};font-size:11px;font-weight:700;letter-spacing:1.4px;color:#98A2B3">{escape(box_label)}</div>'
        f'<div style="font-family:{_EMAIL_FONT};font-size:28px;font-weight:800;color:{accent};margin-top:4px">'
        f'{escape(currency)} {escape(total_due)}</div></div>'
        f'{summary_tbl}{open_tbl}')
    return _email_wrap(entity_name, logo_url, inner, preheader=f"Statement from {entity_name}", accent=accent)


def render_otp_email(code: str, minutes: int = OTP_EXPIRY_MINUTES) -> str:
    """Branded one-time login code email, sharing the invoice email shell."""
    accent = "#002FA7"
    inner = (
        f'<h1 style="margin:0 0 12px;font-family:{_EMAIL_FONT};font-size:22px;font-weight:800;'
        f'color:#0B0B0F;letter-spacing:-0.5px">Your login code</h1>'
        f'<div style="font-family:{_EMAIL_FONT};font-size:15px;line-height:1.7;color:#3F3F46">'
        f'Enter this code to finish signing in. It expires in {minutes} minutes.</div>'
        f'<div style="margin:26px 0;background:#EEF3FF;background:rgba(226,235,255,0.74);'
        f'border:1px solid rgba(177,197,245,0.62);border-radius:16px;padding:24px;text-align:center;'
        f'box-shadow:0 10px 28px rgba(48,80,150,0.08),inset 0 1px 0 rgba(255,255,255,0.8);'
        f'backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px)">'
        f'<div style="font-family:{_EMAIL_FONT};font-size:40px;font-weight:800;letter-spacing:12px;'
        f'color:{accent}">{escape(code)}</div></div>'
        f'<div style="font-family:{_EMAIL_FONT};font-size:13px;line-height:1.6;color:#98A2B3">'
        f'If you didn\'t try to sign in, you can safely ignore this email — your account stays secure.</div>')
    return _email_wrap("Books", None, inner, preheader="Your login code", accent=accent)


def render_password_reset_otp_email(code: str, minutes: int = OTP_EXPIRY_MINUTES) -> str:
    """Branded one-time code email for resetting an account password."""
    accent = "#002FA7"
    inner = (
        f'<h1 style="margin:0 0 12px;font-family:{_EMAIL_FONT};font-size:22px;font-weight:800;'
        f'color:#0B0B0F;letter-spacing:-0.5px">Reset your Hapo Books password</h1>'
        f'<div style="font-family:{_EMAIL_FONT};font-size:15px;line-height:1.7;color:#3F3F46">'
        f'Enter this code to choose a new password. It expires in {minutes} minutes.</div>'
        f'<div style="margin:26px 0;background:#EEF3FF;background:rgba(226,235,255,0.74);'
        f'border:1px solid rgba(177,197,245,0.62);border-radius:16px;padding:24px;text-align:center;'
        f'box-shadow:0 10px 28px rgba(48,80,150,0.08),inset 0 1px 0 rgba(255,255,255,0.8);'
        f'backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px)">'
        f'<div style="font-family:{_EMAIL_FONT};font-size:40px;font-weight:800;letter-spacing:12px;'
        f'color:{accent}">{escape(code)}</div></div>'
        f'<div style="font-family:{_EMAIL_FONT};font-size:13px;line-height:1.6;color:#98A2B3">'
        f'If you didn\'t request a password reset, ignore this email. Your password will not change.</div>')
    return _email_wrap(
        "Books",
        None,
        inner,
        preheader="Reset your Hapo Books password",
        accent=accent,
    )


def render_invitation_email(full_name: str, email: str, invitation_url: str,
                            expiry_days: int = 7) -> str:
    """Invitation email with a single-use link for creating the account password."""
    accent = "#002FA7"
    inner = (
        f'<h1 style="margin:0 0 12px;font-family:{_EMAIL_FONT};font-size:22px;font-weight:800;'
        f'color:#0B0B0F;letter-spacing:-0.5px">You have been invited to Hapo Books</h1>'
        f'<div style="font-family:{_EMAIL_FONT};font-size:15px;line-height:1.7;color:#3F3F46">'
        f'Hello {escape(full_name)}, an administrator invited <b>{escape(email)}</b> to the Hapo Books platform. '
        f'Use the secure link below to accept your invitation and create your password. '
        f'You will verify your email with a one-time code before signing in.</div>'
        f'<div style="margin:24px 0">{_cta(invitation_url, "Accept invitation", accent)}</div>'
        f'<div style="font-family:{_EMAIL_FONT};font-size:13px;line-height:1.6;color:#98A2B3">'
        f'This single-use link expires in {expiry_days} days. If you were not expecting this invitation, '
        f'you can ignore this email.</div>')
    return _email_wrap(
        "Books",
        None,
        inner,
        preheader="Accept your Hapo Books invitation",
        accent=accent,
    )
