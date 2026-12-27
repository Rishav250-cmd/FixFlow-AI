"""Test the Complaint MCP server against a real PostgreSQL with pgvector.

Set TEST_DATABASE_URL to run these tests. They create their own database on that server and
delete only that one. Embeddings are faked, so no API key is needed.
"""

import asyncio
import os
import socket
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import psycopg
from mcp.server.fastmcp.exceptions import ToolError as ServerToolError

from backend.agents import complaint_client
from backend.agents.follow_up import check_follow_up
from backend.agents.investigation import investigate
from backend.agents.scheduling import ToolError
from mcp_servers.complaint import load_database, server
from mcp_servers.complaint.store import ServiceUnavailable
from tests.database import fake_embed, needs_database, temporary_database
from tests.test_analysis_agent import scripted


@needs_database
class TestComplaintServer(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.url = temporary_database(cls)

    def sql(self, query, *values):
        with psycopg.connect(self.url) as db:
            cursor = db.execute(query, values)
            return cursor.fetchall() if cursor.description else None

    def new(self, description="Fan is noisy", building="H10", room="G01", **more):
        return server.create_complaint("S01", building, description, room, **more)["complaint_id"]

    def analysed(self, summary="The fan is noisy", category="Other", **more):
        complaint_id = self.new(**more)
        server.save_analysis(complaint_id, category, "medium", summary, False)
        return complaint_id

    # Creating and reading

    def test_create_and_get(self):
        start = (datetime.now(timezone.utc) + timedelta(days=1)).replace(second=0, microsecond=0)
        made = server.create_complaint(" s01 ", "h02", "  Fan is noisy ", "214", start.isoformat(),
                                       (start + timedelta(hours=3)).isoformat())
        self.assertRegex(made["complaint_id"], r"^CF-1[2-9]\d\d$")
        expected = {"student_id": "S01", "building_id": "H02", "room_number": "214",
                    "description": "Fan is noisy", "status": "registered", "workflow_stage": "analysing",
                    "cycle_id": "1", "category": None, "resolution": None, "is_emergency": False}
        self.assertEqual({key: made[key] for key in expected}, expected)
        self.assertTrue(made["window_start"].endswith("+05:30"))
        self.assertEqual(server.get_complaint(made["complaint_id"].lower()), made)
        self.assertNotIn("embedding", made)

    def test_create_rejects_bad_input(self):
        soon = datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(days=1)
        late, past = soon + timedelta(days=8), soon - timedelta(days=3)
        for changes, message in [
            ({"student_id": "S99"}, "student"), ({"student_id": "T01"}, "student"),
            ({"building_id": "H99"}, "building"), ({"room_number": "G02"}, "no room"),
            ({"description": "  "}, "description"), ({"description": "x" * 2001}, "description"),
            ({"window_start": soon.isoformat()}, "both"),
            ({"window_start": "2030-01-01T10:00", "window_end": "2030-01-01T12:00"}, "offset"),
            ({"window_start": "tomorrow", "window_end": "later"}, "window_start must be a time"),
            ({"window_start": "2030-01-01T10:00:30Z", "window_end": "2030-01-01T12:00Z"}, "whole minutes"),
            ({"window_start": soon.isoformat(), "window_end": late.isoformat()}, "7 days"),
            ({"window_start": soon.isoformat(), "window_end": soon.isoformat()}, "7 days"),
            ({"window_start": past.isoformat(), "window_end": soon.isoformat()}, "future"),
        ]:
            values = {"student_id": "S01", "building_id": "H02", "description": "Fan", "room_number": "214"}
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, message):
                server.create_complaint(**{**values, **changes})

    def test_text_is_never_run_as_sql(self):
        text = "'); DROP TABLE complaints; -- %s"
        self.assertEqual(server.get_complaint(self.new(text))["description"], text)

    def test_unknown_complaint(self):
        for call in (lambda: server.get_complaint("CF-9"), lambda: server.find_similar_complaints("CF-9"),
                     lambda: server.save_routing("CF-9", "D01", "low")):
            with self.assertRaisesRegex(ValueError, "No complaint"):
                call()

    # Analysis and routing

    def test_save_analysis(self):
        complaint_id = self.new()
        result = server.save_analysis(complaint_id, "Electrical", "high", " Fan sparks ", True)
        self.assertEqual(result, {"complaint_id": complaint_id, "category": "Electrical", "severity": "high",
                                  "summary": "Fan sparks", "is_emergency": True})
        saved = server.get_complaint(complaint_id)
        self.assertEqual({key: saved[key] for key in result}, result)
        self.assertEqual(self.sql("SELECT vector_dims(embedding) FROM complaints WHERE complaint_id = %s",
                                  complaint_id), [(768,)])

    def test_failed_embedding_saves_nothing(self):
        complaint_id = self.new()
        with patch.object(server, "embed", side_effect=ServiceUnavailable("embedding model")):
            with self.assertRaises(ServiceUnavailable):
                server.save_analysis(complaint_id, "Electrical", "high", "Fan", True)
        self.assertIsNone(server.get_complaint(complaint_id)["category"])

    async def test_tool_rejects_unknown_values(self):
        values = {"complaint_id": self.new(), "category": "Electrical", "severity": "high",
                  "summary": "Fan", "is_emergency": False}
        for field, value in [("category", "Electric"), ("severity", "urgent")]:
            with self.subTest(field=field), self.assertRaises(ServerToolError):
                await server.mcp.call_tool("save_analysis", {**values, field: value})

    def test_save_routing(self):
        complaint_id = self.new()
        self.assertEqual(server.save_routing(complaint_id, "d01", "high"),
                         {"complaint_id": complaint_id, "department_id": "D01", "priority": "high"})
        with self.assertRaisesRegex(ValueError, "department"):
            server.save_routing(complaint_id, "D99", "high")

    # Duplicates

    def test_similar_complaints(self):
        place = {"category": "Civil", "building": "H09"}
        self.sql("DELETE FROM complaints WHERE building_id = 'H09' AND category = 'Civil'")
        fan = self.analysed("The fan is noisy", **place)
        tap = self.analysed("The tap leaks", **place)
        self.analysed("The fan is noisy", category="Civil", building="H10")   # another building
        self.analysed("The fan is noisy", category="Plumbing", building="H09")  # another category
        closed = self.analysed("The fan is noisy", **place)
        server.close_complaint(closed, "Test")
        linked = self.analysed("The fan is noisy", **place)
        server.link_duplicate(linked, fan)
        old = self.analysed("The fan is noisy", **place)
        self.sql("UPDATE complaints SET created_at = now() - interval '31 days' WHERE complaint_id = %s", old)

        new = self.analysed("My fan makes noise", **place)
        result = server.find_similar_complaints(new)
        found = result["similar_complaints"]
        self.assertEqual([row["complaint_id"] for row in found], [fan, old, tap])
        self.assertEqual(set(found[0]), {"complaint_id", "status", "description", "room_number", "similarity"})
        self.assertEqual(found[0]["similarity"], 1.0)
        self.assertLess(found[2]["similarity"], 0.5)
        # fan, tap, closed and new. The old one and the linked duplicate do not count.
        self.assertEqual(result["recurring_count"], 4)

    def test_similar_needs_an_analysis_and_returns_at_most_five(self):
        with self.assertRaisesRegex(ValueError, "analysis"):
            server.find_similar_complaints(self.new())
        ids = [self.analysed(building="H08", category="Other") for _ in range(7)]
        self.assertEqual(len(server.find_similar_complaints(ids[0])["similar_complaints"]), 5)

    def test_same_room_comes_before_more_similar_complaints(self):
        place = {"category": "Civil", "building": "H08"}
        self.sql("DELETE FROM complaints WHERE building_id = 'H08' AND category = 'Civil'")
        others = [self.analysed("The fan is noisy", room=room, **place) for room in ("G02", "G03", "G04", "G05", "G06")]
        no_room = self.analysed("The fan is noisy", room="", **place)
        same_room = [self.analysed(summary, room="G01", **place) for summary in ("The tap leaks", "The fan and light")]
        new = self.analysed("The fan is noisy", room="G01", **place)

        found = server.find_similar_complaints(new)["similar_complaints"]
        # By similarity alone, the two from the same room would be in places 7 and 8.
        self.assertEqual([row["complaint_id"] for row in found], same_room[::-1] + others[:3])
        self.assertLess(found[0]["similarity"], found[2]["similarity"])
        # Without a room there is no same room, so only the similarity counts.
        found = server.find_similar_complaints(no_room)["similar_complaints"]
        self.assertEqual([row["complaint_id"] for row in found], others)

    async def test_the_investigation_agent_uses_the_real_search(self):
        async def call(name, **arguments):
            return getattr(server, name)(**arguments)

        async def run(complaint_id, *answers):
            model = scripted(*answers)
            state = {"complaint_id": complaint_id, "description": "Fan is noisy",
                     "analysis": {"category": "Other", "summary": "The fan is noisy"}}
            return await investigate(state, model=model, call=call), model

        original = self.analysed(building="H01", room="101")
        elsewhere, model = await run(self.analysed(building="H05", room="G01"))
        self.assertEqual((elsewhere["similar_complaints"], elsewhere["duplicate_of"]), ([], None))
        self.assertEqual(model.requests, [])

        copy = self.analysed(building="H01", room="101")
        result, _ = await run(copy, {"reason": "Same fan", "duplicate_of": original})
        self.assertEqual((result["duplicate_of"], result["recurring_count"]), (original, 2))
        # The answer is one that the link_duplicate tool accepts.
        server.link_duplicate(copy, result["duplicate_of"])

    def test_link_duplicate_rules(self):
        first, second, third = (self.analysed() for _ in range(3))
        expected = {"complaint_id": second, "duplicate_of": first}
        self.assertEqual(server.link_duplicate(second, first), expected)
        self.assertEqual(server.link_duplicate(second, first), expected)
        other_building = self.analysed(building="H09", room="F01")
        other_category = self.analysed(category="Civil")
        for new, original, message in [
            (first, first, "itself"), (third, second, "not a duplicate itself"), (second, third, "already linked"),
            (first, third, "linked to"), (other_building, first, "same building"),
            (other_category, first, "same building"), (self.new(), first, "same building"),
            ("CF-1003", first, "not registered"),
        ]:
            with self.subTest(new=new, original=original), self.assertRaisesRegex(ValueError, message):
                server.link_duplicate(new, original)

    def test_two_complaints_cannot_become_duplicates_of_each_other(self):
        def link(pair):
            try:
                return server.link_duplicate(*pair)["duplicate_of"]
            except ValueError:
                return "refused"

        for _ in range(5):
            a, b = self.analysed(), self.analysed()
            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(link, [(a, b), (b, a)]))
            self.assertEqual(results.count("refused"), 1)

    # Closing

    def test_close_also_closes_linked_duplicates(self):
        original, copy = self.analysed(), self.analysed()
        server.link_duplicate(copy, original)
        result = server.close_complaint(original, "Not a campus building")
        self.assertEqual(result["linked_complaints"], [copy])
        for complaint_id in (original, copy):
            saved = server.get_complaint(complaint_id)
            self.assertEqual((saved["status"], saved["resolution"], saved["resolution_note"]),
                             ("resolved", "rejected", "Not a campus building"))
            self.assertIsNotNone(saved["resolved_at"])
        self.assertEqual(server.close_complaint(original, "Another reason"), result)
        with self.assertRaisesRegex(ValueError, "not registered"):
            server.save_analysis(original, "Civil", "low", "Fan", False)

    def test_close_refuses_active_and_repaired_jobs(self):
        for complaint_id in ("CF-1003", "CF-1002"):  # assigned, repaired
            with self.subTest(complaint_id), self.assertRaisesRegex(ValueError, "not registered"):
                server.close_complaint(complaint_id, "No")
        with self.assertRaisesRegex(ValueError, "reason"):
            server.close_complaint(self.new(), " ")

    # Follow-up

    def assigned(self):
        """An assigned complaint. Assigning is the Maintenance server's job, so it is set directly."""
        complaint_id = self.analysed()
        self.sql("UPDATE complaints SET status = 'assigned', assigned_technician_id = 'T01' "
                 "WHERE complaint_id = %s", complaint_id)
        return complaint_id

    def plan(self, complaint_id, **changes):
        values = {"cycle_id": "1", "due_at": "2026-01-02T15:00+05:30", "remind_at": "2026-01-02T14:00+05:30",
                  "reminder_recipient_id": "T01", "escalation_recipient_id": "A01"}
        return server.set_follow_up_plan(complaint_id, **{**values, **changes})

    def event(self, key="followup-1", **changes):
        return {key: {"event_id": key, "kind": "reminder", "cycle_id": "1", "recipient_id": "T01",
                      "checked_at": "2026-01-02T08:30:00+00:00", "notification_id": 7, **changes}}

    def test_set_follow_up_plan(self):
        complaint_id = self.assigned()
        expected = {"complaint_id": complaint_id, "cycle_id": "1", "due_at": "2026-01-02T15:00:00+05:30",
                    "remind_at": "2026-01-02T14:00:00+05:30", "reminder_recipient_id": "T01",
                    "escalation_recipient_id": "A01"}
        self.assertEqual(self.plan(complaint_id), expected)
        self.assertEqual(self.plan(complaint_id), expected)
        self.assertEqual(server.get_complaint(complaint_id)["due_at"], expected["due_at"])

    def test_plan_rejects_bad_input(self):
        complaint_id = self.assigned()
        for changes, message in [
            ({"due_at": "soon"}, "due_at must be a time"), ({"remind_at": "2026-01-02T14:00"}, "offset"),
            ({"remind_at": "2026-01-02T15:00+05:30"}, "before due_at"), ({"cycle_id": "2"}, "cycle 1, not 2"),
            ({"reminder_recipient_id": "T99"}, "No active user"),
            ({"escalation_recipient_id": "A99"}, "No active user"),
        ]:
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, message):
                self.plan(complaint_id, **changes)
        with self.assertRaisesRegex(ValueError, "Only an assigned"):
            self.plan(self.new())

    def test_claim_and_save(self):
        complaint_id = self.assigned()
        self.plan(complaint_id)
        case = server.claim_follow_up(complaint_id)
        self.assertEqual(set(case), {
            "complaint_id", "status", "cycle_id", "due_at", "remind_at", "reminder_recipient_id",
            "escalation_recipient_id", "follow_up_events", "follow_up_claim_id", "follow_up_claimed_until"})
        self.assertEqual((case["status"], case["follow_up_events"]), ("assigned", {}))
        with self.assertRaisesRegex(ValueError, "^Busy:"):
            server.claim_follow_up(complaint_id)
        with self.assertRaisesRegex(ValueError, "^Busy:"):
            self.plan(complaint_id, escalation_recipient_id="A02")

        first = self.event()
        expected = {"complaint_id": complaint_id, "follow_up_events": first}
        self.assertEqual(server.save_follow_up(complaint_id, case["follow_up_claim_id"], first), expected)
        self.assertEqual(server.save_follow_up(complaint_id, case["follow_up_claim_id"], first), expected)
        with self.assertRaisesRegex(ValueError, "already sent"):
            self.plan(complaint_id, escalation_recipient_id="A02")

        # A second check adds to the history and does not replace it.
        case = server.claim_follow_up(complaint_id)
        self.assertEqual(case["follow_up_events"], first)
        second = self.event("followup-2", kind="escalation", recipient_id="A01")
        saved = server.save_follow_up(complaint_id, case["follow_up_claim_id"], second)
        self.assertEqual(saved["follow_up_events"], {**first, **second})

    def test_save_with_nothing_sent_ends_the_claim(self):
        complaint_id = self.assigned()
        self.plan(complaint_id)
        claim = server.claim_follow_up(complaint_id)["follow_up_claim_id"]
        self.assertEqual(server.save_follow_up(complaint_id, claim, {})["follow_up_events"], {})
        self.assertIsNotNone(server.claim_follow_up(complaint_id)["follow_up_claim_id"])

    def test_save_rejects_bad_input(self):
        complaint_id = self.assigned()
        self.plan(complaint_id)
        old = server.claim_follow_up(complaint_id)["follow_up_claim_id"]
        server.save_follow_up(complaint_id, old, self.event())
        claim = server.claim_follow_up(complaint_id)["follow_up_claim_id"]
        for used, events, message in [
            (old, self.event("followup-2"), "has ended"), ("None", {}, "has ended"),
            (claim, {"other": self.event()["followup-1"]}, "different event_id"),
            (claim, self.event(notification_id=8), "cannot change"),
            (claim, self.event("followup-2", cycle_id="2"), "not from cycle"),
        ]:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                server.save_follow_up(complaint_id, used, events)

    async def test_save_tool_checks_the_event_format(self):
        for changes in ({"kind": "closed"}, {"notification_id": "none"}):
            with self.subTest(changes=changes), self.assertRaises(ServerToolError):
                await server.mcp.call_tool("save_follow_up", {
                    "complaint_id": "CF-1001", "follow_up_claim_id": "x", "follow_up_events": self.event(**changes)})

    def test_a_claim_runs_out(self):
        complaint_id = self.assigned()
        self.plan(complaint_id)
        late = server.claim_follow_up(complaint_id)["follow_up_claim_id"]
        expire = "UPDATE complaints SET follow_up_claimed_until = now() - interval '1 second' WHERE complaint_id = %s"
        self.sql(expire, complaint_id)
        # Nobody else started, so the slow worker can still record what it sent.
        self.assertEqual(server.save_follow_up(complaint_id, late, self.event())["follow_up_events"], self.event())
        late = server.claim_follow_up(complaint_id)["follow_up_claim_id"]
        self.sql(expire, complaint_id)
        self.assertNotEqual(server.claim_follow_up(complaint_id)["follow_up_claim_id"], late)
        with self.assertRaisesRegex(ValueError, "has ended"):
            server.save_follow_up(complaint_id, late, self.event("followup-2"))

    def test_only_one_worker_gets_the_claim(self):
        complaint_id = self.assigned()
        self.plan(complaint_id)

        def claim(_):
            try:
                return server.claim_follow_up(complaint_id)["follow_up_claim_id"]
            except ValueError as error:
                return str(error)

        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(claim, range(4)))
        self.assertEqual(sum(result.startswith("Busy:") for result in results), 3)

    def test_what_cannot_be_claimed(self):
        original, copy = self.analysed(), self.analysed()
        server.link_duplicate(copy, original)
        for complaint_id, message in [(copy, "is a duplicate"), (original, "no follow-up plan"), ("CF-9", "No complaint")]:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                server.claim_follow_up(complaint_id)

    def test_a_finished_complaint_is_returned_without_a_claim(self):
        complaint_id = self.assigned()
        self.plan(complaint_id)
        self.sql("UPDATE complaints SET status = 'resolved', resolution = 'repaired' WHERE complaint_id = %s",
                 complaint_id)
        case = server.claim_follow_up(complaint_id)
        self.assertEqual((case["status"], case["follow_up_claim_id"]), ("resolved", None))

    def test_a_claim_blocks_closing_and_linking(self):
        # A reopened complaint is registered again and can still have its old deadline.
        original, complaint_id = self.analysed(), self.assigned()
        self.plan(complaint_id)
        self.sql("UPDATE complaints SET status = 'registered' WHERE complaint_id = %s", complaint_id)
        claim = server.claim_follow_up(complaint_id)["follow_up_claim_id"]
        for change in (lambda: server.close_complaint(complaint_id, "No"),
                       lambda: server.link_duplicate(complaint_id, original)):
            with self.assertRaisesRegex(ValueError, "^Busy:"):
                change()
        server.save_follow_up(complaint_id, claim, {})
        self.assertEqual(server.close_complaint(complaint_id, "No")["status"], "resolved")

    async def test_the_follow_up_agent_accepts_the_case(self):
        complaint_id = self.assigned()
        self.plan(complaint_id)

        @asynccontextmanager
        async def open_case(wanted):
            case = server.claim_follow_up(wanted)
            yield case
            await server.mcp.call_tool("save_follow_up", {
                key: case[key] for key in ("complaint_id", "follow_up_claim_id", "follow_up_events")})

        async def notify(**_):
            return {"status": "stored", "notification_id": 7}

        actions = [(await check_follow_up(complaint_id, open_case, notify, now=now))["action"] for now in
                   ("2026-01-02T14:30+05:30", "2026-01-02T14:31+05:30", "2026-01-02T15:00+05:30")]
        self.assertEqual(actions, ["reminder", "no_action", "escalation"])

    # Setup and connection

    async def test_every_tool_is_offered(self):
        self.assertEqual({tool.name for tool in await server.mcp.list_tools()}, {
            "create_complaint", "get_complaint", "save_analysis", "find_similar_complaints", "save_routing",
            "link_duplicate", "close_complaint", "set_follow_up_plan", "claim_follow_up", "save_follow_up"})

    def test_loading_twice_changes_nothing(self):
        before = self.sql("SELECT count(*) FROM complaints")
        load_database.prepare(self.url, fake_embed)
        self.assertEqual(self.sql("SELECT count(*) FROM complaints"), before)

    def test_unreachable_database_hides_the_address(self):
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://secret:secret@127.0.0.1:1/x"}):
            with self.assertRaisesRegex(ServiceUnavailable, "^Service unavailable: database$"):
                server.get_complaint("CF-1001")

    async def test_client_over_http(self):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        call = complaint_client.call_complaint_tool
        with patch.object(server.mcp.settings, "port", port), \
                patch.dict(os.environ, {"FIXFLOW_COMPLAINT_URL": f"http://127.0.0.1:{port}/mcp"}):
            with self.assertRaises(ConnectionError):
                await call("get_complaint", complaint_id="CF-1001")
            task = asyncio.create_task(server.mcp.run_streamable_http_async())
            try:
                for _ in range(100):
                    await asyncio.sleep(0.05)
                    with socket.socket() as probe:
                        if probe.connect_ex(("127.0.0.1", port)) == 0:
                            break
                self.assertEqual((await call("get_complaint", complaint_id="CF-1001"))["status"], "registered")
                with self.assertRaisesRegex(ToolError, "No complaint"):
                    await call("get_complaint", complaint_id="CF-9")
                with patch.object(server, "embed", side_effect=ServiceUnavailable("embedding model")):
                    with self.assertRaisesRegex(ConnectionError, "embedding"):
                        await call("save_analysis", complaint_id=self.new(), category="Other",
                                   severity="low", summary="Fan", is_emergency=False)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
