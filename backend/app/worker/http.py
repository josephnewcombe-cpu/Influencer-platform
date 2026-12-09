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

from fastapi import FastAPI
from procrastinate import exceptions

from app.worker.app import app as worker
from app.worker.app import collect_due, daily_today, publish_due, refresh_accounts, weekly_ideas

logging.basicConfig(level=logging.INFO)  # so each job's start, end and result reach the service logs
log = logging.getLogger(__name__)
_draining = asyncio.Lock()


@asynccontextmanager
async def lifespan(_: FastAPI):
    async with worker.open_async():
        yield


app = FastAPI(title="Creator testing platform worker", lifespan=lifespan)


async def queue_periodic(now: float) -> list[str]:
    """What Procrastinate's own clock would queue if a worker were always running."""
    queued = []
    due = [publish_due]
    if int(now // 60) % 10 == 0:
        due.append(collect_due)
    if int(now // 60) % 360 == 15:
        due.append(refresh_accounts)
    # Daily and weekly jobs, at the times their cron lines give (UTC).
    minute_of_day = int(now // 60) % 1440
    if minute_of_day == 5 * 60:
        due.append(daily_today)
    # 1970-01-01 was a Thursday, so Monday is day 4 of each week counted from it.
    if minute_of_day == 5 * 60 + 30 and int(now // 86400) % 7 == 4:
        due.append(weekly_ideas)
    for task in due:
        try:
            await task.defer_async(timestamp=int(now))
            queued.append(task.name)
        except exceptions.AlreadyEnqueued:
            pass  # the last one has not run yet; one in the queue is enough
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
