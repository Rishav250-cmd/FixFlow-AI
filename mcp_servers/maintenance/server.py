import json
from pathlib import Path

from mcp.server.fastmcp import FastMCP


DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"
ACTIVE_STATUSES = {"assigned", "in_progress"}
mcp = FastMCP("FixFlow Maintenance")


def read_records(filename: str) -> list[dict]:
    with (DATA_DIR / filename).open(encoding="utf-8") as file:
        return json.load(file)


@mcp.tool()
def list_maintenance_jobs(technician_id: str = "", status: str = "") -> list[dict]:
    """List complaint records, optionally filtering by assigned technician and status."""
    jobs = read_records("complaints.json")
    if technician_id:
        jobs = [job for job in jobs if job["assigned_technician_id"] == technician_id.upper()]
    if status:
        jobs = [job for job in jobs if job["status"] == status.lower()]
    return jobs


@mcp.tool()
def get_maintenance_job(complaint_id: str) -> dict:
    """Look up one maintenance job by its complaint ID, such as CF-1001."""
    for job in read_records("complaints.json"):
        if job["complaint_id"] == complaint_id.upper():
            return job
    return {"error": f"No complaint found with ID {complaint_id}"}


@mcp.tool()
def get_technician_workload(technician_id: str) -> dict:
    """Count this technician's assigned and in_progress complaints."""
    technician_id = technician_id.upper()
    technicians = read_records("technicians.json")
    if not any(tech["technician_id"] == technician_id for tech in technicians):
        return {"error": f"No technician found with ID {technician_id}"}

    jobs = list_maintenance_jobs(technician_id)
    active_jobs = sum(1 for job in jobs if job["status"] in ACTIVE_STATUSES)
    return {"technician_id": technician_id, "active_jobs": active_jobs}


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
