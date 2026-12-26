import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from mcp_servers.notification import server, store


class TestNotification(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(store, "DB_PATH", Path(folder) / "inbox.sqlite3"))
        self.notice = dict(event_id="event-1", recipient_id="S01", complaint_id="CF-1001",
                           kind="status_update")
        self.email = "student@example.test"

    def send(self, **changes):
        args = {**self.notice, "email": self.email, **changes}
        return server.send_email_notification(**args)

    def test_fake_mailbox_captures_one_email_after_retries(self):
        first = self.send()
        self.assertEqual(first["status"], "simulated")
        self.assertEqual(self.send(), first)
        with store.database() as db:
            rows = db.execute("SELECT address, subject, message FROM fake_mailbox").fetchall()
        self.assertEqual([tuple(row) for row in rows],
                         [(self.email, "CF-1001: Status update",
                           "There is a new status update for your complaint.")])

    def test_inbox_is_per_recipient_and_newest_first(self):
        first = server.create_in_app_notification(**self.notice)
        self.assertEqual(server.create_in_app_notification(**self.notice), first)
        self.send()
        server.create_in_app_notification(**{**self.notice, "recipient_id": "S02"})
        server.create_in_app_notification(**{**self.notice, "event_id": "event-2", "kind": "reminder"})
        inbox = server.list_in_app_notifications("S01")
        self.assertEqual([item["event_id"] for item in inbox], ["event-2", "event-1"])
        self.assertEqual([item["status"] for item in inbox], ["stored", "stored"])
        self.assertEqual(len(server.list_in_app_notifications("S02")), 1)
        self.assertEqual(server.list_in_app_notifications("S03"), [])

    def test_failure_can_be_retried_with_same_id(self):
        with patch.object(server, "fake_send_email", side_effect=OSError("unavailable")):
            failed = self.send()
        self.assertEqual(failed["status"], "failed")
        with store.database() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM fake_mailbox").fetchone()[0], 0)
        self.assertEqual(self.send(), {"notification_id": failed["notification_id"], "status": "simulated"})

    def test_invalid_recipient_is_rejected(self):
        for email in ["", "no-domain", "two@example.test,other@example.test", "a@b..test"]:
            with self.subTest(email=email), self.assertRaises(ValueError):
                self.send(email=email)
        with self.assertRaises(ValueError):
            self.send(recipient_id=" ")

    def test_conflicting_retry_preserves_original(self):
        original = self.send()
        for change in [dict(kind="escalation"), dict(email="other@example.test"), dict(complaint_id="CF-8")]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "different delivery"):
                self.send(**change)
        self.assertEqual(self.send(), original)

    def test_assignment_requires_matching_trusted_event(self):
        self.notice["kind"] = "assignment_confirmed"
        approved = dict(event_id="event-1", approval_id="A-1", status="confirmed",
                        complaint_id="CF-1001", recipients={"S01": self.email})
        for record in [None, {**approved, "approval_id": ""}, {**approved, "event_id": "old"},
                       {**approved, "complaint_id": "CF-9"}, {**approved, "status": "held"},
                       {**approved, "recipients": {}}]:
            with self.subTest(record=record), patch.object(server, "read_confirmed_assignment", return_value=record):
                with self.assertRaises(ValueError):
                    server.create_in_app_notification(**self.notice)
                with self.assertRaises(ValueError):
                    self.send()
        self.assertEqual(server.list_in_app_notifications("S01"), [])
        with patch.object(server, "read_confirmed_assignment", return_value=approved):
            with self.assertRaisesRegex(ValueError, "Recipient"):
                self.send(email="another@example.test")
            self.assertEqual(self.send()["status"], "simulated")
            self.assertEqual(server.create_in_app_notification(**self.notice)["status"], "stored")

    def test_concurrent_retries_capture_one_email(self):
        ready = Barrier(2)

        def send_once():
            ready.wait(timeout=5)
            return self.send()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = [pool.submit(send_once) for _ in range(2)]
            self.assertEqual(first.result(), second.result())
        with store.database() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM fake_mailbox").fetchone()[0], 1)
