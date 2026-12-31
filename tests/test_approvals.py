"""Test the way from a complaint to a confirmed booking, with restarts and repeated clicks.

The API, the graph, the saved runs and the Complaint, Scheduling and Maintenance tools are real. The
LLM, the network and the embeddings are faked. Set TEST_DATABASE_URL to run them.
"""

import asyncio
import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from mcp.server.fastmcp.exceptions import ToolError as ServerToolError

from backend.agents.scheduling import ToolError
from backend.api import approvals, complaints, runs
from backend.api.main import app
from mcp_servers.complaint import server as complaint_server
from mcp_servers.complaint.store import CAMPUS_TIME
from mcp_servers.directory import server as directory_server
from mcp_servers.maintenance import server as maintenance_server
from mcp_servers.notification import server as notification_server, store as notification_store
from mcp_servers.scheduling import server as scheduling_server
from tests import test_api
from tests.test_graph import FAN, ROUTE
from tests.test_investigation_agent import answer


SERVERS = (complaint_server, directory_server, maintenance_server, notification_server, scheduling_server)


class ApprovalCase(test_api.ApiCase):
    """The API with every real MCP server in process. It has no tests itself."""

    def setUp(self):
        super().setUp()
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(notification_store, "DB_PATH", Path(folder) / "inbox.sqlite3"))
        self.sql("DELETE FROM audit_log")
        self.calls, self.stop_at = [], None
        tomorrow = datetime.now(CAMPUS_TIME).replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
        self.window = {"window_start": tomorrow.isoformat(),
                       "window_end": (tomorrow + timedelta(hours=3)).isoformat()}

    async def any_tool(self, name, **arguments):
        """Every tool is the real one, called through its MCP server but without the network."""
        self.calls.append(name)
        if name == self.stop_at:
            self.reached.set()
            await asyncio.sleep(60)
        for server in SERVERS:
            if name in {tool.name for tool in await server.mcp.list_tools()}:
                try:
                    result = await server.mcp.call_tool(name, arguments)
                except ServerToolError as error:
                    raise ToolError(str(error)) from error
                if isinstance(result, tuple):  # a typed list
                    return result[1]["result"]
                return json.loads(result[0].text)
        raise AssertionError(f"No server has {name}")

    def submit(self, *answers):
        """A student sends a complaint. Then the admin logs in and gets what is waiting."""
        self.log_in("S01")
        complaint_id = self.new(*(answers or (FAN, ROUTE)), **self.window)["complaint_id"]
        self.log_in("A01")
        return complaint_id, self.waiting()

    def waiting(self):
        items = self.get("/approvals").json()["items"]
        self.assertLessEqual(len(items), 1)
        return items[0] if items else None

    def decide(self, item, **body):
        return self.client.post(f"/api/v1/approvals/{item['approval_id']}/decision", json=body)

    def bookings(self, complaint_id):
        return self.sql("SELECT status, technician_id FROM reservations WHERE complaint_id = %s "
                        "AND status IN ('held', 'confirmed') ORDER BY created_at", complaint_id)

    def assert_booked_once(self, complaint_id):
        detail = self.detail(complaint_id)
        self.assertEqual((detail["status"], detail["workflow_stage"]), ("assigned", "done"))
        self.assertEqual([status for status, _ in self.bookings(complaint_id)], ["confirmed"])
        self.assertEqual(self.sql("SELECT count(*) FROM assignments"), [(1,)])
        with notification_store.database() as db:
            sent = db.execute("SELECT recipient_id, channel FROM notifications "
                              "WHERE kind = 'assignment_confirmed'").fetchall()
            self.assertEqual(db.execute("SELECT count(*) FROM fake_mailbox").fetchone()[0], 2)
        technician = detail["appointment"]["technician_id"]
        self.assertCountEqual([tuple(row) for row in sent],
                              [(person, channel) for person in ("S01", technician) for channel in ("in_app", "email")])
        return detail

    def restart(self):
        """Start the API again. Nothing is kept in memory, so everything must come from the database."""
        self.client = TestClient(app, base_url="http://127.0.0.1:8080")
        self.client.headers["Authorization"] = f"Bearer {self.tokens['A01']}"
        self.enterContext(self.client)

    def wait_for(self, complaint_id, stage):
        end = time.monotonic() + 10
        while self.detail(complaint_id)["workflow_stage"] != stage and time.monotonic() < end:
            time.sleep(0.05)
        self.assertEqual(self.detail(complaint_id)["workflow_stage"], stage)

    def stop_during(self, tool, run):
        """Start a run and end it while it uses this tool, as when the program is stopped."""
        async def start_and_stop():
            self.reached = asyncio.Event()
            task = asyncio.create_task(run)
            await asyncio.wait_for(self.reached.wait(), 10)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        self.stop_at = tool
        asyncio.run(start_and_stop())
        self.stop_at = None


class TestApprovals(ApprovalCase):
    # Approve, edit and reject

    def test_approve_books_the_slot_and_the_api_shows_it(self):
        complaint_id, item = self.submit()
        self.assertEqual((item["kind"], item["complaint_id"], item["proposal"]["type"]),
                         ("approval", complaint_id, "approval"))
        held = item["proposal"]["reservation"]
        self.assertEqual(self.bookings(complaint_id), [("held", held["technician_id"])])
        self.assertIsNone(self.detail(complaint_id)["appointment"])

        response = self.decide(item, action="approve")
        self.assertEqual((response.status_code, response.json()), (202, {
            "approval_id": item["approval_id"], "complaint_id": complaint_id, "action": "approve"}))
        detail = self.assert_booked_once(complaint_id)
        self.assertEqual({key: detail["appointment"][key] for key in ("technician_id", "start", "end")},
                         {key: held[key] for key in ("technician_id", "start", "end")})
        self.assertIsNotNone(detail["due_at"])
        for user_id in ("S01", held["technician_id"]):
            with self.subTest(user_id=user_id):
                self.log_in(user_id)
                self.assertEqual(self.detail(complaint_id)["appointment"], detail["appointment"])
        self.log_in("A01")
        self.assertIsNone(self.waiting())
        (decided,) = self.get("/approvals", state="decided").json()["items"]
        self.assertEqual((decided["decision"]["action"], decided["decision"]["decided_by"]), ("approve", "A01"))
        self.assertEqual(self.sql("SELECT resumed_at IS NOT NULL FROM approvals"), [(True,)])

    def test_edit_books_the_chosen_slot(self):
        complaint_id, item = self.submit()
        old = item["proposal"]["reservation"]
        start = datetime.fromisoformat(old["start"]) + timedelta(hours=1)
        chosen = {"technician_id": old["technician_id"], "start": start.isoformat(),
                  "end": (start + timedelta(minutes=45)).isoformat()}
        self.assertEqual(self.decide(item, action="edit", **chosen).status_code, 202)
        detail = self.assert_booked_once(complaint_id)
        self.assertEqual({key: detail["appointment"][key] for key in chosen}, chosen)

    def test_an_edit_that_cannot_be_booked_comes_back_with_a_notice(self):
        complaint_id, item = self.submit()
        night = datetime.fromisoformat(self.window["window_start"]).replace(hour=22)
        self.decide(item, action="edit", technician_id="T01", start=night.isoformat(),
                    end=(night + timedelta(minutes=30)).isoformat())
        self.assertEqual(self.detail(complaint_id)["status"], "registered")
        again = self.waiting()
        self.assertNotEqual(again["approval_id"], item["approval_id"])
        self.assertIn("could not be booked", again["proposal"]["notice"])
        self.assertEqual([status for status, _ in self.bookings(complaint_id)], ["held"])
        self.decide(again, action="approve")
        self.assert_booked_once(complaint_id)

    def test_reject_closes_the_complaint_and_frees_the_slot(self):
        complaint_id, item = self.submit()
        self.assertEqual(self.decide(item, action="reject", reason=" Not a campus building ").status_code, 202)
        detail = self.detail(complaint_id)
        self.assertEqual([detail[key] for key in ("status", "resolution", "resolution_note", "workflow_stage",
                                                  "appointment")],
                         ["resolved", "rejected", "Not a campus building", "done", None])
        self.assertEqual(self.bookings(complaint_id), [])
        with notification_store.database() as db:
            self.assertEqual([tuple(row) for row in db.execute("SELECT recipient_id, kind FROM notifications")],
                             [("S01", "status_update")])

    def test_each_decision_is_in_the_audit_log(self):
        complaint_id, item = self.submit()
        self.assertEqual(self.sql("SELECT count(*) FROM audit_log WHERE event = 'decision_made'"), [(0,)])
        self.decide(item, action="approve")
        rows = self.sql("SELECT complaint_id, cycle_id, actor_type, actor_id, event, details FROM audit_log "
                        "WHERE event = 'decision_made'")
        held = item["proposal"]["reservation"]
        self.assertEqual(rows, [(complaint_id, "1", "user", "A01", "decision_made", {
            "approval_id": item["approval_id"], "kind": "approval", "action": "approve", "values": None,
            "reason": None, **{key: held[key] for key in ("technician_id", "start", "end")}})])
        _, second = self.submit(FAN, answer(None), ROUTE)
        self.decide(second, action="reject", reason="No")
        self.assertEqual(self.sql("SELECT details->>'action', details->>'reason' FROM audit_log "
                                  "WHERE event = 'decision_made' ORDER BY id"),
                         [("approve", None), ("reject", "No")])

    def test_without_an_audit_entry_there_is_no_decision(self):
        complaint_id, item = self.submit()
        with patch.object(approvals, "Jsonb", side_effect=RuntimeError("audit log is broken")):
            self.assert_error(self.decide(item, action="approve"), 500, "server_error")
        self.assertEqual(self.waiting()["approval_id"], item["approval_id"])
        self.assertEqual([status for status, _ in self.bookings(complaint_id)], ["held"])

    # The answers to an admin review

    def test_an_admin_review_continues_with_the_admins_values(self):
        complaint_id, item = self.submit("?", "?", ROUTE)
        self.assertEqual((item["kind"], item["proposal"]["step"]), ("admin_review", "analyse"))
        values = {"category": "Electrical", "severity": "high", "summary": " The fan is noisy. ", "is_emergency": False}
        for wrong, fields in ((None, {"category", "severity", "summary", "is_emergency"}),
                              ({**values, "category": "Magic"}, {"category"}), ({**values, "extra": 1}, {"extra"})):
            with self.subTest(wrong=wrong):
                self.assert_error(self.decide(item, action="continue", values=wrong), 422, "invalid_input", fields)
        self.assertEqual(self.decide(item, action="continue", values=values).status_code, 202)
        detail = self.detail(complaint_id)
        self.assertEqual((detail["summary"], detail["workflow_stage"]), ("The fan is noisy.", "awaiting_approval"))
        self.decide(self.waiting(), action="approve")
        self.assert_booked_once(complaint_id)

    def test_an_admin_review_can_be_closed(self):
        complaint_id, item = self.submit("?", "?")
        self.assert_error(self.decide(item, action="close"), 422, "invalid_input", {"reason"})
        self.assertEqual(self.decide(item, action="close", reason="Test complaint").status_code, 202)
        self.assertEqual(self.detail(complaint_id)["resolution"], "rejected")

    def test_the_values_of_each_step_are_checked(self):
        window = {"start": self.window["window_start"], "end": self.window["window_end"]}
        for step, reservation, good, bad, field in (
            ("investigate", None, {"duplicate_of": "cf-1190"}, {"duplicate_of": "x"}, "duplicate_of"),
            ("investigate", None, {"duplicate_of": None}, {}, "duplicate_of"),
            ("route", None, {"department_id": "d01", "priority": "high"}, {"department_id": "D99", "priority": "low"},
             "department_id"),
            ("schedule", None, {"student_window": window}, {"student_window": {**window, "end": "x"}}, "student_window"),
            ("schedule", None, {"student_window": window}, {"student_window": {"start": "", "end": ""}}, "student_window"),
            ("schedule", {"reservation_id": "R"}, {"release_hold": True}, {"release_hold": False}, "release_hold"),
        ):
            with self.subTest(step=step, bad=bad), approvals.database() as db:
                proposal = {"step": step, "reservation": reservation}
                checked = approvals.check_values(db, proposal, good)
                self.assertEqual(json.dumps(checked).upper(), json.dumps(good).upper())
                with self.assertRaises(approvals.ApiError) as context:
                    approvals.check_values(db, proposal, bad)
                self.assertEqual(set(context.exception.fields), {field})

    # Wrong and repeated answers

    def test_a_wrong_answer_changes_nothing(self):
        complaint_id, item = self.submit()
        held = item["proposal"]["reservation"]
        slot = {key: held[key] for key in ("technician_id", "start", "end")}
        past = "2020-01-01T10:00:00+05:30"
        for body, fields in (
            ({}, {"action"}), ({"action": "yes"}, {"action"}), ({"action": "continue"}, {"action"}),
            ({"action": "reject"}, {"reason"}), ({"action": "reject", "reason": "  "}, {"reason"}),
            ({"action": "reject", "reason": "x" * 501}, {"reason"}), ({"action": "reject", "reason": "a\0"}, {"action"}),
            ({"action": "edit"}, {"technician_id", "start", "end"}),
            ({"action": "edit", **slot, "technician_id": "T99"}, {"technician_id"}),
            ({"action": "edit", **slot, "technician_id": "T03"}, {"technician_id"}),  # busy
            ({"action": "edit", **slot, "start": "2030-01-01T10:00"}, {"start"}),
            ({"action": "edit", **slot, "start": past}, {"start"}),
            ({"action": "edit", **slot, "end": slot["start"]}, {"end"}),
        ):
            with self.subTest(body=body):
                self.assert_error(self.decide(item, **body), 422, "invalid_input", fields)
        self.assertEqual(self.waiting()["approval_id"], item["approval_id"])
        self.assertEqual(self.sql("SELECT count(*) FROM audit_log WHERE event = 'decision_made'"), [(0,)])
        self.assertEqual([status for status, _ in self.bookings(complaint_id)], ["held"])

    def test_a_repeated_approval_does_not_book_twice(self):
        complaint_id, item = self.submit()
        self.assertEqual(self.decide(item, action="approve").status_code, 202)
        for body in ({"action": "approve"}, {"action": "reject", "reason": "Changed my mind"}):
            self.assert_error(self.decide(item, **body), 409, "already_decided")
        self.assert_booked_once(complaint_id)
        self.assertEqual(self.sql("SELECT count(*) FROM audit_log WHERE event = 'decision_made'"), [(1,)])

    def test_clicks_at_the_same_time_count_once(self):
        complaint_id, item = self.submit()
        with ThreadPoolExecutor(max_workers=6) as pool:
            codes = list(pool.map(lambda _: self.decide(item, action="approve").status_code, range(6)))
        self.assertEqual(sorted(codes), [202] + [409] * 5)
        self.assert_booked_once(complaint_id)
        self.assertEqual(self.calls.count("confirm_appointment"), 1)
        self.assertEqual(self.sql("SELECT count(*) FROM audit_log WHERE event = 'decision_made'"), [(1,)])

    def test_giving_the_same_answer_to_the_graph_again_does_not_book_twice(self):
        complaint_id, item = self.submit()
        self.decide(item, action="approve")
        asyncio.run(runs.resume_graph(runs.find_approval("approval_id", item["approval_id"])))
        self.assert_booked_once(complaint_id)

    # Restarts

    def test_a_waiting_complaint_survives_a_restart(self):
        complaint_id, item = self.submit()
        for _ in range(2):
            self.restart()
            self.assertEqual(self.detail(complaint_id)["workflow_stage"], "awaiting_approval")
            self.assertEqual(self.waiting(), item)
        self.assertEqual(self.decide(item, action="approve").status_code, 202)
        self.assert_booked_once(complaint_id)
        self.assertEqual(self.calls.count("save_analysis"), 1)  # the earlier steps did not run again

    def test_a_hold_that_ran_out_during_the_restart_is_renewed(self):
        complaint_id, item = self.submit()
        self.sql("UPDATE reservations SET expires_at = now() - interval '1 minute'")
        self.restart()
        self.decide(item, action="approve")
        self.assert_booked_once(complaint_id)
        self.assertEqual(self.sql("SELECT status FROM reservations ORDER BY created_at"), [("expired",), ("confirmed",)])

    def test_a_stop_right_after_the_decision_is_continued(self):
        complaint_id, item = self.submit()
        with patch.object(runs, "resume_graph", AsyncMock()):
            self.assertEqual(self.decide(item, action="approve").status_code, 202)
        self.assertEqual([status for status, _ in self.bookings(complaint_id)], ["held"])
        self.restart()
        self.wait_for(complaint_id, "done")
        self.assert_booked_once(complaint_id)
        self.assertEqual(self.sql("SELECT resumed_at IS NOT NULL FROM approvals"), [(True,)])

    def test_a_stop_at_any_step_of_the_booking_books_once(self):
        for tool in ("confirm_appointment", "create_assignment", "send_email_notification", "set_follow_up_plan"):
            with self.subTest(tool=tool):
                self.doCleanups()
                self.setUp()
                complaint_id, item = self.submit()
                with patch.object(runs, "resume_graph", AsyncMock()):
                    self.decide(item, action="approve")
                self.stop_during(tool, runs.resume_graph(runs.find_approval("approval_id", item["approval_id"])))
                self.assertEqual(self.detail(complaint_id)["workflow_stage"], "confirming")
                self.restart()
                self.wait_for(complaint_id, "done")
                self.assert_booked_once(complaint_id)

    def test_a_stop_before_the_pause_is_continued(self):
        with patch.object(complaints, "start_graph", AsyncMock()) as start:
            complaint_id = self.new(FAN, FAN, ROUTE, **self.window)["complaint_id"]
        self.stop_during("save_analysis", runs.start_graph(start.await_args.args[0]))
        self.log_in("A01")
        self.assertEqual(self.detail(complaint_id)["workflow_stage"], "analysing")
        self.restart()
        self.wait_for(complaint_id, "awaiting_approval")
        end = time.monotonic() + 5
        while not (item := self.waiting()) and time.monotonic() < end:
            time.sleep(0.05)
        self.decide(item, action="approve")
        self.assert_booked_once(complaint_id)

    def test_a_run_that_ends_too_early_is_not_called_done(self):
        complaint_id, item = self.submit()

        async def swallowed(*_, **__):
            raise asyncio.CancelledError

        with patch.object(self, "any_tool", swallowed):
            self.decide(item, action="approve")
        self.assertEqual(self.detail(complaint_id)["workflow_stage"], "failed")

    def test_saved_runs_are_not_in_the_public_schema(self):
        self.submit()
        tables = self.sql("SELECT DISTINCT table_schema FROM information_schema.tables "
                          "WHERE table_name LIKE 'checkpoint%%'")
        self.assertEqual(tables, [("langgraph",)])


if __name__ == "__main__":
    import unittest

    unittest.main()
