import unittest

from backend.agents.routing import REPAIR_MINUTES, escalate_priority, route
from mcp_servers.directory.server import list_departments
from tests.test_analysis_agent import scripted


def answer(department_id, priority="medium", reason="This is their kind of repair."):
    return {"reason": reason, "department_id": department_id, "priority": priority}


class TestRoutingAgent(unittest.IsolatedAsyncioTestCase):
    async def run_agent(self, *answers, category="Electrical", description="Pankha nahi chal raha",
                        severity="medium", is_emergency=False):
        self.model, self.calls = scripted(*answers), []
        state = {"complaint_id": "CF-1201", "description": description, "recurring_count": 2,
                 "location": {"building_id": "H02", "room_number": "214"},
                 "analysis": {"category": category, "severity": severity, "summary": "Something is broken.",
                              "is_emergency": is_emergency, "confidence": 0.9}}
        return await route(state, model=self.model, call=self.call)

    async def call(self, name, **arguments):
        self.calls.append((name, arguments))
        return list_departments() if name == "list_departments" else arguments

    def assert_review(self, result, reason):
        self.assertIsNone(result["routing"])
        self.assertEqual(result["review"]["step"], "route")
        self.assertIn(reason, result["review"]["reason"])
        self.assertEqual([name for name, _ in self.calls], ["list_departments"])  # nothing was saved

    async def test_each_department(self):
        for department in list_departments():
            department_id = department["department_id"]
            with self.subTest(department=department["name"]):
                result = await self.run_agent(answer(department_id))
                self.assertEqual(result, {"review": None, "routing": {
                    "department_id": department_id, "priority": "medium", "reason": "This is their kind of repair.",
                    "duration_minutes": REPAIR_MINUTES[department_id]}})
                self.assertEqual(self.calls, [("list_departments", {}), ("save_routing", {
                    "complaint_id": "CF-1201", "department_id": department_id, "priority": "medium"})])

    async def test_the_llm_sees_the_departments_and_the_complaint(self):
        await self.run_agent(answer("D01"))
        system, human = self.model.requests[0]
        self.assertIn("## department_id", system.text)
        for department in list_departments():
            self.assertIn(f'"{department["department_id"]}"', human.text)
            self.assertIn(f'"{department["name"]}"', human.text)
        for text in ("Pankha nahi chal raha", '"H02"', '"214"', '"similar_problems_in_30_days": 2'):
            self.assertIn(text, human.text)

    async def test_an_unclear_complaint_goes_to_an_admin(self):
        result = await self.run_agent(answer(None, reason="The text does not say what is broken."),
                                      category="Other", description="Bahut problem hai, please help")
        self.assert_review(result, "The text does not say what is broken.")
        self.assertEqual(len(self.model.requests), 1)  # a clear "I do not know" is a valid answer

    async def test_an_invalid_department_is_retried_with_the_error(self):
        result = await self.run_agent(answer("D99"), answer("D02"))
        self.assertEqual(result["routing"]["department_id"], "D02")
        self.assertEqual(len(self.model.requests), 2)
        self.assertIn("department_id", self.model.requests[1][-1].text)

    async def test_two_invalid_answers_go_to_an_admin(self):
        for wrong in (answer("D99"), answer("Plumbing"), answer("D01", priority="urgent"), answer("D01", reason=" "),
                      {**answer("D01"), "technician_id": "T01"}, {"department_id": "D01"}, "not json", ""):
            with self.subTest(wrong=wrong):
                result = await self.run_agent(wrong, wrong, answer("D01"))
                self.assert_review(result, "invalid answer twice")
                self.assertEqual(len(self.model.requests), 2)

    async def test_an_emergency_is_always_high(self):
        for chosen in ("low", "medium", "high"):
            with self.subTest(chosen=chosen):
                result = await self.run_agent(answer("D01", priority=chosen), severity="high", is_emergency=True,
                                              description="Socket se chingari nikal rahi hai")
                self.assertEqual(result["routing"]["priority"], "high")
                self.assertEqual(self.calls[-1][1]["priority"], "high")

    async def test_nothing_is_guessed_when_a_server_is_down(self):
        for broken in ("list_departments", "save_routing"):
            async def call(name, **arguments):
                if name == broken:
                    raise ConnectionError("down")
                return list_departments()

            with self.subTest(broken=broken), self.assertRaises(ConnectionError):
                self.call = call
                await self.run_agent(answer("D01"))

    def test_recurring_low_priority_becomes_medium(self):
        self.assertEqual(escalate_priority("low", 5), "medium")

    def test_recurring_medium_priority_becomes_high(self):
        self.assertEqual(escalate_priority("medium", 5), "high")

    def test_high_priority_never_exceeds_high(self):
        self.assertEqual(escalate_priority("high", 10), "high")

    def test_priority_does_not_change_below_five_recurring_complaints(self):
        self.assertEqual(escalate_priority("low", 4), "low")


if __name__ == "__main__":
    unittest.main()
