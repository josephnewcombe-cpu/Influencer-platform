"""Command-line tools.

python -m app.cli backtest <creator-id>     replay the verdict rules over a creator's history
python -m app.cli simulate                  false-winner and detection rates under pure luck
"""

from __future__ import annotations

import argparse
import json
import uuid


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
    args = parser.parse_args()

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
