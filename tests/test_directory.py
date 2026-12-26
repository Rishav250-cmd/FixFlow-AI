
import unittest

from mcp_servers.directory.server import (
    list_hostels,
    get_hostel_info,
    list_departments,
    get_department_info,
    list_technicians,
    get_technician_info,
)


class TestCampusDirectory(unittest.TestCase):

    def test_list_hostels(self):
        hostels = list_hostels()
        self.assertEqual(len(hostels), 10)

    def test_get_hostel_info(self):
        hostel = get_hostel_info("H01")
        self.assertEqual(hostel["name"], "Swami Vivekananda")

    def test_get_hostel_case_insensitive(self):
        hostel = get_hostel_info("h01")
        self.assertEqual(hostel["name"], "Swami Vivekananda")

    def test_unknown_hostel(self):
        result = get_hostel_info("H99")
        self.assertIn("error", result)

    def test_list_departments(self):
        departments = list_departments()
        self.assertEqual(len(departments), 6)

    def test_get_department_info(self):
        department = get_department_info("D01")
        self.assertEqual(
            department["name"],
            "Electrical Maintenance"
        )

    def test_unknown_department(self):
        result = get_department_info("D99")
        self.assertIn("error", result)

    def test_list_all_technicians(self):
        technicians = list_technicians()
        self.assertEqual(len(technicians), 15)

    def test_filter_technicians_by_department(self):
        technicians = list_technicians("D01")
        self.assertEqual(len(technicians), 3)

        for technician in technicians:
            self.assertEqual(technician["department_id"], "D01")

    def test_get_technician_info(self):
        technician = get_technician_info("T01")
        self.assertEqual(technician["name"], "Technician 01")

    def test_unknown_technician(self):
        result = get_technician_info("T99")
        self.assertIn("error", result)


if __name__ == "__main__":
    unittest.main()
