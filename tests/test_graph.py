"""Test the paths through the whole graph. The LLM and the MCP servers are faked."""

import logging
import unittest
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

from langgraph.types import Command

from backend.agents.scheduling import ToolError
from backend.orchestrator import graph as orchestrator
from backend.orchestrator.graph import DIAGRAM, build_graph, diagram
from mcp_servers.directory.server import list_departments
from tests import test_investigation_agent, test_routing_agent
from tests.test_analysis_agent import scripted


FAN = {"category": "Electrical", "severity": "medium", "summary": "The ceiling fan is noisy.",
       "is_emergency": False, "confidence": 0.9}
ROUTE = test_routing_agent.answer("D01")
SAME, DIFFERENT = test_investigation_agent.answer("CF-1190"), test_investigation_agent.answer(None)
SIMILAR = {"complaint_id": "CF-1190", "status": "registered", "description": "Fan not working",
           "room_number": "214", "similarity": 0.91}
WINDOW = {"start": "2030-01-04T14:00:00+05:30", "end": "2030-01-04T17:00:00+05:30"}
START = {"complaint_id": "CF-1201", "cycle_id": "1", "student_id": "S01", "description": "Pankha awaaz karta hai",
         "photo_paths": [], "location": {"building_id": "H02", "room_number": "214"}, "student_window": WINDOW,
         "created_at": "2030-01-03T10:00:00+05:30", "skip_duplicate_check": False}
APPROVE = {"action": "approve", "approval_id": "A-1", "technician_id": "T01", "start": WINDOW["start"],
           "end": "2030-01-04T14:30:00+05:30", "reason": None}


class Campus:
    """Stands in for all MCP servers and remembers every call."""

    def __init__(self, similar=(), technicians=("T01",), **errors):
        self.similar, self.technicians, self.errors = list(similar), technicians, errors
        self.calls, self.hold = [], {"status": "none"}

    def names(self):
        return [name for name, _ in self.calls]

    async def __call__(self, name, **arguments):
        self.calls.append((name, arguments))
        if name in self.errors:
            raise self.errors[name]
        if name == "find_similar_complaints":
            return {"similar_complaints": self.similar, "recurring_count": len(self.similar)}
        if name == "list_departments":
            return list_departments()
        if name == "list_technicians":
            return [{"technician_id": technician, "availability": "available", **arguments}
                    for technician in self.technicians]
        if name == "get_active_reservation":
            return self.hold
        if name == "get_technician_workload":
            return {**arguments, "active_jobs": 0}
        if name == "get_available_slots":
            start = datetime.fromisoformat(arguments["window_start"])
            return [{"start": start.isoformat(),
                     "end": (start + timedelta(minutes=arguments["duration_minutes"])).isoformat()}]
        if name == "reserve_appointment_slot":
            self.hold = {"reservation_id": "R-1", "status": "held", **arguments}
            return self.hold
        if name == "confirm_appointment":
            self.hold = {**self.hold, "status": "confirmed"}
            return self.hold
        if name == "create_assignment":
            return {"assignment_id": "J-1", **arguments, "decided_by": "A01",
                    "recipients": {"S01": "s01@example.test", "T01": "t01@example.test"}}
        if name == "cancel_reservation":
            self.hold = {"status": "none"}
        return arguments


class TestGraph(unittest.IsolatedAsyncioTestCase):
    async def start(self, *answers, campus=None, **changes):
        """Run a new complaint until the graph pauses or ends."""
        self.campus, self.model = campus or Campus(), scripted(*answers)
        self.graph = build_graph(model=self.model, call=self.campus)
        return await self.run_graph({**START, **changes})

    async def resume(self, **answer):
        return await self.run_graph(Command(resume=answer))

    async def run_graph(self, value):
        self.steps = []
        config = {"configurable": {"thread_id": "CF-1201:1"}}
        async for update in self.graph.astream(value, config, stream_mode="updates"):
            self.steps += [name for name in update if name != "__interrupt__"]
        saved = await self.graph.aget_state(config)
        self.waiting, self.question = saved.next, saved.interrupts[0].value if saved.interrupts else None
        return saved.values

    def replace(self, name, *results):
        """Put a simple node in the place of a real one, to test the arrows around it."""
        node = AsyncMock(side_effect=results)

        async def step(state, **_):
            return await node(state)

        self.enterContext(patch.object(orchestrator, name, step))
        return node

    def assert_nothing_assigned(self):
        self.assertNotIn("create_assignment", self.campus.names())

    def assert_nothing_booked(self):
        self.assertNotIn("confirm_appointment", self.campus.names())
        self.assert_nothing_assigned()

    # Normal path

    async def test_a_new_problem_waits_for_the_admin(self):
        state = await self.start(FAN, ROUTE)
        self.assertEqual(self.steps, ["analyse", "investigate", "route", "schedule"])
        self.assertEqual(self.waiting, ("approval",))
        self.assertEqual(self.question, {
            "type": "approval", "complaint_id": "CF-1201", "summary": "The ceiling fan is noisy.",
            "priority": "medium", "location": START["location"], "recurring_count": 0, "similar_complaints": [],
            "routing_reason": ROUTE["reason"], "scheduling_reason": state["scheduling_result"]["reason"],
            "reservation": self.campus.hold, "notice": None})
        self.assertEqual(self.campus.hold["status"], "held")
        self.assertNotIn("outcome", state)
        self.assert_nothing_booked()

    async def test_approve_and_edit_go_to_confirm_and_then_follow_up(self):
        for action in ("approve", "edit"):
            with self.subTest(action=action):
                confirm = self.replace("confirm", {"assignment": {"reservation_id": "R-1"}})
                self.replace("follow_up", {"outcome": "assigned"})
                await self.start(FAN, ROUTE)
                confirm.assert_not_awaited()
                state = await self.resume(**{**APPROVE, "action": action})
                self.assertEqual(self.steps, ["approval", "confirm", "follow_up"])
                self.assertEqual(confirm.await_args.args[0]["decision"], {**APPROVE, "action": action})
                self.assertEqual((self.waiting, state["outcome"]), ((), "assigned"))
                self.assertEqual(self.campus.names().count("reserve_appointment_slot"), 1)

    async def test_a_lost_slot_needs_a_new_approval(self):
        confirm = self.replace("confirm", {"assignment": None, "notice": "The approved slot was taken"})
        await self.start(FAN, ROUTE)
        await self.resume(**APPROVE)
        self.assertEqual(self.steps, ["approval", "confirm", "schedule"])
        self.assertEqual((self.waiting, self.question["notice"]), (("approval",), "The approved slot was taken"))
        self.assertEqual(confirm.await_count, 1)

    async def test_reject_goes_to_close(self):
        confirm, close = self.replace("confirm"), self.replace("close", {"outcome": "rejected"})
        await self.start(FAN, ROUTE)
        state = await self.resume(action="reject", reason="Not a hostel problem")
        self.assertEqual((self.steps, self.waiting), (["approval", "close"], ()))
        self.assertEqual((state["outcome"], close.await_count), ("rejected", 1))
        confirm.assert_not_awaited()
        self.assert_nothing_booked()

    async def test_only_a_clear_yes_reaches_confirm(self):
        confirm = self.replace("confirm")
        for action in ("continue", "Approve", "", None, True):
            with self.subTest(action=action):
                await self.start(FAN, ROUTE)
                with self.assertRaises(KeyError):
                    await self.resume(action=action)
        confirm.assert_not_awaited()
        self.assertEqual({edge.source for edge in build_graph().get_graph().edges if edge.target == "confirm"},
                         {"approval", "schedule"})  # schedule only for a booking that is already confirmed

    async def test_an_already_confirmed_booking_is_not_approved_again(self):
        self.replace("confirm", {"assignment": {"reservation_id": "R-0"}})
        self.replace("follow_up", {"outcome": "assigned"})
        campus = Campus()
        campus.hold = {"reservation_id": "R-0", "status": "confirmed"}
        await self.start(FAN, ROUTE, campus=campus)
        self.assertEqual(self.steps[-3:], ["schedule", "confirm", "follow_up"])
        self.assertNotIn("reserve_appointment_slot", campus.names())

    # The steps after the decision

    def sent(self, name):
        return [arguments for tool, arguments in self.campus.calls if tool == name]

    async def test_approve_books_the_held_slot_and_tells_both_people(self):
        await self.start(FAN, ROUTE)
        self.campus.calls.clear()
        state = await self.resume(**APPROVE)
        self.assertEqual((self.waiting, state["outcome"]), ((), "assigned"))
        self.assertEqual(self.campus.names(), [
            "get_active_reservation", "confirm_appointment", "create_assignment", "create_in_app_notification",
            "send_email_notification", "create_in_app_notification", "send_email_notification", "set_follow_up_plan"])
        self.assertEqual(state["assignment"], {"reservation_id": "R-1", "technician_id": "T01", "decided_by": "A01",
                                               "start": APPROVE["start"], "end": APPROVE["end"]})
        self.assertEqual({(message["event_id"], message["recipient_id"], message["email"])
                          for message in self.sent("send_email_notification")},
                         {("assigned-R-1", "S01", "s01@example.test"), ("assigned-R-1", "T01", "t01@example.test")})

    async def test_the_deadline_depends_on_the_priority(self):
        for priority, due in (("high", "2030-01-04T15:30:00+05:30"), ("medium", "2030-01-06T10:00:00+05:30"),
                              ("low", "2030-01-10T10:00:00+05:30")):
            with self.subTest(priority=priority):
                await self.start(FAN, test_routing_agent.answer("D01", priority=priority))
                await self.resume(**APPROVE)
                self.assertEqual(self.sent("set_follow_up_plan"), [{
                    "complaint_id": "CF-1201", "cycle_id": "1", "due_at": due, "remind_at": APPROVE["end"],
                    "reminder_recipient_id": "T01", "escalation_recipient_id": "A01"}])

    async def test_edit_swaps_the_hold_for_the_chosen_slot(self):
        await self.start(FAN, ROUTE)
        chosen = {"technician_id": "T02", "start": "2030-01-05T09:00:00+05:30", "end": "2030-01-05T09:30:00+05:30"}
        state = await self.resume(**{**APPROVE, **chosen, "action": "edit"})
        self.assertEqual(self.sent("cancel_reservation"), [{"reservation_id": "R-1"}])
        self.assertEqual(self.sent("reserve_appointment_slot")[-1], {"complaint_id": "CF-1201", **chosen})
        self.assertEqual({key: state["assignment"][key] for key in chosen}, chosen)

    async def test_an_expired_hold_is_renewed_for_the_same_slot(self):
        await self.start(FAN, ROUTE)
        self.campus.hold = {"status": "none"}
        state = await self.resume(**APPROVE)
        self.assertEqual(self.sent("reserve_appointment_slot")[-1], {
            "complaint_id": "CF-1201", **{key: APPROVE[key] for key in ("technician_id", "start", "end")}})
        self.assertEqual((state["outcome"], self.sent("cancel_reservation")), ("assigned", []))

    async def test_a_slot_that_cannot_be_booked_needs_a_new_approval(self):
        await self.start(FAN, ROUTE)
        self.campus.errors["confirm_appointment"] = ToolError("A live hold is required")
        await self.resume(**APPROVE)
        self.assertEqual((self.steps, self.waiting), (["approval", "confirm", "schedule"], ("approval",)))
        self.assertIn("could not be booked", self.question["notice"])
        self.assert_nothing_assigned()
        del self.campus.errors["confirm_appointment"]
        self.assertEqual((await self.resume(**APPROVE))["outcome"], "assigned")

    async def test_a_missing_approval_stops_the_run(self):
        await self.start(FAN, ROUTE)
        self.campus.errors["confirm_appointment"] = ToolError("Matching admin approval is required")
        with self.assertRaisesRegex(ToolError, "approval"):
            await self.resume(**APPROVE)
        self.assert_nothing_assigned()

    async def test_an_outage_during_confirm_does_not_book_twice(self):
        await self.start(FAN, ROUTE)
        real, tries = self.campus.__class__.__call__, []

        async def flaky(campus, name, **arguments):
            if name == "create_assignment" and not tries:
                tries.append(name)
                campus.calls.append((name, arguments))
                raise ConnectionError("down")
            return await real(campus, name, **arguments)

        with patch.object(Campus, "__call__", flaky), patch("asyncio.sleep", AsyncMock()):
            state = await self.resume(**APPROVE)
        self.assertEqual(state["outcome"], "assigned")
        self.assertEqual((len(self.sent("confirm_appointment")), len(self.sent("create_assignment"))), (1, 2))

    async def test_reject_releases_the_hold_and_tells_the_student(self):
        await self.start(FAN, ROUTE)
        self.campus.calls.clear()
        state = await self.resume(action="reject", reason="Not a hostel problem")
        self.assertEqual(state["outcome"], "rejected")
        self.assertEqual(self.campus.calls, [
            ("get_active_reservation", {"complaint_id": "CF-1201"}), ("cancel_reservation", {"reservation_id": "R-1"}),
            ("close_complaint", {"complaint_id": "CF-1201", "reason": "Not a hostel problem"}),
            ("create_in_app_notification", {"event_id": "closed-CF-1201-1", "complaint_id": "CF-1201",
                                            "recipient_id": "S01", "kind": "status_update"})])

    async def test_closing_from_a_review_uses_that_reason(self):
        await self.start("?", "?")
        state = await self.resume(action="close", reason="Spam")
        self.assertEqual((state["outcome"], self.sent("close_complaint")),
                         ("rejected", [{"complaint_id": "CF-1201", "reason": "Spam"}]))
        self.assertEqual(self.sent("cancel_reservation"), [])

    # Duplicate path

    async def test_a_duplicate_is_linked_and_the_run_ends(self):
        state = await self.start(FAN, SAME, campus=Campus([SIMILAR]))
        self.assertEqual((self.steps, self.waiting), (["analyse", "investigate", "link_duplicate"], ()))
        self.assertEqual(state["outcome"], "duplicate")
        self.assertEqual(self.campus.calls[-2:], [
            ("link_duplicate", {"complaint_id": "CF-1201", "duplicate_of": "CF-1190"}),
            ("create_in_app_notification", {"event_id": "duplicate-CF-1201-1", "complaint_id": "CF-1201",
                                            "recipient_id": "S01", "kind": "status_update"})])
        self.assertNotIn("reserve_appointment_slot", self.campus.names())

    async def test_a_different_problem_is_not_linked(self):
        await self.start(FAN, DIFFERENT, ROUTE, campus=Campus([SIMILAR]))
        self.assertEqual(self.waiting, ("approval",))
        self.assertEqual(self.question["similar_complaints"], [SIMILAR])
        self.assertNotIn("link_duplicate", self.campus.names())

    # Admin review path

    async def test_admin_fixes_the_analysis(self):
        await self.start("?", "?", ROUTE)
        self.assertEqual((self.steps, self.waiting), (["analyse"], ("admin_review",)))
        self.assertEqual(self.question, {"type": "admin_review", "complaint_id": "CF-1201", "step": "analyse",
                                         "reason": "The AI gave an invalid answer twice.",
                                         "similar_complaints": [], "reservation": None})
        self.assertEqual(self.campus.calls, [])  # nothing is saved before the admin answers
        values = {key: FAN[key] for key in ("category", "severity", "summary", "is_emergency")}
        await self.resume(action="continue", values=values)
        self.assertEqual(self.steps, ["admin_review", "investigate", "route", "schedule"])
        self.assertEqual(self.campus.calls[0], ("save_analysis", {"complaint_id": "CF-1201", **values}))
        self.assertEqual(self.waiting, ("approval",))

    async def test_admin_decides_about_a_duplicate(self):
        for original, next_steps in (("CF-1190", ["link_duplicate"]), (None, ["route", "schedule"])):
            with self.subTest(original=original):
                await self.start(FAN, "?", "?", ROUTE, campus=Campus([SIMILAR]))
                self.assertEqual((self.question["step"], self.question["similar_complaints"]),
                                 ("investigate", [SIMILAR]))
                await self.resume(action="continue", values={"duplicate_of": original})
                self.assertEqual(self.steps, ["admin_review", *next_steps])

    async def test_an_original_that_cannot_be_linked_goes_to_an_admin(self):
        await self.start(FAN, SAME, ROUTE, campus=Campus([SIMILAR], link_duplicate=ToolError("finished")))
        self.assertEqual((self.waiting, self.question["step"]), (("admin_review",), "investigate"))
        self.assertNotIn("create_in_app_notification", self.campus.names())
        await self.resume(action="continue", values={"duplicate_of": None})
        self.assertEqual(self.waiting, ("approval",))

    async def test_admin_chooses_the_department(self):
        await self.start(FAN, test_routing_agent.answer(None))
        self.assertEqual((self.waiting, self.question["step"]), (("admin_review",), "route"))
        self.assertNotIn("save_routing", self.campus.names())
        state = await self.resume(action="continue", values={"department_id": "D02", "priority": "high"})
        self.assertIn(("save_routing", {"complaint_id": "CF-1201", "department_id": "D02", "priority": "high"}),
                      self.campus.calls)
        self.assertEqual((self.waiting, state["routing"]["duration_minutes"]), (("approval",), 45))

    async def test_admin_gives_a_new_time_window(self):
        await self.start(FAN, ROUTE, campus=Campus(technicians=()))
        self.assertEqual((self.waiting, self.question["step"]), (("admin_review",), "schedule"))
        self.campus.technicians = ("T01",)
        window = {"start": "2030-01-05T09:00:00+05:30", "end": "2030-01-05T12:00:00+05:30"}
        await self.resume(action="continue", values={"student_window": window})
        self.assertEqual((self.waiting, self.question["reservation"]["start"]), (("approval",), window["start"]))

    async def test_admin_releases_an_old_hold(self):
        campus = Campus()
        campus.hold = old = {"reservation_id": "R-0", "complaint_id": "CF-1201", "technician_id": "T09",
                             "status": "held", "start": WINDOW["start"], "end": WINDOW["end"]}
        await self.start(FAN, ROUTE, campus=campus)
        self.assertEqual(self.question["reservation"], old)
        self.assertNotIn("cancel_reservation", campus.names())
        await self.resume(action="continue", values={"release_hold": True})
        self.assertIn(("cancel_reservation", {"reservation_id": "R-0"}), campus.calls)
        self.assertEqual((self.waiting, campus.hold["reservation_id"]), (("approval",), "R-1"))

    async def test_admin_closes_the_complaint(self):
        close = self.replace("close", {"outcome": "rejected"})
        await self.start("?", "?")
        await self.resume(action="close", reason="Spam")
        self.assertEqual((self.steps, self.waiting), (["admin_review", "close"], ()))
        self.assertEqual(close.await_args.args[0]["review"]["admin_reason"], "Spam")
        self.assertEqual(self.campus.calls, [])

    # Outages and the picture

    async def test_an_outage_is_tried_three_times(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        with patch("asyncio.sleep", AsyncMock()), self.assertRaises(ConnectionError):
            await self.start(FAN, ROUTE, campus=Campus(list_technicians=ConnectionError("down")))
        self.assertEqual(self.campus.names().count("list_technicians"), 3)
        self.assert_nothing_booked()

    def test_the_saved_diagram_is_up_to_date(self):
        self.assertEqual(DIAGRAM.read_text(encoding="utf-8"), diagram(),
                         "Run: python -m backend.orchestrator.graph")


if __name__ == "__main__":
    unittest.main()
