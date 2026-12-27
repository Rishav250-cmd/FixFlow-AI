"""GET /auth/me. The real login, POST /auth/login, is added here on Day 6."""

from fastapi import APIRouter

from mcp_servers.complaint.store import database

from .dev_user import CurrentUser


router = APIRouter()


@router.get("/auth/me")
def get_me(user: CurrentUser):
    with database() as db:
        return db.execute("SELECT user_id, role, name, email, building_id, room_number FROM users "
                          "WHERE user_id = %s", (user["user_id"],)).fetchone()
