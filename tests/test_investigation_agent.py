import unittest

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from backend.agents.investigation import investigate
from backend.agents.scheduling import ToolError
from backend.orchestrator.state import ComplaintState
from tests.test_analysis_agent import scripted


def answer(duplicate_of, reason="Same fan in the same room."):
    return {"reason": reason, "duplicate_of": duplicate_of}


class FakeComplaintServer:
    """Applies the same limits as the real tool: open, same building and same category."""

    def __init__(self, *complaints):
        self.complaints = {row["complaint_id"]: row for row in complaints}
        self.calls = []

    async def __call__(self, name, **arguments):
        self.calls.append((name, arguments))
        new = self.complaints[arguments["complaint_id"]]
        similar = [
            {**{key: row[key] for key in ("complaint_id", "status", "description", "room_number")}, "similarity": 0.9}
            for row in self.complaints.values()
            if row is not new and row["status"] != "resolved"
            and (row["building_id"], row["category"]) == (new["building_id"], new["category"])]
        return {"similar_complaints": similar[:5], "recurring_count": len(similar) + 1}


def complaint(complaint_id, description, room="214", building="H02", category="Electrical", status="registered"):
    return {"complaint_id": complaint_id, "description": description, "room_number": room,
            "building_id": building, "category": category, "status": status}


FAN = complaint("CF-1201", "The ceiling fan in my room makes a loud noise", status="assigned")


class TestInvestigationAgent(unittest.IsolatedAsyncioTestCase):
    async def run_agent(self, new, *answers, old=(FAN,), **state):
        self.server, self.model = FakeComplaintServer(*old, new), scripted(*answers)
        self.state = {
            "complaint_id": new["complaint_id"], "description": new["description"],
            "location": {"building_id": new["building_id"], "room_number": new["room_number"]},
            "analysis": {"category": new["category"], "severity": "medium", "summary": "The fan is noisy.",
                         "is_emergency": False, "confidence": 0.9}, **state}
        return await investigate(self.state, model=self.model, call=self.server)

    async def test_true_duplicate(self):
        result = await self.run_agent(complaint("CF-1202", "Fan is very noisy"), answer("CF-1201"))
        self.assertEqual(result, {
            "similar_complaints": [{"complaint_id": "CF-1201", "status": "assigned", "room_number": "214",
                                    "description": FAN["description"], "similarity": 0.9}],
            "recurring_count": 2, "guidelines": [], "duplicate_of": "CF-1201", "review": None})
        # It only searches. Linking belongs to another node.
        self.assertEqual(self.server.calls, [("find_similar_complaints", {"complaint_id": "CF-1202"})])

    async def test_similar_but_different_room(self):
        new = complaint("CF-1202", "The ceiling fan in my room makes a loud noise", room="310")
        result = await self.run_agent(new, answer(None, "The fans are in different rooms."))
        self.assertIsNone(result["duplicate_of"])
        self.assertIsNone(result["review"])
        self.assertEqual(len(result["similar_complaints"]), 1)
        # The LLM can only follow the room rule if it sees the rule and both rooms.
        system, human = self.model.requests[0]
        self.assertIn("**Different rooms:** not a duplicate", system.text)
        self.assertIn('"room_number": "310"', human.text)
        self.assertIn('"room_number": "214"', human.text)

    async def test_different_building_never_reaches_the_llm(self):
        result = await self.run_agent(complaint("CF-1202", FAN["description"], building="H01"))
        self.assertEqual((result["similar_complaints"], result["duplicate_of"]), ([], None))
        self.assertEqual(self.model.requests, [])

    async def test_no_match(self):
        new = complaint("CF-1202", "The power socket near my bed is dead")
        result = await self.run_agent(new, answer(None, "A socket is not a fan."))
        self.assertEqual((result["duplicate_of"], result["review"]), (None, None))
        self.assertEqual(len(self.model.requests), 1)

    async def test_hinglish_duplicate_of_an_english_complaint(self):
        new = complaint("CF-1202", "Mere kamre ka pankha bahut awaaz karta hai")
        result = await self.run_agent(new, answer("CF-1201"))
        self.assertEqual(result["duplicate_of"], "CF-1201")
        text = self.model.requests[0][1].text
        self.assertIn(new["description"], text)
        self.assertIn("The fan is noisy.", text)  # the English summary helps the comparison
        self.assertIn(FAN["description"], text)

    async def test_an_invented_id_is_retried_with_the_error(self):
        result = await self.run_agent(complaint("CF-1202", "Fan noisy"), answer("CF-9999"), answer("CF-1201"))
        self.assertEqual(result["duplicate_of"], "CF-1201")
        self.assertEqual(len(self.model.requests), 2)
        self.assertIn("duplicate_of", self.model.requests[1][-1].text)

    async def test_two_invalid_answers_go_to_admin_review(self):
        # CF-1202 is the new complaint itself, so it is not a valid choice either.
        for wrong in ("not json", "", answer("CF-9999"), answer("CF-1202"), answer("none"), answer("CF-1201", " "),
                      {"reason": "No ID"}):
            with self.subTest(wrong=wrong):
                result = await self.run_agent(complaint("CF-1202", "Fan noisy"), wrong, wrong, answer("CF-1201"))
                self.assertIsNone(result["duplicate_of"])
                self.assertEqual(result["review"], {"step": "investigate",
                                                    "reason": "The AI gave an invalid answer twice."})
                self.assertEqual(len(self.model.requests), 2)
                self.assertEqual(len(result["similar_complaints"]), 1)  # the admin needs these to decide

    async def test_skip_duplicate_check(self):
        result = await self.run_agent(complaint("CF-1202", "Fan noisy"), skip_duplicate_check=True)
        self.assertIsNone(result["duplicate_of"])
        self.assertEqual(result["recurring_count"], 2)
        self.assertEqual(self.model.requests, [])

    async def test_graph_retries_an_outage_but_not_a_broken_rule(self):
        for error, expected_calls in [(ConnectionError("down"), 2), (ToolError("Save the analysis first"), 1)]:
            with self.subTest(error=error):
                await self.run_agent(complaint("CF-1202", "Fan noisy"), answer(None))
                calls, server, model = [], self.server, scripted(answer("CF-1201"))

                async def call(name, **arguments):
                    calls.append(name)
                    if len(calls) == 1:
                        raise error
                    return await server(name, **arguments)

                async def node(state):
                    return await investigate(state, model=model, call=call)

                builder = StateGraph(ComplaintState)
                builder.add_node("investigate", node, retry_policy=RetryPolicy(initial_interval=0.01))
                builder.add_edge(START, "investigate")
                builder.add_edge("investigate", END)
                run = builder.compile().ainvoke({**self.state, "review": {"step": "analyse", "reason": "Old"}})
                if isinstance(error, ToolError):
                    with self.assertRaises(ToolError):
                        await run
                else:
                    result = await run
                    self.assertEqual((result["duplicate_of"], result["review"]), ("CF-1201", None))
                self.assertEqual(len(calls), expected_calls)


if __name__ == "__main__":
    unittest.main()
