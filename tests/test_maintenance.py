import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from mcp_servers.complaint import store
from mcp_servers.maintenance import server
from mcp_servers.notification import server as notification
from tests.database import add_approval, clear_bookings, needs_database, run_sql, temporary_database


class TestMaintenance(unittest.TestCase):
    def setUp(self):
        self.jobs = [
            {"complaint_id": "CF-1", "assigned_technician_id": "T01", "status": "assigned"},
            {"complaint_id": "CF-2", "assigned_technician_id": "T01", "status": "in_progress"},
            {"complaint_id": "CF-3", "assigned_technician_id": "T01", "status": "resolved"},
            {"complaint_id": "CF-4", "assigned_technician_id": "T01", "status": "closed"},
            {"complaint_id": "CF-5", "assigned_technician_id": "T02", "status": "assigned"},
            {"complaint_id": "CF-6", "assigned_technician_id": None, "status": "registered"},
        ]
        records = {
            "complaints.json": self.jobs,
            "technicians.json": [{"technician_id": tech} for tech in ("T01", "T02", "T03")],
        }
        self.enterContext(patch.object(server, "read_records", side_effect=records.__getitem__))

    def test_list_all_jobs(self):
        self.assertEqual(server.list_maintenance_jobs(), self.jobs)

    def test_list_by_technician(self):
        self.assertEqual(server.list_maintenance_jobs("t01"), self.jobs[:4])

    def test_list_by_status(self):
        self.assertEqual(server.list_maintenance_jobs(status="registered"), [self.jobs[5]])

    def test_combine_filters(self):
        self.assertEqual(server.list_maintenance_jobs("T02", "ASSIGNED"), [self.jobs[4]])
        self.assertEqual(server.list_maintenance_jobs("T02", "resolved"), [])

    def test_find_job(self):
        self.assertEqual(server.get_maintenance_job("cf-2"), self.jobs[1])

    def test_unknown_job(self):
        self.assertIn("error", server.get_maintenance_job("CF-99"))

    def test_workload_counts_both_active_statuses_for_one_technician(self):
        self.assertEqual(server.get_technician_workload("t01"),
                         {"technician_id": "T01", "active_jobs": 2})

    def test_idle_technician(self):
        self.assertEqual(server.get_technician_workload("T03"),
                         {"technician_id": "T03", "active_jobs": 0})

    def test_unknown_technician(self):
        self.assertIn("error", server.get_technician_workload("T99"))


@needs_database
class TestCreateAssignment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary_database(cls)

    def setUp(self):
        clear_bookings()
        run_sql("UPDATE complaints SET status = 'registered', resolution = NULL, assigned_technician_id = NULL, "
                "student_id = 'S01', follow_up_claimed_until = NULL WHERE complaint_id = 'CF-1001'")
        self.booking = self.book("confirmed")

    def book(self, status):
        slot = {"complaint_id": "CF-1001", "technician_id": "T02", "start": "2030-01-02T14:00+05:30",
                "end": "2030-01-02T14:30+05:30"}
        return str(run_sql("INSERT INTO reservations (complaint_id, technician_id, starts_at, ends_at, status, "
                           "expires_at, approval_id) VALUES (%s, %s, %s, %s, %s, now(), %s) RETURNING reservation_id",
                           *slot.values(), status, add_approval(slot))[0][0])

    def complaint(self):
        return run_sql("SELECT status, assigned_technician_id FROM complaints WHERE complaint_id = 'CF-1001'")[0]

    def test_the_job_is_created_once_and_the_complaint_is_assigned(self):
        ready = Barrier(2)

        def create(_):
            ready.wait(timeout=5)
            return server.create_assignment(self.booking)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(create, range(2))
        self.assertEqual(first, second)
        self.assertEqual({key: first[key] for key in ("reservation_id", "decided_by", "recipients")}, {
            "reservation_id": self.booking, "decided_by": "A01",
            "recipients": {"S01": "s01@example.test", "T02": "t02@example.test"}})
        self.assertEqual(self.complaint(), ("assigned", "T02"))
        self.assertEqual(run_sql("SELECT count(*) FROM assignments"), [(1,)])

    def test_only_a_confirmed_booking_of_a_registered_complaint_becomes_a_job(self):
        run_sql("UPDATE reservations SET status = 'held'")
        with self.assertRaisesRegex(ValueError, "Only a confirmed"):
            server.create_assignment(self.booking)
        run_sql("UPDATE reservations SET status = 'confirmed'")
        run_sql("UPDATE complaints SET follow_up_claimed_until = now() + interval '1 minute' "
                "WHERE complaint_id = 'CF-1001'")
        with self.assertRaisesRegex(ValueError, "Busy"):
            server.create_assignment(self.booking)
        self.assertEqual(self.complaint(), ("registered", None))
        run_sql("UPDATE complaints SET status = 'resolved', resolution = 'rejected' WHERE complaint_id = 'CF-1001'")
        with self.assertRaisesRegex(ValueError, "resolved"):
            server.create_assignment(self.booking)
        with self.assertRaisesRegex(ValueError, "Unknown"):
            server.create_assignment("nope")
        self.assertEqual(run_sql("SELECT count(*) FROM assignments"), [(0,)])

    def test_the_notification_server_trusts_only_a_real_job(self):
        event = f"assigned-{self.booking}"
        self.assertIsNone(notification.read_confirmed_assignment(event))
        server.create_assignment(self.booking)
        record = notification.read_confirmed_assignment(event)
        self.assertEqual((record["event_id"], record["status"], record["complaint_id"], set(record["recipients"])),
                         (event, "confirmed", "CF-1001", {"S01", "T02"}))
        self.assertTrue(record["approval_id"])
        for other in ("assigned-nope", self.booking, f"closed-{self.booking}"):
            self.assertIsNone(notification.read_confirmed_assignment(other))
        with store.database() as db:
            self.assertIsNone(store.find_assignment(db, "nope"))
