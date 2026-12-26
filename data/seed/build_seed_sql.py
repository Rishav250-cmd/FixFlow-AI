"""Turn the seed JSON files into SQL that fits docs/database.sql.

Run from the repository root:  python data/seed/build_seed_sql.py > seed.sql
Then run seed.sql once, after database.sql. The JSON files are not changed.
"""

import json
from pathlib import Path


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
        "hostel_type": hostel["type"], "capacity": hostel["capacity"], "occupied": hostel["occupied"],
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


def build_sql():
    departments = read("departments.json")
    technicians = read("technicians.json")
    department_ids = {row["name"]: row["department_id"] for row in departments}

    # Every technician is also a user. They have no password, so they cannot log in yet.
    users = [{"user_id": row["technician_id"], "role": "technician", "name": row["name"],
              "email": row["technician_id"].lower() + "@example.test"} for row in technicians]

    return "\n".join([
        "begin;",
        insert("departments", departments),
        insert("buildings", [convert_building(row, department_ids) for row in read("hostels.json")]),
        insert("users", users),
        insert("technicians", [{key: value for key, value in row.items() if key != "name"}
                               for row in technicians]),
        insert("complaints", [convert_complaint(row) for row in read("complaints.json")]),
        "commit;",
    ])


if __name__ == "__main__":
    print(build_sql())
