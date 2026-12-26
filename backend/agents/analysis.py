"""Complaint Analysis agent: read a complaint, fill in the analysis form and save it."""

import base64

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from backend.orchestrator.state import Category, ComplaintState, Level

from .complaint_client import call_complaint_tool
from .llm import fill_form, gemini_model, read_prompt


MIN_CONFIDENCE = 0.6  # a starting guess, see docs/graph-design.md


class AnalysisForm(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    category: Category
    severity: Level
    summary: str = Field(min_length=1, max_length=200, description="One short English sentence")
    is_emergency: bool
    confidence: float = Field(ge=0, le=1, description="How sure you are, from 0 to 1")


async def classify(state, model, load_photo=None):
    """Ask the LLM about one complaint. Returns an AnalysisForm, or None if it failed twice."""
    location = state.get("location") or {}
    text = (f"Building: {location.get('building_id') or 'not given'}\n"
            f"Room: {location.get('room_number') or 'not given'}\n"
            f"<complaint>\n{state['description']}\n</complaint>")
    content = [{"type": "text", "text": text}]
    for path in state.get("photo_paths") or []:
        if load_photo is None:
            raise RuntimeError("This complaint has photos, but photo storage is not connected yet")
        mime_type, data = await load_photo(path)
        content.append({"type": "image", "mime_type": mime_type,
                        "base64": base64.b64encode(data).decode("ascii")})
    messages = [SystemMessage(read_prompt("analysis.md")), HumanMessage(content)]
    return await fill_form(model, AnalysisForm, messages)


async def analyse(state: ComplaintState, *, model=None, call=call_complaint_tool, load_photo=None):
    """LangGraph node. Returns only the state fields it changed: analysis and review."""
    form = await classify(state, model or gemini_model(), load_photo)
    if form is None:
        return {"analysis": None,
                "review": {"step": "analyse", "reason": "The AI gave an invalid answer twice."}}

    analysis = form.model_dump()
    if form.confidence < MIN_CONFIDENCE:
        # Kept as a suggestion for the admin. It is not saved until the admin confirms it.
        return {"analysis": analysis,
                "review": {"step": "analyse", "reason": f"The AI was not sure ({form.confidence:.0%})."}}

    await call("save_analysis", complaint_id=state["complaint_id"], category=form.category,
               severity=form.severity, summary=form.summary, is_emergency=form.is_emergency)
    return {"analysis": analysis, "review": None}
