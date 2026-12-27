import json
import re
import sys
import unittest
from collections import defaultdict
from pathlib import Path


SEED_DIR = Path(__file__).resolve().parents[1] / "data" / "seed"
sys.path.insert(0, str(SEED_DIR))

import build_seed_sql  # noqa: E402
from room_rules import all_rooms, is_valid_room  # noqa: E402


def read(filename):
    return json.loads((SEED_DIR / filename).read_text(encoding="utf-8"))


class TestSeedData(unittest.TestCase):
    def setUp(self):
        self.hostels = {hostel["building_id"]: hostel for hostel in read("hostels.json")}
        self.complaints = read("complaints.json")

    def test_counts(self):
        self.assertEqual(list(self.hostels), [f"H{number:02d}" for number in range(1, 11)])
        self.assertEqual(len(read("departments.json")), 6)
        self.assertEqual(len(read("technicians.json")), 15)
        self.assertEqual(len({row["complaint_id"] for row in self.complaints}), 200)

    def test_each_hostel_has_exactly_its_room_count(self):
        for hostel in self.hostels.values():
            with self.subTest(hostel=hostel["name"]):
                rooms = all_rooms(hostel)
                self.assertEqual(len(set(rooms)), hostel["rooms"])
                self.assertEqual(len(rooms), hostel["rooms"])

    def test_room_formats(self):
        patterns = {"numeric": r"([1-9]|1[0-4])\d{2}", "alphanumeric": r"[GFS]\d{2,3}"}
        for hostel in self.hostels.values():
            for room in all_rooms(hostel):
                self.assertRegex(room, f"^{patterns[hostel['room_style']]}$")

    def test_floors_are_divided_equally(self):
        for building_id, floors, sizes in [("H01", 7, {39, 40}), ("H02", 14, {75, 76})]:
            per_floor = defaultdict(int)
            for room in all_rooms(self.hostels[building_id]):
                per_floor[room[:-2]] += 1
            self.assertEqual(len(per_floor), floors)
            self.assertEqual(set(per_floor.values()), sizes)

    def test_room_examples(self):
        for building_id, room, expected in [
            ("H01", "219", True), ("H01", "304", True), ("H01", "740", False), ("H01", "801", False),
            ("H02", "1214", True), ("H02", "1501", False), ("H02", "300", False), ("H02", 214, False),
            ("H03", "G102", True), ("H03", "F23", True), ("H03", "219", False), ("H10", "G13", False),
        ]:
            with self.subTest(hostel=building_id, room=room):
                self.assertEqual(is_valid_room(self.hostels[building_id], room), expected)

    def test_complaint_rooms_exist_and_are_text(self):
        for row in self.complaints:
            with self.subTest(complaint=row["complaint_id"]):
                self.assertIsInstance(row["room_number"], str)
                self.assertTrue(is_valid_room(self.hostels[row["building_id"]], row["room_number"]))

    def test_a_room_in_the_text_matches_the_complaint(self):
        for row in self.complaints:
            for room in re.findall(r"\b(?:[GFS]\d{2,3}|\d{3,4})\b", row["description"]):
                self.assertEqual(room, row["room_number"])

    def test_statuses_match_the_database(self):
        self.assertEqual({row["status"] for row in self.complaints},
                         {"registered", "assigned", "in_progress", "resolved"})

    def test_users(self):
        users = read("users.json")
        self.assertEqual([user["user_id"] for user in users],
                         [f"S{number:02d}" for number in range(1, 11)] + ["A01", "A02"])
        for user in users:
            with self.subTest(user=user["user_id"]):
                self.assertTrue(user["email"].endswith("@example.test"))
                if user["user_id"].startswith("S"):
                    self.assertEqual(user["role"], "student")
                    self.assertTrue(is_valid_room(self.hostels[user["building_id"]], user["room_number"]))
                else:
                    self.assertEqual(user["role"], "admin")

    def test_converter_rejects_a_wrong_room(self):
        build_seed_sql.build_sql()
        wrong = {**self.complaints[0], "room_number": "Z99"}
        with self.assertRaisesRegex(ValueError, "invalid room"):
            build_seed_sql.check_rooms([wrong], self.hostels.values())


if __name__ == "__main__":
    unittest.main()
