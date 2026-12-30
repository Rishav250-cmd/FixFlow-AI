import json
from pathlib import Path

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

from mcp_servers.complaint.store import database, find_assignment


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


@mcp.tool()
def create_assignment(reservation_id: str) -> dict:
    """Create the job for a confirmed booking and set the complaint to assigned. Repeating it is harmless."""
    reservation_id = reservation_id.strip().lower()
    with database() as db:
        booking = db.execute("SELECT complaint_id, technician_id FROM reservations WHERE reservation_id::text = %s",
                             (reservation_id,)).fetchone()
        if booking is None:
            raise ValueError("Unknown reservation ID")
        # Two calls at the same time wait for each other here, so only one of them creates the job.
        complaint = db.execute("SELECT status, follow_up_claimed_until > now() AS is_claimed FROM complaints "
                               "WHERE complaint_id = %s FOR UPDATE", (booking["complaint_id"],)).fetchone()
        job = find_assignment(db, reservation_id)
        if job is None:
            if not db.execute("SELECT 1 FROM reservations WHERE reservation_id::text = %s AND status = 'confirmed'",
                              (reservation_id,)).fetchone():
                raise ValueError("Only a confirmed booking can become a job")
            if complaint["status"] != "registered":
                raise ValueError(f"{booking['complaint_id']} is {complaint['status']}, not registered")
            if complaint["is_claimed"]:
                raise ValueError(f"Busy: the follow-up worker is checking {booking['complaint_id']}. "
                                 "Try again in a few seconds.")
            db.execute("INSERT INTO assignments (reservation_id) VALUES (%s)", (reservation_id,))
            db.execute("UPDATE complaints SET status = 'assigned', assigned_technician_id = %s, updated_at = now() "
                       "WHERE complaint_id = %s", (booking["technician_id"], booking["complaint_id"]))
            job = find_assignment(db, reservation_id)
    return {key: job[key] for key in ("assignment_id", "reservation_id", "decided_by", "recipients")}


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    mcp.run(transport="streamable-http")
