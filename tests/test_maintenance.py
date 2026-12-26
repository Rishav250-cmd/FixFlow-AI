import unittest
from unittest.mock import patch

from mcp_servers.maintenance import server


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
