
"""Routing agent: choose the department and the priority for a new problem."""

import json
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import ConfigDict, Field, create_model

from backend.orchestrator.state import ComplaintState, Level

from .llm import fill_form, gemini_model, read_prompt
from .mcp_client import call_tool


# How long a normal repair takes, in minutes. Starting values for the team to agree.
REPAIR_MINUTES = {"D01": 30, "D02": 45, "D03": 60, "D04": 30, "D05": 30, "D06": 30}


def escalate_priority(priority, recurring_count):
    """Increase priority by one level for recurring complaints."""
    levels = ["low", "medium", "high"]

    if recurring_count < 5:
        return priority

    return levels[min(levels.index(priority) + 1, 2)]


def routing_form(department_ids):
    """A form that accepts only these departments, so an invented one is an invalid answer."""
    return create_model(
        "RoutingForm",
        __config__=ConfigDict(extra="forbid", str_strip_whitespace=True),
        reason=(
            str,
            Field(
                min_length=1,
                max_length=300,
                description="One short sentence that explains the choice",
            ),
        ),
        department_id=(
            Literal[tuple(department_ids)] | None,
            Field(
                description="The ID of the department, or null if it is not clear who should help"
            ),
        ),
        priority=(Level, Field(description="How soon this should be repaired")),
    )


async def choose_department(state, departments, model):
    """Ask the LLM to pick one of these departments. Returns None if it failed twice."""
    analysis, location = state["analysis"], state.get("location") or {}

    complaint = {
        "category": analysis["category"],
        "severity": analysis["severity"],
        "is_emergency": analysis["is_emergency"],
        "summary": analysis["summary"],
        "description": state["description"],
        "building_id": location.get("building_id"),
        "room_number": location.get("room_number"),
        "similar_problems_in_30_days": state.get("recurring_count"),
    }

    text = (
        f"<departments>\n{json.dumps(departments, ensure_ascii=False, indent=1)}\n</departments>\n"
        f"<complaint>\n{json.dumps(complaint, ensure_ascii=False, indent=1)}\n</complaint>"
    )

    form = routing_form(
        [department["department_id"] for department in departments]
    )

    return await fill_form(
        model,
        form,
        [SystemMessage(read_prompt("routing.md")), HumanMessage(text)],
    )


async def route(state: ComplaintState, *, model=None, call=call_tool):
    """LangGraph node. Returns only the state fields it changed: routing and review."""

    departments = await call("list_departments")

    form = await choose_department(
        state, departments, model or gemini_model()
    )

    if form is None:
        return {
            "routing": None,
            "review": {
                "step": "route",
                "reason": "The AI gave an invalid answer twice.",
            },
        }

    if form.department_id is None:
        return {
            "routing": None,
            "review": {
                "step": "route",
                "reason": f"The AI could not choose a department: {form.reason}",
            },
        }

    # An emergency is always high. This rule is too important to leave to the LLM.
    recurring_count = state.get("recurring_count") or 0

    priority = (
        "high"
        if state["analysis"]["is_emergency"]
        else escalate_priority(form.priority, recurring_count)
    )

    await call(
        "save_routing",
        complaint_id=state["complaint_id"],
        department_id=form.department_id,
        priority=priority,
    )

    return {
        "routing": {
            "department_id": form.department_id,
            "priority": priority,
            "reason": form.reason,
            "duration_minutes": REPAIR_MINUTES.get(form.department_id, 30),
        },
        "review": None,
    }
