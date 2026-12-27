"""The shared state that travels through the graph. Explained in docs/graph-design.md, section 4."""

from typing import Literal, TypedDict


Category = Literal["Electrical", "Plumbing", "Civil", "Housekeeping", "Network and IT", "Other"]
Level = Literal["low", "medium", "high"]


class ComplaintState(TypedDict, total=False):
    # Set by the API at the start
    complaint_id: str
    cycle_id: str
    student_id: str
    description: str
    photo_paths: list[str]
    location: dict
    student_window: dict
    created_at: str
    skip_duplicate_check: bool

    # Filled in by the graph
    analysis: dict | None
    similar_complaints: list[dict]
    recurring_count: int
    guidelines: list[str]
    duplicate_of: str | None
    routing: dict | None
    scheduling_result: dict | None
    decision: dict | None
    assignment: dict | None
    notice: str | None
    review: dict | None
    outcome: str
