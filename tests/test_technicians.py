"""Test the lists behind "Change technician or time". Set TEST_DATABASE_URL to run them."""

from datetime import datetime, timedelta
from unittest.mock import patch

from backend.api import technicians
from tests import test_approvals


class TestTechnicians(test_approvals.ApprovalCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(technicians, "call_tool", self.any_tool))

    def slots(self, technician_id, **changes):
        return self.get(f"/technicians/{technician_id}/slots", **{**self.window, "duration_minutes": 30, **changes})

    def test_the_list_counts_new_jobs(self):
        complaint_id, item = self.submit()
        everyone = self.get("/technicians").json()["items"]
        self.assertEqual(len(everyone), 15)
        self.assertEqual(set(everyone[0]), {"technician_id", "name", "department_id", "specialization",
                                            "availability", "active_jobs"})
        self.assertEqual({person["active_jobs"] for person in everyone}, {0})  # setUp resolved every old complaint
        self.decide(item, action="approve")
        chosen = item["proposal"]["reservation"]["technician_id"]
        electricians = self.get("/technicians", department_id="d01").json()["items"]
        self.assertEqual({person["department_id"] for person in electricians}, {"D01"})
        self.assertEqual({person["technician_id"]: person["active_jobs"] for person in electricians}[chosen], 1)

    def test_a_free_slot_can_be_booked_with_edit(self):
        complaint_id, item = self.submit()
        held = item["proposal"]["reservation"]
        slots = self.slots(held["technician_id"]).json()["items"]
        self.assertTrue(slots)
        self.assertNotIn(held["start"], [slot["start"] for slot in slots])  # it is held for this complaint
        response = self.decide(item, action="edit", technician_id=held["technician_id"], **slots[-1])
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(self.assert_booked_once(complaint_id)["appointment"]["start"], slots[-1]["start"])

    def test_wrong_requests(self):
        self.log_in("A01")
        self.assert_error(self.slots("T99"), 404, "not_found")
        earlier = (datetime.fromisoformat(self.window["window_start"]) - timedelta(hours=1)).isoformat()
        for changes, field in (({"duration_minutes": 0}, "duration_minutes"),
                               ({"duration_minutes": 481}, "duration_minutes"), ({"window_end": earlier}, "window_end"),
                               ({"window_start": "today"}, "window_start"),
                               ({"window_start": ""}, "window_start")):
            with self.subTest(changes):
                self.assert_error(self.slots("T01", **changes), 422, "invalid_input", {field})
        self.assert_error(self.get("/technicians/T01/slots"), 422, "invalid_input",
                          {"window_start", "window_end", "duration_minutes"})
        self.assert_error(self.get("/technicians", department_id="' OR 1=1"), 422, "invalid_input", {"department_id"})

    def test_only_for_admins(self):
        for user_id in ("S01", "T01"):
            self.log_in(user_id)
            self.assert_error(self.get("/technicians"), 403, "not_allowed")
            self.assert_error(self.slots("T01"), 403, "not_allowed")

    def test_an_outage_of_the_scheduling_server(self):
        async def down(name, **arguments):
            raise ConnectionError("down")

        self.log_in("A01")
        with patch.object(technicians, "call_tool", down):
            self.assert_error(self.slots("T01"), 503, "service_down")
