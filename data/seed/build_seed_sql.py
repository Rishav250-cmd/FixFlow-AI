"""Turn the seed JSON files into SQL that fits docs/database.sql.

Run from the repository root:  python data/seed/build_seed_sql.py > seed.sql
Then run seed.sql once, after database.sql. The JSON files are not changed.
"""

import json
from pathlib import Path

from room_rules import is_valid_room


SEED_DIR = Path(__file__).resolve().parent


def read(filename):
    return json.loads((SEED_DIR / filename).read_text(encoding="utf-8"))


def literal(value):
    if value is None:
        return "null"
    if isinstance(value, int):
        return str(value)
    return "'" + value.replace("'", "''") + "'"


def insert(table, rows):
    columns = ", ".join(rows[0])
    values = ",\n".join("  (" + ", ".join(map(literal, row.values())) + ")" for row in rows)
    return f"insert into {table} ({columns}) values\n{values};\n"


def convert_building(hostel, department_ids):
    return {
        "building_id": hostel["hostel_id"], "name": hostel["name"], "kind": "hostel",
        "hostel_type": hostel["type"], "rooms": hostel["rooms"], "floors": hostel["floors"],
        "room_style": hostel["room_style"], "capacity": hostel["capacity"], "occupied": hostel["occupied"],
        "department_id": department_ids[hostel["department"]],
    }


def convert_complaint(complaint):
    # The database has no "closed" status. A closed complaint is a resolved one.
    status = "resolved" if complaint["status"] == "closed" else complaint["status"]
    return {
        "complaint_id": complaint["complaint_id"], "building_id": complaint["hostel_id"],
        "room_number": complaint["room_number"], "category": complaint["category"],
        "department_id": complaint["department_id"], "description": complaint["description"],
        "priority": complaint["priority"], "status": status,
        "resolution": "repaired" if status == "resolved" else None,
        "assigned_technician_id": complaint["assigned_technician_id"],
        "created_at": complaint["created_at"] + "+05:30",  # campus time
    }


def check_rooms(complaints, hostels):
    """Stop if a complaint has a room that does not exist."""
    by_id = {hostel["hostel_id"]: hostel for hostel in hostels}
    for complaint in complaints:
        if not is_valid_room(by_id[complaint["hostel_id"]], complaint["room_number"]):
            raise ValueError(f"{complaint['complaint_id']} has an invalid room: {complaint['room_number']!r}")


def build_sql():
    departments = read("departments.json")
    technicians = read("technicians.json")
    hostels = read("hostels.json")
    complaints = read("complaints.json")
    check_rooms(complaints, hostels)
    department_ids = {row["name"]: row["department_id"] for row in departments}

    # Every technician is also a user. No seed user has a password, so nobody can log in yet.
    users = read("users.json") + [
        {"user_id": row["technician_id"], "role": "technician", "name": row["name"],
         "email": row["technician_id"].lower() + "@example.test", "building_id": None, "room_number": None}
        for row in technicians]

    return "\n".join([
        "begin;",
        insert("departments", departments),
        insert("buildings", [convert_building(row, department_ids) for row in hostels]),
        insert("users", users),
        insert("technicians", [{key: value for key, value in row.items() if key != "name"}
                               for row in technicians]),
        insert("complaints", [convert_complaint(row) for row in complaints]),
        "commit;",
    ])


if __name__ == "__main__":
    print(build_sql())
