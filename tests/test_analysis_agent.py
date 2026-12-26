import json
import unittest
from unittest.mock import AsyncMock

from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from backend.agents.analysis import analyse
from backend.agents.scheduling import ToolError
from backend.orchestrator.state import ComplaintState


GOOD = {"category": "Electrical", "severity": "medium", "summary": "The ceiling fan is noisy.",
        "is_emergency": False, "confidence": 0.9}


class ScriptedGemini(ChatGoogleGenerativeAI):
    """The real Gemini class and its real answer parsing, but with prepared answers."""

    answers: list = []
    requests: list = []

    async def _agenerate(self, messages, *args, **kwargs):
        self.requests.append(messages)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        text = answer if isinstance(answer, str) else json.dumps(answer)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(text))])


def scripted(*answers):
    return ScriptedGemini(model="scripted", google_api_key="not-a-real-key", answers=list(answers), requests=[])


class TestAnalysisAgent(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.state = {"complaint_id": "CF-1201", "description": "Pankha awaaz karta hai",
                      "location": {"building_id": "H02", "room_number": "214"}, "photo_paths": []}
        self.call = AsyncMock()

    async def run_agent(self, *answers, **more):
        self.model = scripted(*answers)
        return await analyse(self.state, model=self.model, call=self.call, **more)

    async def test_valid_answer_is_saved(self):
        self.assertEqual(await self.run_agent(GOOD), {"analysis": GOOD, "review": None})
        self.call.assert_awaited_once_with("save_analysis", complaint_id="CF-1201", category="Electrical",
                                           severity="medium", summary="The ceiling fan is noisy.",
                                           is_emergency=False)

    async def test_prompt_contains_the_complaint(self):
        await self.run_agent(GOOD)
        system, human = self.model.requests[0]
        self.assertIn("is_emergency", system.text)
        for text in ("H02", "214", "<complaint>\nPankha awaaz karta hai\n</complaint>"):
            self.assertIn(text, human.text)

    async def test_one_invalid_answer_is_retried_with_the_error(self):
        result = await self.run_agent({**GOOD, "category": "Fans"}, GOOD)
        self.assertEqual(result["analysis"], GOOD)
        self.assertEqual(len(self.model.requests), 2)
        self.assertIn("category", self.model.requests[1][-1].text)

    async def test_two_invalid_answers_go_to_admin_review(self):
        for wrong in ("not json", "", {**GOOD, "confidence": 7}, {**GOOD, "severity": "urgent"},
                      {**GOOD, "summary": " "}, {"category": "Electrical"}):
            with self.subTest(wrong=wrong):
                result = await self.run_agent(wrong, wrong, GOOD)
                self.assertIsNone(result["analysis"])
                self.assertEqual(result["review"]["step"], "analyse")
                self.assertEqual(len(self.model.requests), 2)
        self.call.assert_not_awaited()

    async def test_low_confidence_goes_to_admin_review_unsaved(self):
        unsure = {**GOOD, "confidence": 0.59}
        result = await self.run_agent(unsure)
        self.assertEqual(result["analysis"], unsure)
        self.assertEqual(result["review"]["step"], "analyse")
        self.call.assert_not_awaited()
        self.assertIsNone((await self.run_agent({**GOOD, "confidence": 0.6}))["review"])

    async def test_photo_is_sent_to_the_model(self):
        self.state["photo_paths"] = ["complaints/fan.png"]
        load_photo = AsyncMock(return_value=("image/png", b"photo"))
        await self.run_agent(GOOD, load_photo=load_photo)
        load_photo.assert_awaited_once_with("complaints/fan.png")
        image = self.model.requests[0][1].content[1]
        self.assertEqual((image["type"], image["mime_type"], image["base64"]), ("image", "image/png", "cGhvdG8="))
        with self.assertRaisesRegex(RuntimeError, "photo storage"):
            await self.run_agent(GOOD)

    def graph(self, model):
        async def node(state):
            return await analyse(state, model=model, call=self.call)

        builder = StateGraph(ComplaintState)
        builder.add_node("analyse", node, retry_policy=RetryPolicy(initial_interval=0.01))
        builder.add_edge(START, "analyse")
        builder.add_edge("analyse", END)
        return builder.compile()

    async def test_graph_retries_an_outage(self):
        self.call.side_effect = [ConnectionError("down"), None]
        result = await self.graph(scripted(GOOD, GOOD)).ainvoke(self.state)
        self.assertEqual(result["analysis"], GOOD)
        self.assertEqual(self.call.await_count, 2)

    async def test_graph_does_not_retry_a_broken_rule(self):
        self.call.side_effect = ToolError("CF-1201 is resolved, not registered")
        with self.assertRaises(ToolError):
            await self.graph(scripted(GOOD, GOOD)).ainvoke(self.state)
        self.assertEqual(self.call.await_count, 1)


if __name__ == "__main__":
    unittest.main()
