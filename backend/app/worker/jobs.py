"""Defer a background job from the web process."""

import logging
import threading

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
    except Exception:
        log.exception("could not queue %s %s", task_name, kwargs)
        return False
    wake_worker()
    return True


def wake_worker() -> None:
    """Hosted, the worker sleeps between calls (see app.worker.http). Poke it so the job starts
    now instead of at the next scheduled tick. Best effort: the tick is the safety net."""
    url = get_settings().worker_url
    if url:
        threading.Thread(target=_poke, args=(url.rstrip("/"),), daemon=True).start()


def _poke(url: str) -> None:
    import google.auth.transport.requests
    import httpx
    from google.oauth2 import id_token

    try:
        # The worker is private; Cloud Run lets this service in by its identity token.
        token = id_token.fetch_id_token(google.auth.transport.requests.Request(), url)
        # The call returns when the queue is drained, which keeps the worker's CPU on meanwhile.
        httpx.post(f"{url}/tick", headers={"Authorization": f"Bearer {token}"}, timeout=900)
    except Exception as exc:
        log.warning("could not wake the worker (the next tick will run the job): %s", exc)
