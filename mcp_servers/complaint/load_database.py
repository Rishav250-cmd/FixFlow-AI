"""Prepare the database: create the tables, load the seed data and add missing embeddings.

Run from the repository root:  python -m mcp_servers.complaint.load_database
It is safe to run again. It never deletes anything and skips the steps already done.
"""

import os
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from .embedding import embed


ROOT = Path(__file__).resolve().parents[2]


def seed_sql():
    sys.path.insert(0, str(ROOT / "data" / "seed"))
    from build_seed_sql import build_sql

    return build_sql()


def prepare(url, embed_text=embed):
    with psycopg.connect(url, autocommit=True) as db:
        if db.execute("SELECT to_regclass('public.complaints')").fetchone()[0] is None:
            db.execute((ROOT / "docs" / "database.sql").read_text(encoding="utf-8"))
            print("Created the tables")
        if db.execute("SELECT count(*) FROM departments").fetchone()[0] == 0:
            db.execute(seed_sql())
            print("Loaded the seed data")

        # Many old complaints share a description, so each different text is sent only once.
        texts = db.execute("SELECT DISTINCT coalesce(summary, description) FROM complaints "
                           "WHERE embedding IS NULL").fetchall()
        for (text,) in texts:
            db.execute("UPDATE complaints SET embedding = %s::vector WHERE embedding IS NULL "
                       "AND coalesce(summary, description) = %s", (str(embed_text(text)), text))
        print(f"Added embeddings for {len(texts)} different texts")


if __name__ == "__main__":
    load_dotenv(ROOT / ".env")
    if not os.getenv("DATABASE_URL"):
        raise SystemExit("Set DATABASE_URL in the project-root .env file")
    prepare(os.environ["DATABASE_URL"])
