"""Check one current complaint and record a follow-up through the caller's case store."""

from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid5


def utc(value):
    moment = datetime.fromisoformat(value) if isinstance(value, str) else value
    if not isinstance(moment, datetime) or moment.utcoffset() is None:
        raise ValueError("Follow-up times must include a timezone offset")
    return moment.astimezone(timezone.utc)


def decide(case, now):
    """Choose at most one action. Escalation takes precedence at the deadline."""
    status = case.get("status")
    if status in ("resolved", "closed"):
        return "no_action", "Complaint is finished."
    if status not in ("registered", "assigned", "in_progress"):
        return "needs_review", "Unsupported complaint status."
    if not case.get("due_at"):
        return "needs_review", "Complaint has no deadline."
    due = utc(case["due_at"])
    reminder = utc(case["remind_at"]) if case.get("remind_at") else None
    if reminder is not None and reminder >= due:
        return "needs_review", "The reminder must precede the deadline."
    if now >= due:
        return "escalation", "Complaint reached its deadline."
    if reminder is not None and now >= reminder:
        return "reminder", "Complaint reached its reminder time."
    return "no_action", "No follow-up is due yet."


async def check_follow_up(complaint_id, open_case, notify, *, now=None):
    """open_case guards current state until the receipt and audit event are recorded."""
    async with open_case(complaint_id) as case:
        result = {"complaint_id": complaint_id}
        if case is None or case.get("complaint_id") != complaint_id:
            return {**result, "action": "needs_review", "reason": "No matching complaint."}
        checked_at = utc(now if now is not None else datetime.now(timezone.utc))
        try:
            action, reason = decide(case, checked_at)
        except (ValueError, TypeError):
            action, reason = "needs_review", "Invalid deadline or reminder timestamp."
        if action in ("no_action", "needs_review"):
            return {**result, "action": action, "reason": reason}

        cycle = case.get("cycle_id")
        recipient = case.get(f"{action}_recipient_id")
        if not cycle or not recipient:
            return {**result, "action": "needs_review", "reason": "Missing follow-up cycle or recipient."}
        # Stable across retries and restarts; a reopened complaint gets a new cycle ID.
        def event_key(kind):
            return "followup-" + str(uuid5(NAMESPACE_URL, repr((complaint_id, cycle, kind))))

        events = case["follow_up_events"]
        event_id = event_key(action)
        if event_id in events or event_key("escalation") in events:
            return {**result, "action": "no_action", "reason": "Follow-up already recorded.",
                    "event_id": event_id if event_id in events else event_key("escalation")}

        receipt = await notify(event_id=event_id, complaint_id=complaint_id,
                               recipient_id=recipient, kind=action)
        if receipt.get("status") != "stored" or not receipt.get("notification_id"):
            raise RuntimeError("Notification MCP did not return a stored in-app receipt")
        event = {"event_id": event_id, "kind": action, "cycle_id": cycle, "recipient_id": recipient,
                 "checked_at": checked_at.isoformat(), "notification_id": receipt["notification_id"]}
        events[event_id] = event
        return {**result, "action": action, "reason": reason, "event": event}


async def follow_up_node(state, *, open_case, notify, now=None):
    """Partial graph state update. Bind the case store and Notification MCP client at integration."""
    result = await check_follow_up(state["complaint_id"], open_case, notify, now=now)
    return {"follow_up_result": result}
