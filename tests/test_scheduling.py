import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from mcp_servers.scheduling import calendar_store, server


START = "2030-01-02T14:00+05:30"
END = "2030-01-02T14:30+05:30"
LATER = "2030-01-02T15:00+05:30"


class TestScheduling(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(calendar_store, "DB_PATH", Path(folder) / "calendar.db"))
        self.clock = self.enterContext(patch.object(server, "time"))
        self.clock.time.return_value = server.timestamp(START) - 3600

    def hold(self, complaint="CF-1", tech="T01", start=START, end=END):
        return server.reserve_appointment_slot(complaint, tech, start, end)

    def approve(self, hold, **changes):
        record = {**hold, "approval_id": "A-1", "decision": "approved", **changes}
        with patch.object(server, "read_admin_approval", return_value=record):
            return server.confirm_appointment(hold["reservation_id"])

    def test_window_filters_and_back_to_back(self):
        self.hold()
        slots = server.get_available_slots("t01", START, LATER, 30)
        self.assertEqual(slots, [{"start": "2030-01-02T14:30:00+05:30",
                                  "end": "2030-01-02T15:00:00+05:30"}])
        self.assertEqual(self.hold("CF-2", start=END, end=LATER)["status"], "held")

    def test_shift_and_student_window(self):
        slots = server.get_available_slots("T01", "2030-01-02T16:20+05:30",
                                          "2030-01-02T18:00+05:30", 30)
        self.assertEqual(len(slots), 1)
        self.assertEqual(slots[0]["end"], "2030-01-02T16:50:00+05:30")
        with self.assertRaises(ValueError):
            self.hold(end="2030-01-02T18:00+05:30")

    def test_busy_and_unknown_technicians(self):
        self.assertEqual(server.get_available_slots("T03", START, END, 30), [])
        for tech in ("T03", "T99"):
            with self.subTest(tech=tech), self.assertRaises(ValueError):
                self.hold(tech=tech)

    def test_invalid_times_and_duration(self):
        for start, end, duration in [(END, START, 30), (START, END, 0),
                                     ("2030-01-02T14:00", END, 30)]:
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                server.get_available_slots("T01", start, end, duration)
        self.clock.time.return_value = server.timestamp(START)
        with self.assertRaisesRegex(ValueError, "future"):
            self.hold()

    def test_retry_and_timezone_equivalence(self):
        hold = self.hold()
        self.assertEqual(self.hold(start="2030-01-02T08:30Z", end="2030-01-02T09:00Z"), hold)
        with self.assertRaisesRegex(ValueError, "already"):
            self.hold(tech="T02")

    def test_partial_overlap_and_cancellation(self):
        hold = self.hold()
        with self.assertRaisesRegex(ValueError, "overlaps"):
            self.hold("CF-2", start="2030-01-02T14:15+05:30", end=LATER)
        self.assertEqual(self.hold("CF-3", tech="T02")["status"], "held")
        for _ in range(2):
            self.assertEqual(server.cancel_reservation(hold["reservation_id"])["status"], "cancelled")
        with self.assertRaisesRegex(ValueError, "live hold"):
            self.approve(hold)
        self.assertEqual(self.hold("CF-2")["status"], "held")

    def test_expired_hold_releases_slot(self):
        hold = self.hold()
        self.clock.time.return_value += 900
        with self.assertRaisesRegex(ValueError, "live hold"):
            self.approve(hold)
        self.assertEqual(len(server.get_available_slots("T01", START, END, 30)), 1)
        self.assertEqual(self.hold("CF-2")["status"], "held")

    def test_confirmation_requires_matching_admin_record(self):
        hold = self.hold()
        with self.assertRaisesRegex(ValueError, "approval"):
            server.confirm_appointment(hold["reservation_id"])
        for field, value in [("complaint_id", "CF-9"), ("technician_id", "T02"),
                             ("end", LATER), ("reservation_id", "old"), ("decision", "rejected")]:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "approval"):
                self.approve(hold, **{field: value})

    def test_technician_becomes_unavailable_before_confirmation(self):
        hold = self.hold()
        with patch.object(server, "available", return_value=False), self.assertRaises(ValueError):
            self.approve(hold)

    def test_confirmation_survives_retries_and_blocks_conflicts(self):
        hold = self.hold()
        appointment = self.approve(hold)
        self.assertEqual(appointment["status"], "confirmed")
        self.clock.time.return_value += 900
        self.assertEqual(server.confirm_appointment(hold["reservation_id"]), appointment)
        with self.assertRaisesRegex(ValueError, "confirmed"):
            server.cancel_reservation(hold["reservation_id"])
        with self.assertRaisesRegex(ValueError, "overlaps"):
            self.hold("CF-2")

    def test_completing_ends_the_booking(self):
        hold = self.hold()
        self.approve(hold)
        completed = server.complete_appointment(hold["reservation_id"])
        self.assertEqual(completed, {**{key: hold[key] for key in hold if key != "expires_at"}, "status": "completed"})
        self.assertEqual(server.complete_appointment(hold["reservation_id"]), completed)
        for change in (server.cancel_reservation, server.confirm_appointment):
            with self.subTest(change=change.__name__), self.assertRaises(ValueError):
                change(hold["reservation_id"])
        self.assertEqual(server.complete_appointment(hold["reservation_id"]), completed)
        # The time is free again, and a reopened complaint can get a new booking.
        self.assertEqual(server.get_active_reservation("CF-1"), {"status": "none"})
        self.assertNotEqual(self.hold()["reservation_id"], hold["reservation_id"])

    def test_only_a_confirmed_booking_can_be_completed(self):
        hold = self.hold()
        with self.assertRaisesRegex(ValueError, "Only a confirmed"):
            server.complete_appointment(hold["reservation_id"])
        self.assertEqual(server.get_active_reservation("CF-1"), hold)
        server.cancel_reservation(hold["reservation_id"])
        with self.assertRaisesRegex(ValueError, "Only a confirmed"):
            server.complete_appointment(hold["reservation_id"])
        with self.assertRaisesRegex(ValueError, "Unknown reservation"):
            server.complete_appointment("nope")

    def test_active_reservation(self):
        self.assertEqual(server.get_active_reservation("CF-1"), {"status": "none"})
        hold = self.hold()
        self.assertEqual(server.get_active_reservation(" cf-1 "), hold)
        self.clock.time.return_value += 900
        self.assertEqual(server.get_active_reservation("CF-1"), {"status": "none"})

    def test_concurrent_requests_only_one_gets_the_slot(self):
        ready = Barrier(2)

        def compete(complaint):
            ready.wait(timeout=5)
            try:
                return self.hold(complaint)["status"]
            except ValueError as error:
                return str(error)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(compete, ["CF-1", "CF-2"]))
        self.assertCountEqual(results, ["held", "Slot overlaps an existing reservation"])
