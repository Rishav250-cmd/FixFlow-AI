"""Test the audit log of graph steps, and that every answer resumes the graph after a restart.

Everything is real except the LLM, the network and the embeddings. Set TEST_DATABASE_URL to run them.
"""

import asyncio
import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

from langgraph.checkpoint.postgres import PostgresSaver

from backend.api import audit, complaints, runs
from tests.test_approvals import ApprovalCase
from tests.test_graph import FAN, ROUTE
from tests.test_investigation_agent import answer


AGENTS = [("analyse", "node_finished"), ("investigate", "node_finished"), ("route", "node_finished"),
          ("schedule", "node_finished"), ("approval", "paused")]
BOOKED = [("approval", "resumed"), ("confirm", "node_finished"), ("follow_up", "node_finished")]
CLOSED = [("approval", "resumed"), ("close", "node_finished")]


class TestAudit(ApprovalCase):
    def setUp(self):
        super().setUp()
        # Otherwise a restart also brings back what earlier tests left waiting.
        self.sql("UPDATE complaints SET workflow_stage = 'done'")

    def steps(self, complaint_id):
        return self.sql("SELECT actor_id, event FROM audit_log WHERE complaint_id = %s AND actor_type <> 'user' "
                        "ORDER BY id", complaint_id)

    def details(self, complaint_id, node, event="node_finished"):
        ((details,),) = self.sql("SELECT details FROM audit_log WHERE complaint_id = %s AND actor_id = %s "
                                 "AND event = %s", complaint_id, node, event)
        self.assertTrue(details.pop("step_id"))
        return details

    # Pause and resume

    def test_nothing_is_booked_before_the_answer(self):
        complaint_id, item = self.submit()
        self.restart()
        self.assertEqual([status for status, _ in self.bookings(complaint_id)], ["held"])
        self.assertEqual(self.sql("SELECT count(*) FROM assignments"), [(0,)])
        for tool in ("confirm_appointment", "create_assignment", "create_in_app_notification", "send_email_notification"):
            self.assertNotIn(tool, self.calls)
        self.assertEqual(self.steps(complaint_id), AGENTS)

    def test_each_answer_resumes_correctly_after_a_restart(self):
        for action in ("approve", "edit", "reject"):
            with self.subTest(action=action):
                self.doCleanups()
                self.setUp()
                complaint_id, item = self.submit()
                held = item["proposal"]["reservation"]
                chosen, body = {key: held[key] for key in ("technician_id", "start", "end")}, {}
                if action == "edit":
                    start = datetime.fromisoformat(held["start"]) + timedelta(hours=1)
                    body = chosen = {**chosen, "start": start.isoformat(),
                                     "end": (start + timedelta(minutes=45)).isoformat()}
                elif action == "reject":
                    body = {"reason": "Not a campus building"}
                self.restart()
                self.assertEqual(self.waiting(), item)
                self.assertEqual(self.decide(item, action=action, **body).status_code, 202)

                self.assertEqual(self.steps(complaint_id), AGENTS + (CLOSED if action == "reject" else BOOKED))
                self.assertEqual(self.details(complaint_id, "approval", "resumed")["action"], action)
                self.assertEqual(self.calls.count("save_analysis"), 1)  # earlier steps did not run again
                if action == "reject":
                    detail = self.detail(complaint_id)
                    self.assertEqual((detail["resolution"], detail["workflow_stage"]), ("rejected", "done"))
                    self.assertEqual(self.bookings(complaint_id), [])
                    self.assertNotIn("confirm_appointment", self.calls)
                else:
                    booked = self.assert_booked_once(complaint_id)["appointment"]
                    self.assertEqual({key: booked[key] for key in chosen}, chosen)

    # Once per step

    def test_each_step_has_its_result(self):
        complaint_id, item = self.submit()
        held = item["proposal"]["reservation"]
        slot = {key: held[key] for key in ("reservation_id", "technician_id", "start", "end")}
        self.assertEqual(self.details(complaint_id, "analyse"),
                         {"category": "Electrical", "severity": "medium", "is_emergency": False, "confidence": 0.9})
        found = self.details(complaint_id, "investigate")
        self.assertEqual((set(found), found["similar_complaints"]), ({"similar_complaints", "recurring_count"}, []))
        self.assertEqual(self.details(complaint_id, "route")["department_id"], "D01")
        self.assertEqual(self.details(complaint_id, "schedule"), {"status": "awaiting_approval", **slot})
        self.decide(item, action="approve")
        self.assertEqual(self.details(complaint_id, "confirm"), {"booked": True, **slot})
        self.assertEqual(self.details(complaint_id, "follow_up"), {"outcome": "assigned"})
        times = [time for time, in self.sql("SELECT created_at FROM audit_log ORDER BY id")]
        self.assertEqual(times, sorted(times))

    def test_a_step_that_really_runs_twice_has_two_rows(self):
        complaint_id, item = self.submit()
        night = datetime.fromisoformat(self.window["window_start"]).replace(hour=22)
        self.decide(item, action="edit", technician_id="T01", start=night.isoformat(),
                    end=(night + timedelta(minutes=30)).isoformat())
        self.assertEqual(self.steps(complaint_id), AGENTS + [
            ("approval", "resumed"), ("confirm", "node_finished"), ("schedule", "node_finished"),
            ("approval", "paused")])
        self.assertEqual(self.details(complaint_id, "confirm"), {"booked": False})

    def test_an_admin_review_and_a_duplicate(self):
        first, _ = self.submit()
        self.sql("DELETE FROM approvals")
        complaint_id, item = self.submit("?", "?", answer(first))
        self.assertEqual(self.steps(complaint_id), [("analyse", "node_finished"), ("admin_review", "paused")])
        self.decide(item, action="continue", values={"category": "Electrical", "severity": "low", "summary": "Fan",
                                                     "is_emergency": False})
        self.assertEqual(self.steps(complaint_id)[2:], [("admin_review", "resumed"), ("investigate", "node_finished"),
                                                        ("link_duplicate", "node_finished")])
        self.assertEqual(self.details(complaint_id, "analyse"), {"needs_admin_review": True})
        self.assertEqual(self.details(complaint_id, "admin_review", "resumed"), {"step": "analyse", "action": "continue"})
        self.assertEqual(self.details(complaint_id, "investigate")["duplicate_of"], first)

    def test_a_stop_in_the_middle_of_a_step_logs_it_once(self):
        for tool in ("confirm_appointment", "set_follow_up_plan"):
            with self.subTest(tool=tool):
                self.doCleanups()
                self.setUp()
                complaint_id, item = self.submit()
                with patch.object(runs, "resume_graph", AsyncMock()):
                    self.decide(item, action="approve")
                self.stop_during(tool, runs.resume_graph(runs.find_approval("approval_id", item["approval_id"])))
                self.restart()
                self.wait_for(complaint_id, "done")
                self.assertEqual(self.steps(complaint_id), AGENTS + BOOKED)

    def test_a_stop_after_logging_but_before_saving_the_step_logs_it_once(self):
        """The worst moment: the row exists, but the graph does not know yet that the step is done."""
        with patch.object(complaints, "start_graph", AsyncMock()) as start:
            complaint_id = self.new(FAN, FAN, ROUTE, **self.window)["complaint_id"]
        real, log_step = audit.save_step, audit.log_step

        async def log_and_stop(run, node, step_id, update):
            await log_step(run, node, step_id, update)
            self.reached.set()
            await asyncio.sleep(60)

        with patch.object(audit, "log_step", log_and_stop):
            self.stop_during(None, runs.start_graph(start.await_args.args[0]))
        self.assertEqual(self.steps(complaint_id), AGENTS[:1])
        self.log_in("A01")
        with patch.object(audit, "save_step", side_effect=real) as saved:
            self.restart()
            self.wait_for(complaint_id, "awaiting_approval")
        self.assertEqual(saved.call_args_list[0].args[1], "analyse")  # it did run and log again
        self.assertEqual(self.steps(complaint_id), AGENTS)

    def test_an_outage_that_is_retried_is_logged_once(self):
        real, failed = self.any_tool, []

        async def fail_once(name, **arguments):
            if name == "save_routing" and not failed:
                failed.append(name)
                raise ConnectionError("down")
            return await real(name, **arguments)

        with patch.object(self, "any_tool", fail_once):
            complaint_id, _ = self.submit(FAN, ROUTE, ROUTE)
        self.assertEqual(failed, ["save_routing"])
        self.assertEqual(self.steps(complaint_id), AGENTS)

    # Failures and secrets

    def test_a_failure_names_the_step_but_not_the_error_text(self):
        complaint_id, _ = self.submit(FAN, ValueError("postgresql://fixflow:hunter2@db"))
        self.assertEqual(self.steps(complaint_id), AGENTS[:2] + [("route", "failed")])
        self.assertEqual(self.details(complaint_id, "route", "failed"), {"error": "ValueError"})

    def test_a_failure_outside_a_step(self):
        with patch.object(PostgresSaver, "get_tuple", side_effect=RuntimeError("hunter2")):
            complaint_id, _ = self.submit()
        self.assertEqual(self.sql("SELECT actor_type, actor_id, event, details FROM audit_log"),
                         [("system", "graph", "failed", {"error": "RuntimeError"})])
        self.assertEqual(self.detail(complaint_id)["workflow_stage"], "failed")

    def test_without_a_row_the_graph_does_not_continue(self):
        with patch.object(audit, "save_step", side_effect=ValueError("audit log is broken")):
            complaint_id, _ = self.submit()
        self.assertEqual(self.detail(complaint_id)["workflow_stage"], "failed")
        self.assertEqual(self.steps(complaint_id), [("analyse", "failed")])

    def test_private_text_never_gets_in(self):
        secret = "hunter2"
        self.log_in("S01")
        complaint_id = self.new({**FAN, "summary": f"Fan, {secret}"}, {**ROUTE, "reason": secret},
                                description=f"My password is {secret}", **self.window)["complaint_id"]
        self.log_in("A01")
        self.decide(self.waiting(), action="approve")
        self.assert_booked_once(complaint_id)
        saved = json.dumps(self.sql("SELECT details, public_message FROM audit_log WHERE actor_type <> 'user'"))
        for text in (secret, "@example.test", "description", "photo", self.tokens["A01"]):
            self.assertNotIn(text, saved)

    # The endpoints

    def test_the_student_sees_safe_steps_and_the_admin_sees_all(self):
        complaint_id, item = self.submit()
        self.decide(item, action="approve")
        admin = self.get(f"/complaints/{complaint_id}/trace").json()
        self.assertEqual([(row["node"], row["event"]) for row in admin["items"]], AGENTS + BOOKED)
        self.assertEqual(set(admin["items"][0]), {"id", "created_at", "cycle_id", "node", "event", "message", "details"})
        self.assertEqual((admin["last_id"], admin["workflow_stage"]), (admin["items"][-1]["id"], "done"))
        self.log_in("S01")
        student = self.get(f"/complaints/{complaint_id}/trace").json()["items"]
        self.assertEqual([row["node"] for row in student], [node for node, _ in AGENTS + BOOKED[:-1]])
        self.assertEqual({row["details"] for row in student}, {None})
        held = item["proposal"]["reservation"]
        for hidden in (held["technician_id"], held["start"], held["reservation_id"]):
            self.assertNotIn(hidden, json.dumps(student))
        rest = self.get(f"/complaints/{complaint_id}/trace", after=student[2]["id"]).json()
        self.assertEqual(rest["items"], student[3:])
        last = student[-1]["id"]
        self.assertEqual(self.get(f"/complaints/{complaint_id}/trace", after=last).json(),
                         {"items": [], "last_id": last, "workflow_stage": "done"})

    def test_who_may_read(self):
        complaint_id, _ = self.submit()
        path = f"/complaints/{complaint_id}/trace"
        self.assert_error(self.get("/complaints/CF-999999/trace"), 404, "not_found")
        self.assert_error(self.get(path, after=-1), 422, "invalid_input", {"after"})
        self.log_in("S02")
        self.assert_error(self.get(path), 404, "not_found")
        self.assert_error(self.get("/audit-log"), 403, "not_allowed")
        self.log_in("T01")
        self.assert_error(self.get(path), 403, "not_allowed")
        self.assert_error(self.get("/audit-log"), 403, "not_allowed")
        del self.client.headers["Authorization"]
        for address in (path, "/audit-log"):
            self.assert_error(self.get(address), 401, "not_logged_in")

    def test_the_audit_log_list(self):
        complaint_id, item = self.submit()
        self.decide(item, action="approve")
        everything = self.get("/audit-log").json()
        self.assertEqual(everything["total"], len(AGENTS + BOOKED) + 1)  # and the decision itself
        ids = [row["id"] for row in everything["items"]]
        self.assertEqual(ids, sorted(ids, reverse=True))
        self.assertEqual(set(everything["items"][0]), {"id", "created_at", "complaint_id", "cycle_id", "actor_type",
                                                       "actor_id", "event", "details"})
        middle = everything["items"][4]["created_at"]
        for filters, count in (({"complaint_id": complaint_id.lower()}, 9), ({"complaint_id": "CF-1"}, 0),
                               ({"actor_id": "a01"}, 1), ({"actor_id": "schedule"}, 1), ({"event": "paused"}, 1),
                               ({"from": middle}, 5), ({"to": middle}, 5)):
            with self.subTest(filters=filters):
                self.assertEqual(self.get("/audit-log", **filters).json()["total"], count)
        page = self.get("/audit-log", page=2, page_size=4).json()
        self.assertEqual([row["id"] for row in page["items"]], ids[4:8])
        for name, value in (("event", "x"), ("from", "2027-01-01T10:00"), ("to", "x"), ("page", 0),
                            ("complaint_id", "x"), ("actor_id", "a\0")):
            with self.subTest(name=name):
                self.assert_error(self.get("/audit-log", **{name: value}), 422, "invalid_input", {name})


if __name__ == "__main__":
    import unittest

    unittest.main()
