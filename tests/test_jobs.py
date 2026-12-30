"""Test starting and finishing a job, after a real submission and approval. Set TEST_DATABASE_URL to run them."""

from unittest.mock import patch

from backend.agents.scheduling import ToolError
from backend.api import jobs
from mcp_servers.notification import store as notification_store
from tests.test_api import JPEG
from tests import test_approvals
from tests.test_graph import FAN, ROUTE
from tests.test_investigation_agent import answer


class TestJobs(test_approvals.ApprovalCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(jobs, "call_tool", self.any_tool))
        self.enterContext(patch.object(jobs, "RETRY_SECONDS", 0))

    def booked(self):
        """A complaint of S01 with a confirmed booking. Then its technician logs in."""
        complaint_id, item = self.submit()
        self.assertEqual(self.decide(item, action="approve").status_code, 202)
        self.technician = self.detail(complaint_id)["appointment"]["technician_id"]
        self.log_in(self.technician)
        return complaint_id

    def update(self, complaint_id, status, **body):
        return self.client.patch(f"/api/v1/complaints/{complaint_id}/status", json={"status": status, **body})

    def add_photo(self, complaint_id, data=JPEG):
        return self.client.post(f"/api/v1/complaints/{complaint_id}/photos",
                                files={"photo": ("after.jpg", data, "image/jpeg")})

    def told(self):
        with notification_store.database() as db:
            return [tuple(row) for row in db.execute("SELECT recipient_id, complaint_id FROM notifications "
                                                     "WHERE event_id LIKE 'resolved-%' ORDER BY complaint_id")]

    def booking(self, complaint_id):
        return self.sql("SELECT r.status, j.started_at IS NOT NULL, j.completed_at IS NOT NULL FROM reservations r "
                        "JOIN assignments j USING (reservation_id) WHERE r.complaint_id = %s", complaint_id)

    def test_start_and_finish(self):
        complaint_id = self.booked()
        response = self.update(complaint_id, "in_progress")
        self.assertEqual((response.status_code, response.json()), (200, {
            "complaint_id": complaint_id, "status": "in_progress", "resolution": None, "resolved_at": None}))
        self.assertEqual((self.booking(complaint_id), self.told()), ([("confirmed", True, False)], []))

        response = self.update(complaint_id, "resolved", note=" Replaced the capacitor. ")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual({**response.json(), "resolved_at": None}, {
            "complaint_id": complaint_id, "status": "resolved", "resolution": "repaired", "resolved_at": None})
        self.assertIn("+05:30", response.json()["resolved_at"])
        self.assertEqual((self.booking(complaint_id), self.told()),
                         ([("completed", True, True)], [("S01", complaint_id)]))
        self.log_in("S01")
        detail = self.detail(complaint_id)
        self.assertEqual((detail["status"], detail["resolution_note"], detail["appointment"]["technician_id"]),
                         ("resolved", "Replaced the capacitor.", self.technician))
        self.assertEqual(self.sql("SELECT actor_id, details->>'to' FROM audit_log WHERE event = 'status_changed' "
                                  "ORDER BY id"), [(self.technician, "in_progress"), (self.technician, "resolved")])

    def test_linked_duplicates_are_finished_and_their_students_told(self):
        complaint_id = self.booked()
        self.log_in("S02")
        linked = self.new(FAN, answer(complaint_id), ROUTE)["complaint_id"]
        self.assertEqual(self.detail(linked)["duplicate_of"]["complaint_id"], complaint_id)
        self.log_in(self.technician)
        self.update(complaint_id, "in_progress")
        self.update(complaint_id, "resolved", note="Fixed")
        self.assertEqual(self.told(), [("S01", complaint_id), ("S02", linked)])
        self.log_in("S02")
        detail = self.detail(linked)
        self.assertEqual((detail["status"], detail["resolution"], detail["resolution_note"]),
                         ("resolved", "repaired", "Fixed"))

    def test_only_the_next_step_is_possible(self):
        complaint_id = self.booked()
        self.assert_error(self.update(complaint_id, "resolved"), 409, "wrong_state")
        self.assert_error(self.add_photo(complaint_id), 409, "wrong_state")
        self.update(complaint_id, "in_progress")
        self.assert_error(self.update(complaint_id, "in_progress"), 409, "wrong_state")
        self.update(complaint_id, "resolved")
        for status in ("in_progress", "resolved"):
            self.assert_error(self.update(complaint_id, status), 409, "wrong_state")
        self.assertEqual(len(self.told()), 1)
        for status in ("assigned", "closed"):
            self.assert_error(self.update(complaint_id, status), 422, "invalid_input", {"status"})
        self.assert_error(self.update(complaint_id, "resolved", note="x" * 501), 422, "invalid_input", {"note"})

    def test_only_the_assigned_technician(self):
        complaint_id = self.booked()
        other = "T02" if self.technician != "T02" else "T01"
        for user_id, status, code in ((other, 404, "not_found"), ("S01", 403, "not_allowed"),
                                      ("A01", 403, "not_allowed")):
            with self.subTest(user_id=user_id):
                self.log_in(user_id)
                self.assert_error(self.update(complaint_id, "in_progress"), status, code)
                self.assert_error(self.add_photo(complaint_id), status, code)
        self.log_in(self.technician)
        self.assert_error(self.update("CF-99999", "in_progress"), 404, "not_found")
        self.assertEqual(self.detail(complaint_id)["status"], "assigned")

    def test_a_running_follow_up_check_is_waited_for(self):
        complaint_id = self.booked()
        claim = "UPDATE complaints SET follow_up_claimed_until = now() + %s::interval WHERE complaint_id = %s"
        self.sql(claim, "1 minute", complaint_id)
        self.assert_error(self.update(complaint_id, "in_progress"), 409, "busy_try_again")
        self.sql(claim, "-1 minute", complaint_id)
        self.assertEqual(self.update(complaint_id, "in_progress").status_code, 200)

    def test_a_failed_finish_can_be_repeated(self):
        complaint_id = self.booked()
        self.update(complaint_id, "in_progress")
        real = self.any_tool

        async def down(name, **arguments):
            raise ConnectionError("down")

        with patch.object(jobs, "call_tool", down):
            self.assert_error(self.update(complaint_id, "resolved"), 503, "service_down")
        self.assertEqual(self.detail(complaint_id)["status"], "in_progress")
        with patch.object(jobs, "save_status", side_effect=ConnectionError("down")):
            self.assert_error(self.update(complaint_id, "resolved"), 503, "service_down")
        self.assertEqual(self.booking(complaint_id), [("completed", True, False)])

        failures = iter([ConnectionError("down"), ToolError("no")])

        async def notices_fail_twice(name, **arguments):
            if name == "create_in_app_notification" and (error := next(failures, None)):
                raise error
            return await real(name, **arguments)

        with patch.object(jobs, "call_tool", notices_fail_twice):
            self.assertEqual(self.update(complaint_id, "resolved").status_code, 200)
        self.assertEqual((self.booking(complaint_id), self.told()),
                         ([("completed", True, True)], [("S01", complaint_id)]))

    def test_an_after_photo(self):
        complaint_id = self.booked()
        self.update(complaint_id, "in_progress")
        response = self.add_photo(complaint_id)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual((set(response.json()), response.json()["kind"]),
                         ({"photo_id", "kind", "url", "created_at"}, "after"))
        self.update(complaint_id, "resolved")
        self.assertEqual(self.add_photo(complaint_id).status_code, 201)
        self.log_in("S01")
        photos = self.detail(complaint_id)["photos"]
        self.assertEqual([photo["kind"] for photo in photos], ["after", "after"])
        self.assertEqual(self.client.get(photos[0]["url"]).headers["content-type"], "image/jpeg")

    def test_a_bad_photo_is_not_saved(self):
        complaint_id = self.booked()
        self.update(complaint_id, "in_progress")
        self.assert_error(self.add_photo(complaint_id, b"not a photo"), 415, "photo_type")
        self.assert_error(self.add_photo(complaint_id, b"x" * (5 * 1024 * 1024 + 1)), 413, "photo_too_large")
        self.assert_error(self.client.post(f"/api/v1/complaints/{complaint_id}/photos"), 422, "invalid_input",
                          {"photo"})
        self.assertEqual(self.detail(complaint_id)["photos"], [])

    def test_an_old_job_without_a_booking_can_be_finished(self):
        self.sql("UPDATE complaints SET status = 'in_progress', resolution = NULL, resolved_at = NULL, "
                 "assigned_technician_id = 'T01' WHERE complaint_id = 'CF-1001'")
        self.log_in("T01")
        self.assertEqual(self.update("CF-1001", "resolved").status_code, 200)
        self.assertEqual(self.told(), [])
