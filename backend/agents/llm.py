"""Helpers shared by the agents that use the LLM."""

import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI


log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]


def gemini_model():
    load_dotenv(ROOT / ".env")
    if not os.getenv("GOOGLE_API_KEY"):
        raise RuntimeError("Set GOOGLE_API_KEY in the project-root .env file")
    return ChatGoogleGenerativeAI(model=os.getenv("GEMINI_MODEL") or "gemini-3.8-flash",
                                  timeout=60, max_retries=2)


def read_prompt(name):
    return (ROOT / "backend" / "prompts" / name).read_text(encoding="utf-8")


async def fill_form(model, form, messages):
    """Ask the LLM to fill in a Pydantic form. Ask once more if the answer does not fit.

    Returns the filled form, or None after two invalid answers. If the LLM cannot be
    reached, the error is passed on so the graph can retry the node.
    """
    structured = model.with_structured_output(form, include_raw=True)
    for attempt in (1, 2):
        answer = await structured.ainvoke(messages)
        if isinstance(answer["parsed"], form):
            return answer["parsed"]
        problem = str(answer["parsing_error"] or "The answer was empty.")
        log.warning("Answer %d did not fit %s", attempt, form.__name__)
        messages = [*messages, HumanMessage(
            f"Your last answer was not valid:\n{problem[:1000]}\nFill in the form again and fix this.")]
    return None
