import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch

from langgraph.graph import END, START, StateGraph

from backend.agents.scheduling import ToolError, propose_schedule
from backend.agents.scheduling_client import scheduling_node
from backend.orchestrator.state import ComplaintState
from mcp_servers.directory.server import list_technicians
from mcp_servers.scheduling import calendar_store, server


class TestSchedulingAgent(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(calendar_store, "DB_PATH", Path(folder) / "calendar.db"))
        self.request = dict(complaint_id="CF-1001", department_id="D01", duration_minutes=30,
                            window_start="2030-01-02T14:00+05:30", window_end="2030-01-02T15:00+05:30")
        self.clock = self.enterContext(patch.object(server, "time"))
        self.clock.time.return_value = server.timestamp(self.request["window_start"]) - 3600
        self.workloads = {"T01": 5, "T02": 1}

    async def call(self, name, **args):
        if name == "get_technician_workload":
            return {"active_jobs": self.workloads[args["technician_id"]]}
        tools = {"list_technicians": list_technicians, "get_available_slots": server.get_available_slots,
                 "reserve_appointment_slot": server.reserve_appointment_slot,
                 "get_active_reservation": server.get_active_reservation}
        try:
            return tools[name](**args)
        except ValueError as error:
            raise ToolError(str(error)) from error

    async def test_lower_workload_and_replay(self):
        first = await propose_schedule(self.request, self.call)
        self.assertEqual(first["status"], "awaiting_approval")
        self.assertEqual(first["reservation"]["technician_id"], "T02")
        self.assertEqual(first["reservation"]["status"], "held")
        retry = await propose_schedule(self.request, self.call)
        self.assertEqual(first["reservation"], retry["reservation"])

    async def test_node_works_with_the_shared_state(self):
        @asynccontextmanager
        async def connect():
            yield self.call

        async def schedule(state):
            return await scheduling_node(state, connect=connect)

        builder = StateGraph(ComplaintState)
        builder.add_node("schedule", schedule)
        builder.add_edge(START, "schedule")
        builder.add_edge("schedule", END)
        graph = builder.compile()
        state = {"complaint_id": "CF-1001", "routing": {"department_id": "D01", "duration_minutes": 30},
                 "student_window": {"start": self.request["window_start"], "end": self.request["window_end"]},
                 "review": {"step": "route", "reason": "An old problem"}}
        held = await graph.ainvoke(state)
        self.assertEqual(held["scheduling_result"]["status"], "awaiting_approval")
        self.assertIsNone(held["review"])

        # The hold is for 30 minutes, so a 60 minute repair no longer matches it.
        state["routing"]["duration_minutes"] = 60
        changed = await graph.ainvoke(state)
        self.assertEqual(changed["scheduling_result"]["status"], "needs_review")
        self.assertEqual(changed["review"], {"step": "schedule", "reason": changed["scheduling_result"]["reason"]})

    async def test_ties_use_time_then_technician_id(self):
        self.workloads["T01"] = 1
        first = await propose_schedule(self.request, self.call)
        self.assertEqual(first["reservation"]["technician_id"], "T01")
        second = await propose_schedule({**self.request, "complaint_id": "CF-2"}, self.call)
        self.assertEqual(second["reservation"]["technician_id"], "T02")
        self.assertEqual(first["reservation"]["start"], second["reservation"]["start"])

    async def test_busy_roster_and_empty_window_results(self):
        async def busy(name, **args):
            if name == "list_technicians":
                return [{"department_id": "D01", "technician_id": "T03", "availability": "busy"}]
            return await self.call(name, **args)

        self.assertEqual((await propose_schedule(self.request, busy))["status"], "no_slot")
        req = {**self.request, "window_start": "2030-01-02T18:00+05:30",
               "window_end": "2030-01-02T19:00+05:30"}
        self.assertEqual((await propose_schedule(req, self.call))["status"], "no_slot")

    async def test_slot_claimed_after_lookup(self):
        async def competing_call(name, **args):
            if name == "reserve_appointment_slot" and args["start"].startswith("2030-01-02T14:00"):
                server.reserve_appointment_slot(**{**args, "complaint_id": "other"})
            return await self.call(name, **args)

        result = await propose_schedule(self.request, competing_call)
        self.assertEqual(result["reservation"]["technician_id"], "T02")
        self.assertEqual(result["reservation"]["start"], "2030-01-02T14:30:00+05:30")

    async def test_changed_request_leaves_original_hold_for_review(self):
        first = await propose_schedule(self.request, self.call)
        changed = await propose_schedule({**self.request, "department_id": "D02"}, self.call)
        self.assertEqual(changed["status"], "needs_review")
        self.assertEqual(first["reservation"], changed["reservation"])

    async def test_expired_hold_gets_new_proposal(self):
        first = await propose_schedule(self.request, self.call)
        self.clock.time.return_value += server.HOLD_SECONDS
        retry = await propose_schedule(self.request, self.call)
        self.assertEqual(retry["status"], "awaiting_approval")
        self.assertNotEqual(first["reservation"]["reservation_id"], retry["reservation"]["reservation_id"])

    async def test_previously_confirmed_booking_is_reported(self):
        first = await propose_schedule(self.request, self.call)
        hold = first["reservation"]
        approval = {**hold, "approval_id": "A-1", "decision": "approved"}
        with patch.object(server, "read_admin_approval", return_value=approval):
            server.confirm_appointment(hold["reservation_id"])
        retry = await propose_schedule(self.request, self.call)
        self.assertEqual(retry["status"], "already_confirmed")
        self.assertEqual(retry["reservation"]["reservation_id"], hold["reservation_id"])

    async def test_invalid_request_and_tool_failure(self):
        with self.assertRaises(ValueError):
            await propose_schedule({**self.request, "department_id": ""}, self.call)

        async def broken(name, **args):
            raise ToolError("Service unavailable")

        with self.assertRaisesRegex(ToolError, "Service unavailable"):
            await propose_schedule(self.request, broken)
