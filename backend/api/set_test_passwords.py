"""Give the synthetic accounts a password, so that you can log in as them.

Set TEST_PASSWORD in .env, then run from the repository root:  python -m backend.api.set_test_passwords
All of them get the same password. Accounts with a real email address are never changed.
"""

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from .auth import hash_password


def set_passwords(url, password):
    if len(password) < 8:
        raise SystemExit("Set TEST_PASSWORD in the project-root .env file to at least 8 characters")
    with psycopg.connect(url) as db:
        users = db.execute("SELECT user_id FROM users WHERE email LIKE '%@example.test' ORDER BY user_id").fetchall()
        for (user_id,) in users:
            db.execute("UPDATE users SET password_hash = %s WHERE user_id = %s", (hash_password(password), user_id))
    return [user_id for (user_id,) in users]


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    if not os.getenv("DATABASE_URL"):
        raise SystemExit("Set DATABASE_URL in the project-root .env file")
    changed = set_passwords(os.environ["DATABASE_URL"], os.getenv("TEST_PASSWORD", ""))
    print(f"Set the test password for {len(changed)} accounts: {', '.join(changed)}")
