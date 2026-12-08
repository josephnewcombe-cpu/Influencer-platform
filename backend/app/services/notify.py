"""Bringing the creator back: an email when a result is in or a test needs them.

A failed email never breaks the work that triggered it.
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.config import get_settings
from app.integrations import mailer
from app.models import Creator

log = logging.getLogger(__name__)


def tell(session: Session, creator_id, subject: str, body: str, button: str, path: str) -> bool:
    creator = session.get(Creator, creator_id)
    if creator is None or not creator.email:
        return False
    link = get_settings().public_base_url.rstrip("/") + path
    try:
        mailer.send_notice(creator.email, subject, body, button, link)
    except Exception:
        log.exception("could not send notice %r to creator %s", subject, creator_id)
        return False
    return True
