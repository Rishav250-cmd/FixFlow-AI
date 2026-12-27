"""Investigation agent: find similar open complaints and decide whether this one is a duplicate."""

import json
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import ConfigDict, Field, create_model

from backend.orchestrator.state import ComplaintState

from .complaint_client import call_complaint_tool
from .llm import fill_form, gemini_model, read_prompt


def investigation_form(complaint_ids):
    """A form that accepts only these IDs, so an invented ID is an invalid answer."""
    return create_model(
        "InvestigationForm", __config__=ConfigDict(extra="forbid", str_strip_whitespace=True),
        reason=(str, Field(min_length=1, max_length=300, description="One short sentence that explains the choice")),
        duplicate_of=(Literal[tuple(complaint_ids)] | None,
                      Field(description="The ID of the complaint about the same problem, or null if there is none")))


async def find_duplicate(state, similar, model):
    """Ask the LLM to pick one similar complaint or none. Returns None if it failed twice."""
    location, analysis = state.get("location") or {}, state["analysis"]
    new = {"building_id": location.get("building_id"), "room_number": location.get("room_number"),
           "category": analysis["category"], "summary": analysis["summary"], "description": state["description"]}
    old = [{key: row[key] for key in ("complaint_id", "room_number", "description")} for row in similar]
    text = (f"<new_complaint>\n{json.dumps(new, ensure_ascii=False, indent=1)}\n</new_complaint>\n"
            f"<open_complaints>\n{json.dumps(old, ensure_ascii=False, indent=1)}\n</open_complaints>")
    form = investigation_form([row["complaint_id"] for row in similar])
    return await fill_form(model, form, [SystemMessage(read_prompt("investigation.md")), HumanMessage(text)])


async def investigate(state: ComplaintState, *, model=None, call=call_complaint_tool):
    """LangGraph node. Returns only the state fields it changed.

    It does not link the complaint. That is the job of the link_duplicate node.
    """
    # The Complaint server searches only open complaints in the same building and category.
    found = await call("find_similar_complaints", complaint_id=state["complaint_id"])
    similar = found["similar_complaints"]
    result = {"similar_complaints": similar, "recurring_count": found["recurring_count"],
              "guidelines": [],  # the Knowledge Base server does not exist yet
              "duplicate_of": None, "review": None}
    if not similar or state.get("skip_duplicate_check"):
        return result

    form = await find_duplicate(state, similar, model or gemini_model())
    if form is None:
        result["review"] = {"step": "investigate", "reason": "The AI gave an invalid answer twice."}
    else:
        result["duplicate_of"] = form.duplicate_of
    return result
