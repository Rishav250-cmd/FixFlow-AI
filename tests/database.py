"""A temporary PostgreSQL database for tests. Your real data is never touched.

Set TEST_DATABASE_URL to run the tests that need it. Each test class creates its own database
on that server and deletes only that one. Embeddings are faked, so no API key is needed.
"""

import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg

from mcp_servers.complaint import load_database, server


ADMIN_URL = os.getenv("TEST_DATABASE_URL")
needs_database = unittest.skipUnless(ADMIN_URL, "Set TEST_DATABASE_URL to run the database tests")


def fake_embed(text):
    """Texts about the same thing point the same way."""
    words = ["fan", "tap", "socket", "light"]
    return [1.0 if word in text.lower() else 0.1 for word in words] + [0.0] * 764


def temporary_database(test_class):
    """Create a database with the seed data for this test class and return its URL."""
    name = f"fixflow_test_{uuid4().hex}"
    with psycopg.connect(ADMIN_URL, autocommit=True) as db:
        db.execute(f"CREATE DATABASE {name}")

    def drop():
        with psycopg.connect(ADMIN_URL, autocommit=True) as db:
            db.execute(f"DROP DATABASE {name} WITH (FORCE)")

    test_class.addClassCleanup(drop)
    url = psycopg.conninfo.make_conninfo(ADMIN_URL, dbname=name)
    load_database.prepare(url, fake_embed)
    test_class.enterClassContext(patch.dict(os.environ, {"DATABASE_URL": url}))
    test_class.enterClassContext(patch.object(server, "embed", fake_embed))
    return url
