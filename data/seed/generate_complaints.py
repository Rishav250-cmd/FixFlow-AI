
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

random.seed(42)

departments = {
    "Electrical": "D01",
    "Plumbing": "D02",
    "Civil": "D03",
    "Housekeeping": "D04",
    "Network and IT": "D05"
}

complaint_types = {
    "Electrical": [
        "Fan not working",
        "Light not working",
        "Power socket damaged",
        "Electrical wiring issue"
    ],
    "Plumbing": [
        "Water leakage",
        "Tap not working",
        "Blocked drain",
        "No water supply"
    ],
    "Civil": [
        "Wall crack",
        "Damaged door",
        "Broken window",
        "Ceiling leakage"
    ],
    "Housekeeping": [
        "Room cleaning required",
        "Washroom cleaning required",
        "Garbage not collected"
    ],
    "Network and IT": [
        "WiFi not working",
        "Internet connection slow",
        "Network connectivity issue"
    ]
}

statuses = ["registered", "assigned", "in_progress", "resolved", "closed"]
priorities = ["low", "medium", "high"]

technicians = {
    "D01": ["T01", "T02", "T03"],
    "D02": ["T04", "T05", "T06"],
    "D03": ["T07", "T08", "T09"],
    "D04": ["T10", "T11", "T12"],
    "D05": ["T13", "T14"]
}

hostels = [f"H{i:02d}" for i in range(1, 11)]

complaints = []

for i in range(200):
    category = random.choice(list(complaint_types.keys()))
    department_id = departments[category]
    status = random.choice(statuses)

    technician_id = None
    if status != "registered":
        technician_id = random.choice(technicians[department_id])

    created_date = datetime(2026, 11, 1) + timedelta(
        days=random.randint(0, 47)
    )

    complaint = {
        "complaint_id": f"CF-{1001 + i}",
        "hostel_id": random.choice(hostels),
        "room_number": str(random.randint(101, 399)),
        "category": category,
        "department_id": department_id,
        "description": random.choice(complaint_types[category]),
        "priority": random.choice(priorities),
        "status": status,
        "assigned_technician_id": technician_id,
        "created_at": created_date.isoformat()
    }

    complaints.append(complaint)

output_path = Path(__file__).parent / "complaints.json"

with open(output_path, "w") as file:
    json.dump(complaints, file, indent=2)

print(f"Successfully generated {len(complaints)} complaints!")
print(f"Saved to: {output_path}")
