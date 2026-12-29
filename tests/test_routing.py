
import unittest

from backend.orchestrator.routing import (
    route_complaint,
    assign_priority
)


class TestRouting(unittest.TestCase):

    def test_electrical_routing(self):
        result = route_complaint(
            "Electrical",
            "Light not working"
        )
        self.assertEqual(result["department_id"], "D01")
        self.assertEqual(result["priority"], "medium")

    def test_plumbing_high_priority(self):
        result = route_complaint(
            "Plumbing",
            "Major leak causing flooding"
        )
        self.assertEqual(result["department_id"], "D02")
        self.assertEqual(result["priority"], "high")

    def test_network_routing(self):
        result = route_complaint(
            "Network and IT",
            "WiFi not working"
        )
        self.assertEqual(result["department_id"], "D05")
        self.assertEqual(result["priority"], "medium")

    def test_unknown_category(self):
        result = route_complaint(
            "Unknown",
            "Something is broken"
        )
        self.assertIsNone(result["department_id"])
        self.assertEqual(result["status"], "unassigned")

    def test_low_priority(self):
        self.assertEqual(
            assign_priority("Minor paint issue"),
            "low"
        )


if __name__ == "__main__":
    unittest.main()
