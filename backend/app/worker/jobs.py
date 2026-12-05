"""Defer a background job from the web process."""

import logging

from app.config import get_settings

log = logging.getLogger(__name__)


def defer(task_name: str, **kwargs) -> bool:
    """Queue a job. A failure is logged, not raised: the record it acts on is already saved,
    and the periodic jobs pick up anything left behind."""
    if get_settings().jobs == "off":
        return False
    from app.worker import app as worker

    try:
        getattr(worker, task_name).defer(**kwargs)
        return True
    except Exception:
        log.exception("could not queue %s %s", task_name, kwargs)
        return False
