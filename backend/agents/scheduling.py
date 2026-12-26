"""Standalone scheduling node. The caller supplies access to the MCP tools."""

from datetime import datetime, timedelta


class ToolError(RuntimeError):
    """An MCP tool reported a domain error."""


def validate_window(start, end, duration):
    if any(t.tzinfo is None or t.second or t.microsecond for t in (start, end)):
        raise ValueError("Use whole-minute timestamps with timezone offsets")
    if not timedelta(0) < end - start <= timedelta(days=7):
        raise ValueError("Use a positive student window of at most seven days")
    if type(duration) is not int or not 1 <= duration <= 480:
        raise ValueError("Duration must be an integer between 1 and 480 minutes")


async def propose_schedule(request, call):
    """Return a scheduling decision for one routed complaint; call(name, **args) is async."""
    complaint = request["complaint_id"].strip().upper()
    department = request["department_id"].strip().upper()
    if not complaint or not department:
        raise ValueError("Complaint and routed department IDs are required")
    start = datetime.fromisoformat(request["window_start"])
    end = datetime.fromisoformat(request["window_end"])
    duration = request["duration_minutes"]
    validate_window(start, end, duration)
    window = dict(window_start=start.isoformat(), window_end=end.isoformat(), duration_minutes=duration)
    context = {"complaint_id": complaint, "department_id": department}

    roster = await call("list_technicians", department_id=department)
    eligible = {t["technician_id"] for t in roster
                if t["department_id"] == department and t["availability"] == "available"}

    def decision_for(booking, reason):
        if booking["status"] == "confirmed":
            return {**context, "status": "already_confirmed", "reservation": booking,
                    "reason": "Scheduling already has a confirmed appointment for this complaint."}
        begin = datetime.fromisoformat(booking["start"])
        finish = datetime.fromisoformat(booking["end"])
        matches = (booking["status"] == "held" and booking["complaint_id"] == complaint
                   and booking["technician_id"] in eligible and start <= begin < finish <= end
                   and finish - begin == timedelta(minutes=duration))
        if not matches:
            return {**context, "status": "needs_review", "reservation": booking,
                    "reason": "The existing reservation does not match the current request."}
        return {**context, "status": "awaiting_approval", "reservation": booking, "reason": reason}

    existing = await call("get_active_reservation", complaint_id=complaint)
    if existing["status"] != "none":
        return decision_for(existing, "Recovered the existing reservation.")

    options = []
    for tech in sorted(eligible):
        slots = await call("get_available_slots", technician_id=tech, **window)
        if slots:
            workload = await call("get_technician_workload", technician_id=tech)
            for slot in slots:
                begin = datetime.fromisoformat(slot["start"])
                finish = datetime.fromisoformat(slot["end"])
                if start <= begin < finish <= end and finish - begin == timedelta(minutes=duration):
                    options.append((workload["active_jobs"], begin, tech, slot["start"], slot["end"]))

    for jobs, _, tech, begin, finish in sorted(options):
        try:
            hold = await call("reserve_appointment_slot", complaint_id=complaint, technician_id=tech,
                              start=begin, end=finish)
        except ToolError as error:
            # The Scheduling tool checks again inside its write transaction.
            if str(error).endswith(("Slot overlaps an existing reservation", "Technician is unavailable",
                                    "The slot must start in the future")):
                continue
            if str(error).endswith("Complaint already has an active reservation"):
                existing = await call("get_active_reservation", complaint_id=complaint)
                if existing["status"] != "none":
                    return decision_for(existing, "Recovered a reservation made by a concurrent request.")
            raise
        return decision_for(hold, f"{tech} has {jobs} active jobs. Selected by workload, then earliest opening.")

    reason = "No available technicians in the routed department." if not eligible else (
        "No slot could be held within the student's window.")
    return {**context, "status": "no_slot", "reservation": None, "reason": reason}
