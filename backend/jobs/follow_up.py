"""Send reminders and escalations for real complaints, periodically or as a one-shot scheduled job.

It runs outside the graph, which only saves the plan. See docs/graph-design.md, section 8.
"""

import argparse
import asyncio
import logging
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv

from backend.agents.follow_up import check_follow_up
from backend.agents.follow_up_client import notification_client

from .complaint_cases import ComplaintCases


log = logging.getLogger(__name__)


async def scan_once(source, *, connect=notification_client, now=None):
    """List candidate IDs once. The agent reads each current case before acting."""
    counts = Counter()
    ids = await source.candidate_ids()
    if ids:
        async with connect() as notify:
            for complaint_id in ids:
                try:
                    async with asyncio.timeout(30):
                        result = await check_follow_up(complaint_id, source.open_case, notify, now=now)
                except Exception:
                    counts["failed"] += 1
                    log.exception("Follow-up failed for %s", complaint_id)
                    continue
                action = result["action"]
                counts[action] += 1
                if action != "no_action":
                    log.info("%s %s: %s", complaint_id, action, result["reason"])
    log.info("Scanned %d candidates: %s", len(ids), dict(counts))
    return counts


async def run_periodically(source, interval_seconds=60, *, connect=notification_client):
    """Reconnect each scan and wait after completion so slow scans cannot pile up."""
    if interval_seconds <= 0:
        raise ValueError("Interval must be positive")
    while True:
        try:
            await scan_once(source, connect=connect)
        except Exception:
            log.exception("Follow-up scan failed; retrying next interval")
        await asyncio.sleep(interval_seconds)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true",
                        help="Use the local synthetic case store instead of the real complaints.")
    parser.add_argument("--once", action="store_true", help="Run one scan and exit.")
    parser.add_argument("--interval-seconds", type=int, default=60)
    args = parser.parse_args()
    if args.interval_seconds <= 0:
        parser.error("--interval-seconds must be positive")

    if args.demo:
        from playground.follow_up_cases import DemoCases

        source = DemoCases()
    else:
        source = ComplaintCases()
    if args.once:
        counts = await scan_once(source)
        return 1 if counts["failed"] else 0
    await run_periodically(source, args.interval_seconds)


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for name in ("httpx", "mcp"):  # they log every single request
        logging.getLogger(name).setLevel(logging.WARNING)
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:
        pass
