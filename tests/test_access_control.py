"""Test passwords, tokens and roles. No database is needed: the few lookups are faked."""

import os
import time
import unittest
from unittest.mock import MagicMock, patch

import jwt
from starlette.requests import Request

from backend.api import auth
from backend.api.auth import (current_admin, current_student, current_technician, current_user, hash_password,
                              is_right_password,
                              make_token, read_token)
from backend.api.errors import ApiError


SECRET = "only-for-tests-" + "x" * 32


class TestAccessControl(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"AUTH_SECRET": SECRET}))

    def make_request(self, authorization=None):
        headers = [] if authorization is None else [(b"authorization", authorization.encode("latin-1"))]
        return Request({"type": "http", "method": "GET", "path": "/", "query_string": b"", "headers": headers})

    def check_error(self, authorization, code="not_logged_in"):
        with self.assertRaises(ApiError) as context:
            current_user(self.make_request(authorization))
        self.assertEqual(context.exception.code, code)

    def users(self, row):
        """Stand in for the users table."""
        db = MagicMock()
        db.execute.return_value.fetchone.return_value = row
        database = self.enterContext(patch.object(auth, "database"))
        database.return_value.__enter__.return_value = db
        return db

    # Passwords

    def test_a_password_is_hashed_with_its_own_salt(self):
        first, second = hash_password("correct horse"), hash_password("correct horse")
        self.assertNotEqual(first, second)
        self.assertNotIn("correct horse", first)
        self.assertTrue(first.startswith("scrypt$16384$8$5$"))
        self.assertTrue(is_right_password("correct horse", first))
        for wrong in ("Correct horse", "correct horse ", "", "é"):
            with self.subTest(wrong=wrong):
                self.assertFalse(is_right_password(wrong, first))

    def test_an_account_without_a_password_cannot_log_in(self):
        with patch.object(auth, "scrypt", wraps=auth.scrypt) as scrypt:
            self.assertFalse(is_right_password("anything", None))
        scrypt.assert_called_once()  # it takes as long as a real check

    # Tokens

    def test_no_login_is_rejected_without_asking_the_database(self):
        db = self.users({"user_id": "S01", "role": "student"})
        token = make_token("S01")
        for authorization in (None, "", "Bearer", "Bearer ", "Bearer x.y.z", "Bearer \xe9", token, f"Basic {token}"):
            with self.subTest(authorization=authorization):
                self.check_error(authorization)
        db.execute.assert_not_called()

    def test_changed_expired_and_foreign_tokens_are_rejected(self):
        soon = int(time.time()) + 60
        head, body, signature = make_token("S01").split(".")
        admin_body = make_token("A01").split(".")[1]
        for name, token in {
            "changed user": f"{head}.{admin_body}.{signature}", "no signature": f"{head}.{body}.",
            "expired": jwt.encode({"sub": "S01", "exp": int(time.time()) - 1}, SECRET, "HS256"),
            "other key": jwt.encode({"sub": "S01", "exp": soon}, "y" * 32, "HS256"),
            "unsigned": jwt.encode({"sub": "S01", "exp": soon}, None, "none"),
            "never ends": jwt.encode({"sub": "S01"}, SECRET, "HS256"),
            "no user": jwt.encode({"exp": soon}, SECRET, "HS256"),
        }.items():
            with self.subTest(name=name):
                self.assertIsNone(read_token(token))

    def test_a_token_lasts_eight_hours(self):
        token = make_token("S01")
        self.assertEqual(read_token(token), "S01")
        claims = jwt.decode(token, SECRET, algorithms=["HS256"])
        self.assertEqual(set(claims), {"sub", "iat", "exp"})
        self.assertEqual(claims["exp"] - claims["iat"], 8 * 60 * 60)

    def test_a_missing_or_short_secret_is_refused(self):
        for value in ("", "short", " " * 40):
            with self.subTest(value=value), patch.dict(os.environ, {"AUTH_SECRET": value}):
                with self.assertRaisesRegex(RuntimeError, "AUTH_SECRET"):
                    make_token("S01")

    # Users and roles

    def test_unknown_or_inactive_user_is_rejected(self):
        db = self.users(None)
        self.check_error(f"Bearer {make_token('S99')}")
        self.assertIn("is_active", db.execute.call_args.args[0])

    def test_active_student_is_accepted(self):
        student = {"user_id": "S01", "role": "student"}
        db = self.users(student)
        for kind in ("Bearer", "bearer"):
            self.assertEqual(current_user(self.make_request(f"{kind} {make_token('S01')}")), student)
        self.assertEqual(db.execute.call_args.args[1], ("S01",))

    def test_each_check_accepts_only_its_own_role(self):
        for check, allowed in ((current_student, "student"), (current_technician, "technician"),
                               (current_admin, "admin")):
            for role in ("student", "technician", "admin"):
                user = {"user_id": "X01", "role": role}
                with self.subTest(check=check.__name__, role=role):
                    if role == allowed:
                        self.assertEqual(check(user), user)
                        continue
                    with self.assertRaises(ApiError) as context:
                        check(user)
                    self.assertEqual(context.exception.code, "not_allowed")


if __name__ == "__main__":
    unittest.main()
