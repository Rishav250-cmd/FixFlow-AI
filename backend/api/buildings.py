"""GET /buildings, the list for the complaint form."""

from fastapi import APIRouter

from mcp_servers.complaint.store import database

from .dev_user import CurrentUser


router = APIRouter()


@router.get("/buildings")
def list_buildings(user: CurrentUser):
    with database() as db:
        return {"items": db.execute("SELECT building_id, name, kind FROM buildings ORDER BY building_id").fetchall()}
