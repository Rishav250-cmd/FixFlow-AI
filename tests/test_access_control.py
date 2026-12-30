
import os
import unittest
from unittest.mock import MagicMock, patch

from starlette.requests import Request

from backend.api.dev_user import current_user, current_student
from backend.api.errors import ApiError


class TestAccessControl(unittest.TestCase):

    def make_request(self, client="127.0.0.1", host="127.0.0.1",
                     headers=None):
        scope = {
            "type": "http",
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/",
            "raw_path": b"/",
            "query_string": b"",
            "headers": [
                (key.lower().encode(), value.encode())
                for key, value in (headers or {}).items()
            ],
            "client": (client, 50000),
            "server": (host, 8080),
        }
        return Request(scope)

    def check_error(self, request, code):
        with self.assertRaises(ApiError) as context:
            current_user(request)
        self.assertEqual(context.exception.code, code)

    def test_login_is_off_without_environment_variable(self):
        with patch.dict(os.environ, {}, clear=True):
            self.check_error(self.make_request(), "not_logged_in")

    def test_remote_computer_is_rejected(self):
        with patch.dict(os.environ, {"FIXFLOW_DEV_USER": "S01"}):
            self.check_error(
                self.make_request(client="192.168.1.20"),
                "not_logged_in"
            )

    def test_forwarded_request_is_rejected(self):
        with patch.dict(os.environ, {"FIXFLOW_DEV_USER": "S01"}):
            self.check_error(
                self.make_request(
                    headers={"X-Forwarded-For": "192.168.1.20"}
                ),
                "not_logged_in"
            )

    def test_unknown_user_is_rejected(self):
        db = MagicMock()
        db.execute.return_value.fetchone.return_value = None

        with patch.dict(os.environ, {"FIXFLOW_DEV_USER": "S99"}):
            with patch("backend.api.dev_user.database") as database:
                database.return_value.__enter__.return_value = db
                self.check_error(self.make_request(), "not_logged_in")

    def test_active_student_is_accepted(self):
        student = {"user_id": "S01", "role": "student"}
        db = MagicMock()
        db.execute.return_value.fetchone.return_value = student

        with patch.dict(os.environ, {"FIXFLOW_DEV_USER": "S01"}):
            with patch("backend.api.dev_user.database") as database:
                database.return_value.__enter__.return_value = db
                result = current_user(self.make_request())

        self.assertEqual(result, student)

    def test_only_students_pass_student_check(self):
        student = {"user_id": "S01", "role": "student"}
        self.assertEqual(current_student(student), student)

        for role in ("technician", "admin"):
            with self.subTest(role=role):
                with self.assertRaises(ApiError) as context:
                    current_student({"user_id": "T01", "role": role})

                self.assertEqual(context.exception.code, "not_allowed")


if __name__ == "__main__":
    unittest.main()
