"""Test the follow-up worker with real complaints, a temporary database and a simulated time.

The agent and the Complaint and Notification tools are real. Only the network is left out.
Set TEST_DATABASE_URL to run them.
"""

import asyncio
import json
import tempfile
import unittest
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from mcp.server.fastmcp.exceptions import ToolError as ServerToolError

from backend.agents.scheduling import ToolError
from backend.jobs import follow_up
from backend.jobs.complaint_cases import ComplaintCases
from backend.jobs.follow_up import scan_once
from mcp_servers.complaint import server as complaints
from mcp_servers.notification import server as notifications, store as inbox
from tests.database import needs_database, run_sql, temporary_database


REMIND_AT = datetime.fromisoformat("2030-01-02T14:00+05:30")
DUE_AT = datetime.fromisoformat("2030-01-02T15:00+05:30")
OVERDUE = DUE_AT + timedelta(minutes=5)


@needs_database
class TestFollowUpWorker(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        temporary_database(cls)

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(inbox, "DB_PATH", Path(folder) / "inbox.sqlite3"))
        run_sql("UPDATE complaints SET due_at = NULL, remind_at = NULL")  # leave out the other tests' complaints
        self.stop_saving = None

    def planned(self):
        """An assigned complaint with a deadline, as the graph leaves it after a booking."""
        complaint_id = complaints.create_complaint("S01", "H02", "The fan is noisy", "214")["complaint_id"]
        run_sql("UPDATE complaints SET status = 'assigned', assigned_technician_id = 'T01' "
                "WHERE complaint_id = %s", complaint_id)
        complaints.set_follow_up_plan(complaint_id, "1", DUE_AT.isoformat(), REMIND_AT.isoformat(), "T01", "A01")
        return complaint_id

    async def tool(self, name, **arguments):
        if name == "save_follow_up" and self.stop_saving == "before":
            raise ConnectionError("stopped")
        try:
            result = await complaints.mcp.call_tool(name, arguments)
        except ServerToolError as error:
            raise ToolError(str(error)) from error
        if name == "save_follow_up" and self.stop_saving == "after":
            raise ConnectionError("lost answer")
        return json.loads(result[0].text)

    @asynccontextmanager
    async def connect(self):
        async def notify(**arguments):
            await asyncio.sleep(0.05)  # let a second worker reach the same complaint
            return notifications.create_in_app_notification(**arguments)
        yield notify

    async def run_worker(self, now):
        """Each run is a new worker that remembers nothing."""
        return dict(await scan_once(ComplaintCases(call=self.tool, wait_seconds=0.01), connect=self.connect, now=now))

    def sent(self):
        with inbox.database() as db:
            return [tuple(row) for row in db.execute(
                "SELECT complaint_id, recipient_id, kind FROM notifications ORDER BY id")]

    def saved(self, complaint_id):
        """The kinds in the complaint's history, and whether a claim is still open."""
        events, claim = run_sql("SELECT follow_up_events, follow_up_claim_id FROM complaints "
                                "WHERE complaint_id = %s", complaint_id)[0]
        return sorted(event["kind"] for event in events.values()), claim is not None

    async def test_an_overdue_complaint_escalates_exactly_once(self):
        complaint_id = self.planned()
        self.assertEqual(await self.run_worker(OVERDUE), {"escalation": 1})
        self.assertEqual(await self.run_worker(OVERDUE + timedelta(minutes=1)), {"no_action": 1})
        self.assertEqual(self.sent(), [(complaint_id, "A01", "escalation")])
        self.assertEqual(self.saved(complaint_id), (["escalation"], False))

    async def test_two_workers_at_the_same_time_escalate_once(self):
        complaint_id = self.planned()
        results = await asyncio.gather(self.run_worker(OVERDUE), self.run_worker(OVERDUE))
        self.assertCountEqual(results, [{"escalation": 1}, {"no_action": 1}])
        self.assertEqual(self.sent(), [(complaint_id, "A01", "escalation")])
        self.assertEqual(self.saved(complaint_id), (["escalation"], False))

    async def test_a_failure_after_sending_does_not_send_twice(self):
        for moment, second_run in (("before", {"escalation": 1}), ("after", {"no_action": 1})):
            with self.subTest(moment):
                self.setUp()
                complaint_id = self.planned()
                self.stop_saving = moment
                with self.assertLogs("backend.jobs.follow_up", level="ERROR"):
                    self.assertEqual(await self.run_worker(OVERDUE), {"failed": 1})
                self.assertEqual(self.saved(complaint_id), ([], True) if moment == "before" else (["escalation"], False))

                self.stop_saving = None
                run_sql("UPDATE complaints SET follow_up_claimed_until = now()")  # as after 60 seconds
                self.assertEqual(await self.run_worker(OVERDUE), second_run)
                self.assertEqual(self.sent(), [(complaint_id, "A01", "escalation")])
                self.assertEqual(self.saved(complaint_id), (["escalation"], False))

    async def test_reminder_first_and_then_the_escalation(self):
        complaint_id = self.planned()
        minute = timedelta(minutes=1)
        for now, expected in ((REMIND_AT - minute, "no_action"), (REMIND_AT, "reminder"),
                              (DUE_AT - minute, "no_action"), (DUE_AT, "escalation"), (OVERDUE, "no_action")):
            with self.subTest(now):
                self.assertEqual(await self.run_worker(now), {expected: 1})
        self.assertEqual(self.sent(), [(complaint_id, "T01", "reminder"), (complaint_id, "A01", "escalation")])
        self.assertEqual(self.saved(complaint_id), (["escalation", "reminder"], False))

    async def test_only_open_complaints_with_a_deadline_are_listed(self):
        resolved, duplicate, no_deadline, original = (self.planned() for _ in range(4))
        run_sql("UPDATE complaints SET status = 'resolved', resolution = 'repaired' WHERE complaint_id = %s", resolved)
        run_sql("UPDATE complaints SET duplicate_of = %s WHERE complaint_id = %s", original, duplicate)
        run_sql("UPDATE complaints SET due_at = NULL WHERE complaint_id = %s", no_deadline)
        self.assertEqual(await ComplaintCases().candidate_ids(), [original])

    async def test_a_complaint_resolved_after_listing_is_left_alone(self):
        complaint_id = self.planned()
        run_sql("UPDATE complaints SET status = 'resolved', resolution = 'repaired' WHERE complaint_id = %s",
                complaint_id)
        with patch.object(ComplaintCases, "candidate_ids", AsyncMock(return_value=[complaint_id])):
            self.assertEqual(await self.run_worker(OVERDUE), {"no_action": 1})
        self.assertEqual((self.sent(), self.saved(complaint_id)), ([], ([], False)))


class TestCommandLine(unittest.IsolatedAsyncioTestCase):
    async def test_real_complaints_unless_demo_is_chosen(self):
        with tempfile.TemporaryDirectory() as folder:
            self.enterContext(patch.dict("os.environ", {"FIXFLOW_FOLLOW_UP_DB": str(Path(folder) / "cases.sqlite3")}))
            for options, source in (([], "ComplaintCases"), (["--demo"], "DemoCases")):
                with self.subTest(options), patch("sys.argv", ["follow_up", "--once", *options]), \
                        patch.object(follow_up, "scan_once", AsyncMock(return_value={"failed": 0})) as scan:
                    self.assertEqual(await follow_up.main(), 0)
                    self.assertEqual(type(scan.await_args.args[0]).__name__, source)


if __name__ == "__main__":
    unittest.main()
