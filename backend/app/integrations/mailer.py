"""Sending the sign-in email and the "something is waiting for you" notices.

Development logs them; hosted, any SMTP provider delivers them.
"""

from __future__ import annotations

import html
import logging
import smtplib
from email.message import EmailMessage

from app.config import get_settings

log = logging.getLogger(__name__)

# Tests read sent links from here instead of a mailbox.
outbox: list[tuple[str, str]] = []


def build_message(to: str, link: str, sender: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = "Your sign-in link"
    msg.set_content(
        "Tap the link below to sign in. It works once and expires in 15 minutes.\n\n"
        f"{link}\n\n"
        "If you didn't ask for this, you can ignore this email."
    )
    msg.add_alternative(
        "<p>Tap the button to sign in. It works once and expires in 15 minutes.</p>"
        f'<p><a href="{link}" style="display:inline-block;padding:12px 20px;background:#1c1917;color:#fff;'
        'border-radius:12px;text-decoration:none">Sign in</a></p>'
        "<p>If you didn't ask for this, you can ignore this email.</p>",
        subtype="html",
    )
    return msg


def build_notice(to: str, subject: str, body: str, button: str, link: str, sender: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    why = "You get these emails because you run tests in Creator testing."
    msg.set_content(f"{body}\n\n{button}: {link}\n\n{why}")
    msg.add_alternative(
        f"<p>{html.escape(body)}</p>"
        f'<p><a href="{html.escape(link, quote=True)}" style="display:inline-block;padding:13px 22px;'
        f'background:#111111;color:#fff;border-radius:40px;text-decoration:none">{html.escape(button)}</a></p>'
        f'<p style="color:#888888;font-size:13px">{why}</p>',
        subtype="html",
    )
    return msg


# Tests read sent notices from here: (to, subject, link).
notices: list[tuple[str, str, str]] = []


def send_notice(to: str, subject: str, body: str, button: str, link: str) -> None:
    """Tell a creator that something is waiting for them. Development only logs it."""
    s = get_settings()
    if s.mail_mode != "smtp":
        notices.append((to, subject, link))
        del notices[:-50]
        log.info("notice for %s: %s (%s)", to, subject, link)
        return
    _send(build_notice(to, subject, body, button, link, s.mail_from))


def send_login_link(to: str, link: str) -> None:
    s = get_settings()
    if s.mail_mode != "smtp":
        outbox.append((to, link))
        del outbox[:-50]
        log.info("sign-in link for %s: %s", to, link)
        return
    _send(build_message(to, link, s.mail_from))


def _send(msg: EmailMessage) -> None:
    s = get_settings()
    if s.smtp_port == 465:
        server: smtplib.SMTP = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=15)
    else:
        server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15)
    with server:
        if s.smtp_port != 465:
            server.starttls()
        if s.smtp_user:
            server.login(s.smtp_user, s.smtp_password)
        server.send_message(msg)
