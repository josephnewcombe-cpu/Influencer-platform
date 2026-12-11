"""The worker as a Cloud Run service that sleeps until there is something to do.

A normal Procrastinate worker runs forever, which on Cloud Run means paying for an idle machine.
Here the worker is an HTTP service with one route. Each call wakes it, it works through the
queue, answers, and Cloud Run scales it back to zero:

  POST /tick?periodic=1   from Cloud Scheduler every minute: queue the regular jobs, then drain
  POST /tick              from the web app right after it queues a job, so a render starts at once

The service is deployed private, so Cloud Run's IAM check is the authentication: only the
scheduler's and the web app's service accounts can call it.

Run locally with:  uvicorn app.worker.http:app --port 8081
"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI
from procrastinate import exceptions

from app.worker.app import app as worker
from app.worker.app import (
    collect_due,
    daily_today,
    publish_due,
    refresh_accounts,
    refresh_followers,
    weekly_ideas,
)

logging.basicConfig(level=logging.INFO)  # so each job's start, end and result reach the service logs
log = logging.getLogger(__name__)
_draining = asyncio.Lock()


@asynccontextmanager
async def lifespan(_: FastAPI):
    async with worker.open_async():
        yield


app = FastAPI(title="Creator testing platform worker", lifespan=lifespan)


# Once-a-day and once-a-week jobs: queued on the first tick at or after their time (UTC), and
# recorded in periodic_run so they run once per period. Matching one exact minute would skip a day
# whenever that minute's tick goes missing, which Cloud Scheduler does now and then.
DAILY = [(daily_today, 5 * 60)]  # minutes after midnight UTC
WEEKLY = [(weekly_ideas, 5 * 60 + 30)]  # Mondays
# Jobs that run several times a day, the same way: (job, every so many minutes, minutes into each
# stretch). Each stretch of the day is its own period, so a missed tick only delays the job.
EVERY = [(refresh_accounts, 6 * 60, 15), (refresh_followers, 60, 40)]

CLAIM = """
INSERT INTO periodic_run (name, period) VALUES (%(name)s, %(period)s)
ON CONFLICT DO NOTHING RETURNING name
"""
RELEASE = "DELETE FROM periodic_run WHERE name = %(name)s AND period = %(period)s"
PRUNE = "DELETE FROM periodic_run WHERE queued_at < now() - interval '60 days'"


def due_once(now: float) -> list[tuple[object, str]]:
    """The daily and weekly jobs whose time has come, each with the period it is for."""
    at = datetime.fromtimestamp(now, UTC)
    minute = at.hour * 60 + at.minute
    out = [(task, at.date().isoformat()) for task, start in DAILY if minute >= start]
    for task, every, offset in EVERY:
        if minute % every >= offset:
            out.append((task, f"{at.date().isoformat()}/{minute // every}"))
    year, week, weekday = at.isocalendar()
    for task, start in WEEKLY:
        if weekday > 1 or minute >= start:
            out.append((task, f"{year}-W{week:02d}"))
    return out


async def _queue_once(task, period: str, now: float) -> bool:
    claimed = await worker.connector.execute_query_all_async(CLAIM, name=task.name, period=period)
    if not claimed:
        return False  # already queued for this period
    try:
        await task.defer_async(timestamp=int(now))
    except exceptions.AlreadyEnqueued:
        pass  # one is waiting already: that one counts for this period
    except Exception:
        # Not queued after all: give the next tick the chance.
        await worker.connector.execute_query_async(RELEASE, name=task.name, period=period)
        raise
    return True


async def queue_periodic(now: float) -> list[str]:
    """What Procrastinate's own clock would queue if a worker were always running."""
    queued = []
    due = [publish_due]
    if int(now // 60) % 10 == 0:
        due.append(collect_due)
    for task in due:
        try:
            await task.defer_async(timestamp=int(now))
            queued.append(task.name)
        except exceptions.AlreadyEnqueued:
            pass  # the last one has not run yet; one in the queue is enough
    for task, period in due_once(now):
        try:
            if await _queue_once(task, period, now):
                queued.append(task.name)
        except Exception:
            log.exception("could not queue %s for %s", task.name, period)
    if refresh_followers.name in queued:  # once an hour: the hourly claims would otherwise pile up
        try:
            await worker.connector.execute_query_async(PRUNE)
        except Exception:
            log.exception("could not prune periodic_run")
    return queued


async def rescue_stalled() -> int:
    """Jobs whose worker vanished mid-run (Cloud Run can stop an instance) go back in the queue."""
    stalled = list(await worker.job_manager.get_stalled_jobs())
    for job in stalled:
        await worker.job_manager.retry_job(job)
    return len(stalled)


@app.post("/tick")
async def tick(periodic: bool = False):
    queued = await queue_periodic(time.time()) if periodic else []
    if _draining.locked():
        # Another call on this instance is already working through the queue and will reach
        # anything just added.
        return {"queued": queued, "busy": True}
    async with _draining:
        rescued = await rescue_stalled()
        await worker.run_worker_async(
            wait=False, concurrency=2, listen_notify=False, install_signal_handlers=False, delete_jobs="successful"
        )
    return {"queued": queued, "rescued": rescued, "busy": False}


@app.get("/health")
async def health():
    return {"ok": True}
