"""Test the complaint endpoints with a real PostgreSQL, the real tools and the real graph.

Only the network, the LLM, the embeddings and the servers other than Complaint are faked. Set TEST_DATABASE_URL to run them.
"""

import io
import json
import logging
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient
from mcp.server.fastmcp.exceptions import ToolError as ServerToolError
from PIL import Image, ImageCms
from PIL.PngImagePlugin import PngInfo

from backend.agents.scheduling import ToolError
from backend.api import complaints, photos, runs
from backend.api.auth import hash_password
from backend.api.main import app
from backend.api.set_test_passwords import set_passwords
from backend.orchestrator.graph import build_graph
from mcp_servers.complaint import server
from tests.database import needs_database, temporary_database
from tests.test_analysis_agent import scripted
from tests.test_graph import FAN, ROUTE, Campus
from tests.test_investigation_agent import answer


LIST_FIELDS = {"complaint_id", "description", "summary", "category", "priority", "is_emergency", "building_id",
               "building_name", "room_number", "status", "resolution", "workflow_stage", "appointment", "due_at",
               "created_at"}
DETAIL_FIELDS = LIST_FIELDS | {"student_window", "department", "photos", "duplicate_of", "resolution_note",
                               "resolved_at", "rating", "feedback", "cycle_id", "admin"}
PASSWORD = "only-for-tests"
FORM = {"description": "Fan is noisy", "building_id": "H02", "room_number": "214"}
CORNERS = {(10, 10): (255, 0, 0), (50, 10): (0, 255, 0), (10, 30): (0, 0, 255), (50, 30): (255, 255, 255)}
# How a camera would store an upright picture for each value of the orientation note.
STORED = {1: None, 2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
          4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_90,
          7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_270}


def picture(kind, orientation=1, **options):
    """A 60 x 40 picture with a different colour in each corner, as a file."""
    image = Image.new("RGB", (60, 40))
    for (x, y), colour in CORNERS.items():
        image.paste(colour, (x // 30 * 30, y // 20 * 20, x // 30 * 30 + 30, y // 20 * 20 + 20))
    if STORED[orientation] is not None:
        image = image.transpose(STORED[orientation])
    file = io.BytesIO()
    image.save(file, kind, **options)
    return file.getvalue()


def picture_with_metadata(kind, orientation):
    exif = Image.Exif()
    exif[0x0112], exif[0x010F] = orientation, "SECRET phone"
    exif.get_ifd(0x8825).update({1: "N", 2: (25.0, 29.0, 31.0), 3: "E", 4: (81.0, 51.0, 49.0), 29: "SECRET date"})
    options = {"exif": exif, "icc_profile": ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()}
    if kind == "PNG":
        options["pnginfo"] = PngInfo()
        options["pnginfo"].add_text("Comment", "SECRET text")
    else:
        options["xmp"] = b"<x:xmpmeta xmlns:x='adobe:ns:meta/'>SECRET place</x:xmpmeta>"
    if kind == "JPEG":
        options["comment"] = "SECRET comment"
    return picture(kind, orientation, **options) + b"SECRET data after the end"


JPEG, PNG, WEBP = picture("JPEG"), picture("PNG"), picture("WEBP")


async def call_tool(name, **arguments):
    """The real tool with its real input checks, but without the network."""
    try:
        result = await server.mcp.call_tool(name, arguments)
    except ServerToolError as error:
        if "Service unavailable" in str(error):
            raise ConnectionError(str(error)) from error
        raise ToolError(str(error)) from error
    return json.loads(result[0].text)


@needs_database
class TestComplaintApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.url = temporary_database(cls)
        cls.tokens = {}
        cls.photo_dir = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.enterClassContext(patch.dict(os.environ, {"FIXFLOW_PHOTO_DIR": cls.photo_dir,
                                                        "AUTH_SECRET": "only-for-tests-" + "x" * 32}))
        with psycopg.connect(cls.url) as db:
            db.execute("UPDATE users SET password_hash = %s", (hash_password(PASSWORD),))
        cls.enterClassContext(patch.object(complaints, "call_tool", call_tool))

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        with psycopg.connect(self.url) as db:
            db.execute("UPDATE complaints SET status = 'resolved', resolution = 'repaired', resolved_at = now() "
                       "WHERE status <> 'resolved'")
            db.execute("DELETE FROM reservations")
            db.execute("DELETE FROM approvals")
        self.client = TestClient(app, base_url="http://127.0.0.1:8080")
        self.log_in("S01")
        self.campus = Campus()  # stands in for the other servers
        self.answers()

    def send_login(self, email, password=PASSWORD):
        return self.client.post("/api/v1/auth/login", json={"email": email, "password": password})

    def log_in(self, user_id):
        """Log in as in the real app, once per user, because a password check is slow on purpose."""
        if user_id not in self.tokens:
            response = self.send_login(f"{user_id.lower()}@example.test")
            self.assertEqual(response.status_code, 200, response.text)
            self.tokens[user_id] = response.json()["access_token"]
        self.client.headers["Authorization"] = f"Bearer {self.tokens[user_id]}"

    def answers(self, *answers):
        """Prepare what the LLM says. Without an answer the graph fails."""
        self.model = scripted(*answers)

        self.enterContext(patch.object(runs, "build_graph", self.graph))

    def graph(self, call=None, **options):
        return build_graph(model=self.model, call=call or self.any_tool, **options)

    async def any_tool(self, name, **arguments):
        is_real = name in {tool.name for tool in await server.mcp.list_tools()}
        return await (call_tool if is_real else self.campus)(name, **arguments)

    def sql(self, query, *values):
        with psycopg.connect(self.url) as db:
            cursor = db.execute(query, values)
            return cursor.fetchall() if cursor.description else None

    def count(self):
        return self.sql("SELECT count(*) FROM complaints")[0][0]

    def post(self, files=(), **changes):
        form = {name: value for name, value in {**FORM, **changes}.items() if value is not None}
        return self.client.post("/api/v1/complaints", data=form,
                                files=[("photos", ("a.jpg", data, "image/jpeg")) for data in files] or None)

    def new(self, *answers, **changes):
        self.answers(*answers)
        response = self.post(**changes)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def get(self, path, **params):
        return self.client.get(f"/api/v1{path}", params=params)

    def detail(self, complaint_id):
        return self.get(f"/complaints/{complaint_id}").json()

    def assert_error(self, response, status, code, fields=None):
        self.assertEqual(response.status_code, status, response.text)
        body = response.json()
        self.assertEqual(set(body), {"error"})
        self.assertEqual(set(body["error"]), {"code", "message", "fields"})
        self.assertEqual(body["error"]["code"], code)
        if fields is None:
            self.assertIsNone(body["error"]["fields"])
        else:
            self.assertEqual(set(body["error"]["fields"]), fields)

    # Login and roles

    def test_login_returns_the_contract_shape(self):
        for email in ("s01@example.test", " S01@Example.Test "):
            with self.subTest(email=email):
                body = self.send_login(email).json()
                self.assertEqual(set(body), {"access_token", "token_type", "expires_in", "user"})
                self.assertEqual((body["token_type"], body["expires_in"]), ("bearer", 28800))
                self.assertEqual(body["user"], self.get("/auth/me").json())
                self.assertNotIn("hash", json.dumps(body))

    def test_a_wrong_login_never_says_what_is_wrong(self):
        self.sql("UPDATE users SET is_active = false WHERE user_id = 'S04'")
        self.sql("UPDATE users SET password_hash = NULL WHERE user_id = 'S05'")
        answers = []
        for email, password in (("s01@example.test", "wrong"), ("s01@example.test", PASSWORD.upper()),
                                ("nobody@example.test", PASSWORD), ("' OR 1=1 --", PASSWORD),
                                ("s01@example.test\0x", PASSWORD), ("s04@example.test", PASSWORD),
                                ("s05@example.test", PASSWORD)):
            with self.subTest(email=email, password=password):
                response = self.send_login(email, password)
                self.assert_error(response, 401, "wrong_login")
                answers.append(response.text)
        self.assertEqual(len(set(answers)), 1)

    def test_an_incomplete_login_names_the_fields(self):
        for body, fields in (({}, {"email", "password"}), ({"email": "s01@example.test"}, {"password"}),
                             ({"email": "", "password": "x" * 201}, {"email", "password"})):
            with self.subTest(body=body):
                self.assert_error(self.client.post("/api/v1/auth/login", json=body), 422, "invalid_input", fields)

    def test_every_page_needs_a_login(self):
        self.client.headers.pop("Authorization")
        for headers in ({}, {"Authorization": "Bearer made.up.token"}, {"X-User": "A01"}):
            with self.subTest(headers=headers):
                for path in ("/complaints", "/complaints/CF-1001", "/auth/me", "/buildings", "/approvals"):
                    self.assert_error(self.client.get(f"/api/v1{path}", headers=headers), 401, "not_logged_in")
                for path in ("/complaints", "/approvals/x/decision"):
                    self.assert_error(self.client.post(f"/api/v1{path}", data=FORM, headers=headers),
                                      401, "not_logged_in")

    def test_the_old_temporary_user_is_gone(self):
        self.client.headers.pop("Authorization")
        with patch.dict(os.environ, {"FIXFLOW_DEV_USER": "A01"}):
            self.assert_error(self.get("/complaints"), 401, "not_logged_in")

    def test_an_account_that_is_switched_off_loses_access_at_once(self):
        self.log_in("S03")
        self.sql("UPDATE users SET is_active = false WHERE user_id = 'S03'")
        self.assert_error(self.get("/complaints"), 401, "not_logged_in")

    def test_the_api_does_not_start_without_a_secret(self):
        with patch.dict(os.environ, {"AUTH_SECRET": ""}), self.assertRaisesRegex(RuntimeError, "AUTH_SECRET"):
            with self.client:
                pass

    def test_test_passwords_are_only_for_synthetic_accounts(self):
        self.sql("INSERT INTO users (user_id, role, name, email) VALUES ('X01', 'admin', 'Real', 'real@campus.edu')")
        self.addCleanup(self.sql, "DELETE FROM users WHERE user_id = 'X01'")
        old = dict(self.sql("SELECT user_id, password_hash FROM users"))
        self.addCleanup(self.sql, "UPDATE users SET password_hash = %s WHERE user_id <> 'X01'", old["S01"])
        changed = set_passwords(self.url, "another password")
        self.assertEqual(len(changed), 27)
        new = dict(self.sql("SELECT user_id, password_hash FROM users"))
        self.assertEqual({user for user in new if new[user] != old[user]}, set(changed))
        self.assertIsNone(new["X01"])
        self.assertEqual(self.send_login("t01@example.test", "another password").status_code, 200)
        with self.assertRaises(SystemExit):
            set_passwords(self.url, "short")

    # Approvals

    def add_approval(self, complaint_id, name, kind="approval"):
        return str(self.sql("INSERT INTO approvals (complaint_id, cycle_id, interrupt_id, kind, proposal) "
                            "VALUES (%s, '1', %s, %s, '{\"type\": \"test\"}') RETURNING approval_id",
                            complaint_id, name, kind)[0][0])

    def test_only_admins_can_use_the_approval_routes(self):
        approval_id = self.add_approval("CF-1001", "roles")
        decision = f"/api/v1/approvals/{approval_id}/decision"
        for user_id in ("S01", "T01"):
            with self.subTest(user_id=user_id):
                self.log_in(user_id)
                self.assert_error(self.get("/approvals"), 403, "not_allowed")
                self.assert_error(self.client.post(decision, json={"action": "approve"}), 403, "not_allowed")
                self.assert_error(self.client.post("/api/v1/approvals/x/decision"), 403, "not_allowed")
        self.log_in("A01")
        self.assertEqual(self.get("/approvals").json()["total"], 1)
        self.assert_error(self.client.post("/api/v1/approvals/x/decision"), 404, "not_found")
        # Saving a decision is not built yet. It must say so and change nothing.
        self.assert_error(self.client.post(decision, json={"action": "approve"}), 409, "wrong_state")
        self.assertEqual(self.sql("SELECT action, decided_at FROM approvals"), [(None, None)])

    def test_the_approval_queue(self):
        self.log_in("A01")
        self.assertEqual(self.get("/approvals").json(), {"items": [], "page": 1, "page_size": 20, "total": 0})
        ids = {}
        for name, complaint_id, priority, emergency in (("low", "CF-1001", "low", False), ("high", "CF-1002", "high", False),
                                                        ("urgent", "CF-1003", "low", True)):
            self.sql("UPDATE complaints SET priority = %s, is_emergency = %s WHERE complaint_id = %s",
                     priority, emergency, complaint_id)
            ids[name] = self.add_approval(complaint_id, name)
        ids["review"] = self.add_approval("CF-1004", "review", "admin_review")
        self.sql("UPDATE complaints SET priority = NULL, is_emergency = false WHERE complaint_id = 'CF-1004'")
        body = self.get("/approvals").json()
        self.assertEqual([item["approval_id"] for item in body["items"]],
                         [ids[name] for name in ("urgent", "high", "low", "review")])
        self.assertEqual(set(body["items"][0]), {
            "approval_id", "kind", "complaint_id", "description", "building_name", "room_number", "is_emergency",
            "priority", "waiting_since", "proposal", "decision"})
        self.assertEqual((body["items"][0]["proposal"], body["items"][0]["decision"]), ({"type": "test"}, None))
        self.assertEqual([item["approval_id"] for item in self.get("/approvals", kind="admin_review").json()["items"]],
                         [ids["review"]])
        self.sql("UPDATE approvals SET action = 'reject', reason = 'No', decided_by = 'A01', decided_at = now() "
                 "WHERE approval_id::text = %s", ids["low"])
        self.assertEqual(self.get("/approvals").json()["total"], 3)
        (decided,) = self.get("/approvals", state="decided").json()["items"]
        self.assertEqual(set(decided["decision"]), {"action", "decided_by", "decided_at", "technician_id", "start",
                                                    "end", "values", "reason"})
        self.assertEqual((decided["decision"]["action"], decided["decision"]["decided_by"]), ("reject", "A01"))
        self.assert_error(self.get("/approvals", state="x"), 422, "invalid_input", {"state"})

    # The user and the building list, for the form

    def test_me(self):
        self.assertEqual(self.get("/auth/me").json(), {
            "user_id": "S01", "role": "student", "name": "Student 01", "email": "s01@example.test",
            "building_id": "H02", "room_number": "214"})
        self.log_in("T01")
        self.assertEqual(self.get("/auth/me").json(), {
            "user_id": "T01", "role": "technician", "name": "Technician 01", "email": "t01@example.test",
            "building_id": None, "room_number": None})

    def test_buildings(self):
        for user_id in ("S01", "T01", "A01"):
            with self.subTest(user_id=user_id):
                self.log_in(user_id)
                body = self.get("/buildings").json()
                self.assertEqual(set(body), {"items"})
                self.assertEqual([item["building_id"] for item in body["items"]],
                                 [f"H{number:02d}" for number in range(1, 11)])
                self.assertEqual(body["items"][1],
                                 {"building_id": "H02", "name": "Chandrashekhar Azad", "kind": "hostel"})

    # Submitting

    def test_submit_returns_the_contract_shape(self):
        start = (datetime.now(timezone.utc) + timedelta(days=1)).replace(second=0, microsecond=0)
        body = self.new(description="  Fan is noisy ", building_id="h02", window_start=start.isoformat(),
                        window_end=(start + timedelta(hours=3)).isoformat())
        self.assertEqual(set(body), DETAIL_FIELDS)
        expected = {"description": "Fan is noisy", "building_id": "H02", "building_name": "Chandrashekhar Azad",
                    "room_number": "214", "status": "registered", "workflow_stage": "analysing", "cycle_id": "1",
                    "is_emergency": False, "photos": []}
        self.assertEqual({name: body[name] for name in expected}, expected)
        empty = DETAIL_FIELDS - set(expected) - {"complaint_id", "created_at", "student_window"}
        self.assertEqual({name for name in empty if body[name] is not None}, set())
        self.assertEqual(set(body["student_window"]), {"start", "end"})
        self.assertEqual(datetime.fromisoformat(body["student_window"]["start"]), start)
        self.assertTrue(body["student_window"]["start"].endswith("+05:30"))

    def test_the_window_and_room_are_optional(self):
        body = self.new(room_number=None)
        start, end = (datetime.fromisoformat(body["student_window"][name]) for name in ("start", "end"))
        self.assertEqual(end - start, timedelta(days=7))
        self.assertGreater(start, datetime.now(timezone.utc))
        self.assertIsNone(body["room_number"])

    def test_bad_input_names_the_fields_and_saves_nothing(self):
        before = self.count()
        soon = (datetime.now(timezone.utc) + timedelta(days=1)).replace(second=0, microsecond=0)
        times = {"window_start": soon.isoformat(), "window_end": (soon + timedelta(hours=1)).isoformat()}
        for changes, fields in [
            ({"description": None}, {"description"}), ({"description": "  "}, {"description"}),
            ({"description": "x" * 2001}, {"description"}), ({"description": "a\0b"}, {"description"}),
            ({"building_id": None}, {"building_id"}), ({"building_id": "H99"}, {"building_id"}),
            ({"building_id": "H\0"}, {"building_id"}), ({"room_number": "999"}, {"room_number"}),
            ({"window_start": times["window_start"]}, {"window_end"}),
            ({"window_end": times["window_end"]}, {"window_start"}),
            ({"window_start": "x", "window_end": "2030-01-01T10:00"}, {"window_start", "window_end"}),
            ({**times, "window_start": (soon - timedelta(days=3)).isoformat()}, {"window_start"}),
            ({**times, "window_end": times["window_start"]}, {"window_end"}),
            ({**times, "window_end": (soon + timedelta(days=8)).isoformat()}, {"window_end"}),
            ({"description": " ", "room_number": "999"}, {"description", "room_number"}),
        ]:
            with self.subTest(changes=changes):
                self.assert_error(self.post(**changes), 422, "invalid_input", fields)
        self.assertEqual(self.count(), before)

    def test_the_required_message_matches_the_contract(self):
        for description in (None, "", "  "):
            with self.subTest(description=description):
                self.assertEqual(self.post(description=description).json(), {"error": {
                    "code": "invalid_input", "message": "Please describe the problem.",
                    "fields": {"description": "Required"}}})

    def test_only_students_can_submit(self):
        for user_id in ("T01", "A01"):
            with self.subTest(user_id=user_id):
                self.log_in(user_id)
                self.assert_error(self.post(), 403, "not_allowed")

    def test_the_student_cannot_choose_another_owner(self):
        body = self.new(student_id="S02")
        self.assertEqual(self.sql("SELECT student_id FROM complaints WHERE complaint_id = %s",
                                  body["complaint_id"]), [("S01",)])

    # Photos

    def test_photos_are_stored_privately_and_open_with_a_link(self):
        body = self.new(FAN, files=[JPEG, PNG, WEBP])
        self.assertEqual([set(photo) for photo in body["photos"]], [{"photo_id", "kind", "url", "created_at"}] * 3)
        self.assertEqual({photo["kind"] for photo in body["photos"]}, {"before"})
        opened = [self.client.get(photo["url"]) for photo in body["photos"]]
        self.assertEqual({(reply.headers["content-type"], Image.open(io.BytesIO(reply.content)).format)
                          for reply in opened}, {("image/jpeg", "JPEG"), ("image/png", "PNG"), ("image/webp", "WEBP")})
        self.assertNotIn("a.jpg", {path.name for path in Path(self.photo_dir).iterdir()})
        human = self.model.requests[0][1]
        self.assertEqual(sum(part["type"] != "text" for part in human.content), 3)

    def test_hidden_data_is_removed_before_storing_and_before_the_ai(self):
        for kind in ("JPEG", "PNG", "WEBP"):
            with self.subTest(kind=kind):
                original = picture_with_metadata(kind, 6)
                before = Image.open(io.BytesIO(original))
                self.assertTrue(before.getexif().get_ifd(0x8825))  # the test photo really has a location
                self.assertIn(b"SECRET", original)

                self.answers(FAN, answer(None))
                with patch.object(runs, "load_photo", wraps=photos.load_photo) as loaded:
                    body = self.post(files=[original]).json()
                stored = self.client.get(body["photos"][0]["url"]).content
                self.assertNotIn(b"SECRET", stored)
                image = Image.open(io.BytesIO(stored))
                self.assertEqual(dict(image.getexif()), {})
                self.assertEqual(set(image.info) & {"exif", "xmp", "icc_profile", "comment", "Comment"}, set())
                loaded.assert_awaited_once()  # the AI gets the stored file, never the original
                self.assertEqual((Path(self.photo_dir) / loaded.await_args.args[0]).read_bytes(), stored)

    def test_photos_stay_upright(self):
        for kind in ("JPEG", "PNG", "WEBP"):
            for orientation in STORED:
                with self.subTest(kind=kind, orientation=orientation):
                    original = picture_with_metadata(kind, orientation)
                    suffix = photos.find_type(original)
                    image = Image.open(io.BytesIO(photos.remove_metadata(suffix, original)))
                    self.assertEqual(image.size, (60, 40))
                    for place, colour in CORNERS.items():
                        for found, expected in zip(image.convert("RGB").getpixel(place), colour):
                            self.assertAlmostEqual(found, expected, delta=12)

    def test_see_through_pictures_stay_see_through(self):
        file = io.BytesIO()
        Image.new("RGBA", (20, 20), (255, 0, 0, 0)).save(file, "PNG")
        image = Image.open(io.BytesIO(photos.remove_metadata(".png", file.getvalue())))
        self.assertEqual(image.getpixel((5, 5))[3], 0)

    def test_photo_links_expire_and_cannot_be_changed(self):
        url = self.new(files=[JPEG])["photos"][0]["url"]
        with patch.object(photos.time, "time", return_value=datetime.now().timestamp() + 301):
            self.assert_error(self.client.get(url), 404, "not_found")
        for changed in (url[:-1] + ("0" if url[-1] != "0" else "1"), url.replace("expires=", "expires=9"),
                        url.split("?")[0], url.split("signature=")[0] + "signature=%C3%A9"):
            with self.subTest(changed=changed):
                self.assert_error(self.client.get(changed), 404, "not_found")

    def test_photo_type_and_size(self):
        before, files = self.count(), set(Path(self.photo_dir).iterdir())
        big = JPEG + b"x" * (photos.MAX_BYTES - len(JPEG))
        for uploads, status, code, fields in [
            ([b"GIF89a"], 415, "photo_type", None), ([b"<svg></svg>"], 415, "photo_type", None),
            ([b""], 415, "photo_type", None), ([JPEG, b"%PDF-1.7"], 415, "photo_type", None),
            ([JPEG[:-200]], 415, "photo_type", None), ([PNG[:40]], 415, "photo_type", None),
            ([b"\xff\xd8\xffnot a photo"], 415, "photo_type", None),
            ([big + b"x"], 413, "photo_too_large", None), ([big + b"x" * 12_000_000], 413, "photo_too_large", None),
            ([JPEG] * 4, 422, "invalid_input", {"photos"}),
        ]:
            with self.subTest(code=code, uploads=len(uploads)):
                self.assert_error(self.post(files=uploads), status, code, fields)
        with patch.object(photos, "MAX_PIXELS", 60 * 40 - 1):
            self.assert_error(self.post(files=[JPEG]), 413, "photo_too_large")
        self.assertEqual(self.count(), before)
        self.assertEqual(set(Path(self.photo_dir).iterdir()), files)
        self.assertEqual(len(self.new(files=[big])["photos"]), 1)  # exactly 5 MB is allowed

    def test_git_ignores_the_photo_folder(self):
        with patch.dict(os.environ):
            os.environ.pop("FIXFLOW_PHOTO_DIR")
            folder = photos.folder()
        root = Path(__file__).resolve().parents[1]
        self.assertIn(f"/{folder.relative_to(root)}/", (root / ".gitignore").read_text().splitlines())

    def test_an_outage_saves_nothing(self):
        before, files = self.count(), set(Path(self.photo_dir).iterdir())
        with patch.object(complaints, "call_tool", side_effect=ConnectionError("down")):
            self.assert_error(self.post(files=[JPEG]), 503, "service_down")
        with patch.dict(os.environ, {"FIXFLOW_PHOTO_DIR": "/dev/null/photos"}):
            self.assert_error(self.post(files=[JPEG]), 503, "service_down")
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://127.0.0.1:1/none"}):
            self.assert_error(self.get("/complaints"), 503, "service_down")
        self.assertEqual(self.count(), before)
        self.assertEqual(set(Path(self.photo_dir).iterdir()), files)

    # What the graph does with a new complaint

    def test_a_duplicate_is_linked_and_the_student_is_told(self):
        first = self.new(FAN, ROUTE)["complaint_id"]
        self.campus.calls.clear()
        self.log_in("S02")
        second = self.new(FAN, answer(first), description="Pankha awaaz karta hai")
        self.assertIsNone(second["duplicate_of"])  # the answer is sent before the agents start
        saved = self.detail(second["complaint_id"])
        self.assertEqual(saved["duplicate_of"], {"complaint_id": first, "status": "registered"})
        self.assertEqual((saved["workflow_stage"], saved["status"]), ("done", "registered"))
        self.assertEqual((saved["category"], saved["summary"]), ("Electrical", "The ceiling fan is noisy."))
        self.assertEqual(self.campus.calls, [("create_in_app_notification", {
            "event_id": f"duplicate-{second['complaint_id']}-1", "complaint_id": second["complaint_id"],
            "recipient_id": "S02", "kind": "status_update"})])
        self.assert_error(self.get(f"/complaints/{first}"), 404, "not_found")  # still S01's complaint
        self.log_in("A01")
        self.assertEqual(self.detail(first)["admin"], {"student_id": "S01", "severity": "medium", "remind_at": None,
                                                       "linked_complaints": [second["complaint_id"]]})

    def test_a_new_problem_waits_for_approval(self):
        complaint_id = self.new(FAN, ROUTE)["complaint_id"]
        saved = self.detail(complaint_id)
        self.assertEqual((saved["workflow_stage"], saved["status"]), ("awaiting_approval", "registered"))
        self.assertEqual((saved["department"]["department_id"], saved["priority"]), ("D01", "medium"))
        self.assertIsNone(saved["appointment"])  # a hold is not an appointment
        self.assertEqual(self.campus.names().count("reserve_appointment_slot"), 1)
        self.assertNotIn("confirm_appointment", self.campus.names())

    def test_the_stage_follows_the_graph(self):
        stages, save_stage = [], runs.save_stage

        def remember(state, stage):
            stages.append(stage)
            save_stage(state, stage)

        with patch.object(runs, "save_stage", remember):
            self.new(FAN, ROUTE)
        self.assertEqual(stages, ["analysing", "investigating", "routing", "scheduling", "awaiting_approval"])

    def test_unclear_answers_go_to_an_admin(self):
        self.assertEqual(self.detail(self.new("?", "?")["complaint_id"])["workflow_stage"], "needs_admin_review")

    def test_an_original_that_was_just_finished_goes_to_an_admin(self):
        first = self.new(FAN, ROUTE)["complaint_id"]
        self.campus.calls.clear()

        async def finish_first(name, **arguments):
            if name == "link_duplicate":
                self.sql("UPDATE complaints SET status = 'resolved', resolution = 'repaired', resolved_at = now() "
                         "WHERE complaint_id = %s", first)
            return await self.any_tool(name, **arguments)

        self.model = scripted(FAN, answer(first))
        with patch.object(runs, "build_graph", partial(self.graph, finish_first)):
            saved = self.detail(self.post().json()["complaint_id"])
        self.assertEqual((saved["workflow_stage"], saved["duplicate_of"]), ("needs_admin_review", None))
        self.assertEqual(self.campus.calls, [])  # no notice

    def test_a_failed_run_is_visible(self):
        complaint_id = self.new(RuntimeError("no LLM"))["complaint_id"]
        self.assertEqual(self.detail(complaint_id)["workflow_stage"], "failed")

    def test_interrupted_runs_are_marked_at_start(self):
        complaint_id = self.new()["complaint_id"]
        for stage, expected in (("investigating", "failed"), ("scheduling", "failed"), ("awaiting_approval", "failed"),
                                ("needs_admin_review", "failed"), ("done", "done")):
            with self.subTest(stage=stage):
                self.sql("UPDATE complaints SET workflow_stage = %s WHERE complaint_id = %s", stage, complaint_id)
                with self.client:
                    self.assertEqual(self.detail(complaint_id)["workflow_stage"], expected)

    # Reading

    def test_each_role_sees_only_its_own_complaints(self):
        self.new()  # the seed complaints belong to no student
        self.log_in("S02")
        self.new()
        for user_id, condition in (("S01", "student_id = 'S01'"), ("S02", "student_id = 'S02'"),
                                   ("T01", "assigned_technician_id = 'T01'"), ("A01", "true")):
            with self.subTest(user_id=user_id):
                self.log_in(user_id)
                expected = {row[0] for row in self.sql(f"SELECT complaint_id FROM complaints WHERE {condition}")}
                seen, page = set(), 1
                while items := self.get("/complaints", page=page, page_size=100).json()["items"]:
                    seen, page = seen | {item["complaint_id"] for item in items}, page + 1
                self.assertEqual(seen, expected)
                self.assertTrue(expected)
                hidden = self.sql(f"SELECT complaint_id FROM complaints WHERE NOT coalesce({condition}, false) LIMIT 5")
                for (complaint_id,) in hidden:
                    self.assert_error(self.get(f"/complaints/{complaint_id}"), 404, "not_found")

    def test_not_yours_and_not_existing_look_the_same(self):
        self.log_in("S02")
        other = self.new()["complaint_id"]
        self.log_in("S01")
        self.assertEqual(self.get(f"/complaints/{other}").json(), self.get("/complaints/CF-99999").json())
        self.assert_error(self.get("/complaints/%00"), 404, "not_found")

    def test_list_shape_filters_and_pages(self):
        ids = [self.new(FAN, ROUTE)["complaint_id"]]
        for _ in range(2):
            self.campus = Campus()
            ids.append(self.new(FAN, answer(None), ROUTE)["complaint_id"])
        body = self.get("/complaints", page_size=2).json()
        self.assertEqual(set(body), {"items", "page", "page_size", "total"})
        self.assertEqual((body["page"], body["page_size"]), (1, 2))
        self.assertEqual(set(body["items"][0]), LIST_FIELDS)
        self.assertEqual([item["complaint_id"] for item in body["items"]], ids[:0:-1])
        self.assertEqual(self.get("/complaints", page_size=2, page=2).json()["items"][0]["complaint_id"], ids[0])
        self.assertEqual(self.get("/complaints", page=9999).json()["items"], [])

        filters = {"status": "registered", "building_id": "h02", "category": "Electrical",
                   "workflow_stage": "awaiting_approval"}
        found = self.get("/complaints", **filters).json()
        self.assertTrue(set(ids) <= {item["complaint_id"] for item in found["items"]})
        for item in found["items"]:
            self.assertEqual([item[name] for name in filters], ["registered", "H02", "Electrical", "awaiting_approval"])
        self.assertEqual(self.get("/complaints", priority="high", status="registered").json()["total"], 0)

    def test_bad_filters(self):
        for name, value in (("status", "closed"), ("category", "x"), ("priority", "urgent"), ("workflow_stage", "x"),
                            ("building_id", "' OR 1=1"), ("page", "0"), ("page_size", "101"), ("page", "x")):
            with self.subTest(name=name, value=value):
                self.assert_error(self.get("/complaints", **{name: value}), 422, "invalid_input", {name})

    def test_appointment_and_department(self):
        complaint_id = self.new(FAN)["complaint_id"]
        start = datetime(2030, 1, 4, 14, tzinfo=timezone(timedelta(hours=5, minutes=30)))
        self.sql("UPDATE complaints SET status = 'assigned', assigned_technician_id = 'T01', department_id = 'D01', "
                 "priority = 'high' WHERE complaint_id = %s", complaint_id)
        approval = self.sql("INSERT INTO approvals (complaint_id, cycle_id, interrupt_id, kind, proposal) "
                            "VALUES (%s, '1', 'test', 'approval', '{}') RETURNING approval_id", complaint_id)[0][0]
        self.sql("INSERT INTO reservations (complaint_id, technician_id, starts_at, ends_at, status, expires_at, "
                 "approval_id) VALUES (%s, 'T01', %s, %s, 'confirmed', now(), %s)",
                 complaint_id, start, start + timedelta(minutes=30), approval)
        expected = {"technician_id": "T01", "technician_name": "Technician 01",
                    "start": "2030-01-04T14:00:00+05:30", "end": "2030-01-04T14:30:00+05:30"}
        for user_id in ("S01", "T01"):
            with self.subTest(user_id=user_id):
                self.log_in(user_id)
                detail = self.detail(complaint_id)
                self.assertEqual(detail["appointment"], expected)
                self.assertEqual(set(detail["department"]), {"department_id", "name"})
                self.assertIsNone(detail["admin"])
                self.assertEqual(self.get("/complaints", status="assigned").json()["items"][0]["appointment"],
                                 expected)

    # Errors from the framework

    def test_other_errors_have_the_same_shape(self):
        self.assert_error(self.get("/nothing"), 404, "not_found")
        self.assert_error(self.client.post("/api/v1/complaints", content=b"broken", headers={
            "Content-Type": "multipart/form-data"}), 422, "invalid_input", set())
        self.assert_error(self.client.post("/api/v1/complaints", content=iter([b"x"])), 413, "photo_too_large")
        with patch.object(complaints, "read_detail", side_effect=RuntimeError("secret detail")):
            response = self.client.get("/api/v1/complaints/CF-1001", headers={"Origin": "http://localhost:5173"})
        self.assert_error(response, 500, "server_error")
        self.assertNotIn("secret", response.text)
        self.assertEqual(response.headers["access-control-allow-origin"], "http://localhost:5173")


if __name__ == "__main__":
    unittest.main()
