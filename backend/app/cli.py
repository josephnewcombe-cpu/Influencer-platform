"""Command-line tools.

python -m app.cli backtest <creator-id>     replay the verdict rules over a creator's history
python -m app.cli migrate                   bring the database up to date (run on every deploy)
python -m app.cli simulate                  false-winner and detection rates under pure luck
"""

from __future__ import annotations

import argparse
import json
import uuid


def migrate() -> None:
    """Apply the app's migrations, and the job queue's own tables the first time."""
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text

    from app.db import get_engine
    from app.worker.app import app as worker

    backend = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    command.upgrade(cfg, "head")
    with get_engine().connect() as conn:
        has_queue = conn.scalar(text("select to_regclass('procrastinate_jobs')")) is not None
    if not has_queue:
        with worker.open():
            worker.schema_manager.apply_schema()
        print("job queue tables created")
    try:  # a deploy can change what we read from each reel, so re-read every connected account
        with worker.open():
            # In ten minutes, so the new worker (deployed after this step) is the one that runs it.
            worker.configure_task("app.worker.app.refresh_accounts", schedule_in={"minutes": 10}).defer(timestamp=0)
        print("account refresh queued")
    except Exception as exc:  # never fail a deploy over this; the six-hourly run will catch up
        print(f"account refresh not queued: {exc}")
    print("database is up to date")


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backtest")
    b.add_argument("creator_id")
    b.add_argument("--json", action="store_true")
    s = sub.add_parser("simulate")
    s.add_argument("--variants", type=int, default=6)
    s.add_argument("--reach", type=int, default=1000)
    s.add_argument("--history", type=int, default=20)
    s.add_argument("--trials", type=int, default=1000)
    sub.add_parser("migrate")
    args = parser.parse_args()

    if args.cmd == "migrate":
        migrate()
        return

    if args.cmd == "simulate":
        from app.domain.backtest import simulate_false_winner_rate as sim
        from app.services.verdicts import get_thresholds

        t = get_thresholds()
        kw = dict(n_variants=args.variants, reach=args.reach, n_history=args.history, trials=args.trials, t=t)
        print(f"{args.variants} variants, reach {args.reach} each, {args.history} posts of history")
        print(f"  nothing differs: a winner is called in {sim(**kw)['winner_rate']:.0%} of tests")
        for lift in (1.5, 2.0, 3.0):
            print(f"  one variant truly {lift}x better: found in {sim(**kw, lift=lift)['correct_winner_rate']:.0%}")
        return

    from app.db import session_factory
    from app.models import Creator
    from app.services.backtest import report

    with session_factory()() as session:
        creator = session.get(Creator, uuid.UUID(args.creator_id))
        if creator is None:
            raise SystemExit("No such creator.")
        rep = report(session, creator)
    if args.json:
        print(json.dumps(rep, indent=2, default=str))
        return
    print(f"{rep['posts']} posts, lead metric {rep['lead_metric']}")
    print("Stand-outs, scored only against what came before them:")
    for r in rep["stand_outs"]:
        print(f"  {r['published_at'][:10]}  z={r['z']:.1f}  reach={r['reach']}  {r['label']}")
    print("Sweep (min reach, target rate -> posts readable, stand-outs, share):")
    for row in rep["sweep"]:
        share = "-" if row["stand_out_share"] is None else f"{row['stand_out_share']:.0%}"
        print(f"  {row['min_reach']:>5} {row['target_rate']:>5.2f} -> {row['read']:>4} {row['stand_outs']:>3} {share}")


if __name__ == "__main__":
    main()
