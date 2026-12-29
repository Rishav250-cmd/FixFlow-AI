
DEPARTMENT_MAPPING = {
    "Electrical": "D01",
    "Plumbing": "D02",
    "Civil": "D03",
    "Housekeeping": "D04",
    "Network and IT": "D05"
}


def assign_priority(description):
    text = description.lower()

    high_priority_words = [
        "sparking",
        "short circuit",
        "flooding",
        "fire",
        "exposed wire",
        "major leak"
    ]

    medium_priority_words = [
        "not working",
        "blocked",
        "broken",
        "no internet",
        "overflow"
    ]

    if any(word in text for word in high_priority_words):
        return "high"

    elif any(word in text for word in medium_priority_words):
        return "medium"

    return "low"


def route_complaint(category, description):
    department_id = DEPARTMENT_MAPPING.get(category)

    if department_id is None:
        return {
            "department_id": None,
            "priority": None,
            "status": "unassigned"
        }

    priority = assign_priority(description)

    return {
        "department_id": department_id,
        "priority": priority,
        "status": "assigned"
    }
