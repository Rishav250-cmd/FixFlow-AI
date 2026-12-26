import asyncio
import tempfile
import unittest
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from backend.jobs.follow_up import run_periodically, scan_once
from mcp_servers.notification import server, store
from playground.follow_up_cases import DemoCases


class TestFollowUpJob(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(store, "DB_PATH", folder / "inbox.db"))
        self.path = folder / "cases.db"
        self.now = datetime(2030, 1, 2, 12, tzinfo=timezone.utc)
        self.source = DemoCases(self.path, now=self.now)

    @asynccontextmanager
    async def connect(self):
        async def notify(**args):
            await asyncio.sleep(0)  # Let competing scans reach the same case.
            return server.create_in_app_notification(**args)
        yield notify

    async def scan(self, source=None, minutes=0, connect=None):
        return await scan_once(source or self.source, connect=connect or self.connect,
                               now=self.now + timedelta(minutes=minutes))

    def deliveries(self):
        with store.database() as db:
            return [tuple(row) for row in db.execute(
                "SELECT complaint_id, kind FROM notifications ORDER BY complaint_id, kind")]

    async def test_repeated_scans_and_restart(self):
        first = await self.scan()
        self.assertEqual(first, {"reminder": 1, "escalation": 1})
        restart = DemoCases(self.path, now=self.now + timedelta(hours=1))
        self.assertEqual(await self.scan(restart), {"no_action": 2})
        self.assertEqual(await self.scan(restart, minutes=5), {"escalation": 1, "no_action": 1})
        self.assertEqual(await self.scan(restart, minutes=6), {"no_action": 2})
        self.assertEqual(self.deliveries(), [("CF-WORKER-1", "escalation"),
                                             ("CF-WORKER-1", "reminder"), ("CF-WORKER-2", "escalation")])
        async with restart.open_case("CF-WORKER-1") as case:
            self.assertEqual(len(case["follow_up_events"]), 2)

    async def test_overlapping_scans_send_once(self):
        other = DemoCases(self.path, now=self.now)
        a, b = await asyncio.gather(self.scan(), self.scan(other))
        self.assertEqual(a + b, {"reminder": 1, "escalation": 1, "no_action": 2})
        self.assertEqual(len(self.deliveries()), 2)

    async def test_lost_receipt_does_not_block_next_case_or_duplicate_on_retry(self):
        @asynccontextmanager
        async def broken():
            async def notify(**args):
                receipt = server.create_in_app_notification(**args)
                if args["kind"] == "reminder":
                    raise ConnectionError("lost response")
                return receipt
            yield notify

        with self.assertLogs("backend.jobs.follow_up", level="ERROR"):
            self.assertEqual(await self.scan(connect=broken), {"failed": 1, "escalation": 1})
        self.assertEqual(await self.scan(), {"reminder": 1, "no_action": 1})
        self.assertEqual(len(self.deliveries()), 2)

    async def test_resolved_after_listing_is_skipped(self):
        original = self.source.candidate_ids

        async def stale_candidates():
            ids = await original()
            async with self.source.open_case(ids[0]) as case:
                case["status"] = "closed"
            return ids

        with patch.object(self.source, "candidate_ids", stale_candidates):
            self.assertEqual(await self.scan(), {"no_action": 1, "escalation": 1})
        self.assertEqual(self.deliveries(), [("CF-WORKER-2", "escalation")])

    async def test_periodic_loop_reconnects_after_outage_and_can_stop(self):
        recovered = asyncio.Event()
        attempts = 0

        @asynccontextmanager
        async def flaky():
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise ConnectionError("offline")
            async with self.connect() as notify:
                yield notify
            recovered.set()

        with self.assertLogs("backend.jobs.follow_up", level="ERROR"):
            task = asyncio.create_task(run_periodically(self.source, 0.01, connect=flaky))
            try:
                await asyncio.wait_for(recovered.wait(), timeout=3)
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
        self.assertGreaterEqual(attempts, 2)
