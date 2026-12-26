import asyncio
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend.agents.follow_up import follow_up_node
from mcp_servers.notification import server, store


class TestFollowUp(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(store, "DB_PATH", Path(folder) / "inbox.db"))
        self.case = {
            "complaint_id": "CF-1", "cycle_id": "first", "status": "assigned",
            "remind_at": "2030-01-02T09:00Z", "due_at": "2030-01-02T10:00Z",
            "reminder_recipient_id": "T01", "escalation_recipient_id": "ADMIN",
            "follow_up_events": {},
        }
        self.guard = asyncio.Lock()
        self.notify = AsyncMock(side_effect=server.create_in_app_notification)

    @asynccontextmanager
    async def open_case(self, complaint_id):
        async with self.guard:
            yield self.case if self.case["complaint_id"] == complaint_id else None

    async def check(self, now="2030-01-02T10:05Z", complaint_id="CF-1"):
        update = await follow_up_node({"complaint_id": complaint_id}, open_case=self.open_case,
                                      notify=self.notify, now=now)
        return update["follow_up_result"]

    async def test_before_reminder_and_exact_boundaries(self):
        self.assertEqual((await self.check("2030-01-02T08:59Z"))["action"], "no_action")
        self.assertEqual((await self.check("2030-01-02T14:30+05:30"))["action"], "reminder")
        self.assertEqual((await self.check("2030-01-02T09:59Z"))["action"], "no_action")
        event = (await self.check("2030-01-02T10:00Z"))["event"]
        self.assertEqual(event["kind"], "escalation")
        self.assertEqual(event["recipient_id"], "ADMIN")
        self.assertEqual(len(self.case["follow_up_events"]), 2)

    async def test_late_first_check_skips_reminder(self):
        self.assertEqual((await self.check())["action"], "escalation")
        self.assertEqual((await self.check("2030-01-02T09:30Z"))["action"], "no_action")
        self.notify.assert_awaited_once()

    async def test_uses_current_status_after_waiting_for_case(self):
        async with self.guard:
            task = asyncio.create_task(self.check())
            await asyncio.sleep(0)
            self.case["status"] = "resolved"
        self.assertEqual((await task)["action"], "no_action")
        self.case["status"] = "closed"
        self.assertEqual((await self.check())["action"], "no_action")
        self.notify.assert_not_awaited()

    async def test_concurrent_checks_record_one_event(self):
        results = await asyncio.gather(self.check(), self.check())
        self.assertCountEqual([r["action"] for r in results], ["escalation", "no_action"])
        self.notify.assert_awaited_once()
        self.assertEqual(len(server.list_in_app_notifications("ADMIN")), 1)

    async def test_lost_receipt_retries_without_duplicate_delivery(self):
        def lose_receipt(**arguments):
            server.create_in_app_notification(**arguments)
            raise ConnectionError("lost receipt")

        self.notify.side_effect = lose_receipt
        with self.assertRaises(ConnectionError):
            await self.check()
        self.assertEqual(self.case["follow_up_events"], {})
        self.notify.side_effect = server.create_in_app_notification
        event = (await self.check())["event"]
        inbox = server.list_in_app_notifications("ADMIN")
        self.assertEqual([row["notification_id"] for row in inbox], [event["notification_id"]])

    async def test_failed_delivery_is_not_recorded(self):
        self.notify.side_effect = None
        self.notify.return_value = {"status": "failed"}
        with self.assertRaisesRegex(RuntimeError, "receipt"):
            await self.check()
        self.assertEqual(self.case["follow_up_events"], {})

    async def test_reopen_requires_new_cycle_for_new_escalation(self):
        original = (await self.check())["event"]
        self.case["cycle_id"] = "reopened-2"
        second = (await self.check())["event"]
        self.assertNotEqual(original["event_id"], second["event_id"])
        self.assertEqual(len(server.list_in_app_notifications("ADMIN")), 2)

    async def test_unknown_or_incomplete_case_needs_review(self):
        self.assertEqual((await self.check(complaint_id="unknown"))["action"], "needs_review")
        for changes in [{"status": "unknown"}, {"due_at": None}, {"due_at": "bad"},
                        {"due_at": "2030-01-02T10:00"}, {"remind_at": self.case["due_at"]},
                        {"cycle_id": ""}, {"escalation_recipient_id": None}]:
            with self.subTest(changes=changes), patch.dict(self.case, changes):
                self.assertEqual((await self.check())["action"], "needs_review")
        self.notify.assert_not_awaited()

    async def test_optional_reminder(self):
        del self.case["remind_at"]
        self.assertEqual((await self.check("2030-01-02T09:30Z"))["action"], "no_action")
        self.assertEqual((await self.check())["action"], "escalation")
