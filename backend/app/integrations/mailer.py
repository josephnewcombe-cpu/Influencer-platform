"""Sending the sign-in email. Development logs the link; hosted, any SMTP provider delivers it."""

from __future__ import annotations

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


def send_login_link(to: str, link: str) -> None:
    s = get_settings()
    if s.mail_mode != "smtp":
        outbox.append((to, link))
        del outbox[:-50]
        log.info("sign-in link for %s: %s", to, link)
        return
    msg = build_message(to, link, s.mail_from)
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
