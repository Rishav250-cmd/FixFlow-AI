"""TEMPORARY, FOR LOCAL DEVELOPMENT ONLY. The real login replaces this file on Day 6.

Set FIXFLOW_DEV_USER to a user ID, such as S01, and every request from this computer counts as
that user, without a password. It is off by default: without the setting, every request gets
`not_logged_in`. Never set it on a server that other people can reach.
"""

import logging
import os
from typing import Annotated

from fastapi import Depends, Request

from mcp_servers.complaint.store import database

from .errors import ApiError


log = logging.getLogger(__name__)
THIS_COMPUTER = {"127.0.0.1", "::1", "localhost"}


def warn_if_enabled():
    if os.getenv("FIXFLOW_DEV_USER"):
        log.warning("DEVELOPMENT ONLY: everyone on this computer is logged in as %s without a password",
                    os.environ["FIXFLOW_DEV_USER"])


def current_user(request: Request) -> dict:
    user_id = os.getenv("FIXFLOW_DEV_USER", "").strip().upper()
    # The second and third checks refuse other computers, also through a tunnel or proxy.
    if (not user_id or request.client is None or request.client.host not in THIS_COMPUTER
            or request.url.hostname not in THIS_COMPUTER or "x-forwarded-for" in request.headers):
        raise ApiError("not_logged_in", "Please log in.")
    with database() as db:
        user = db.execute("SELECT user_id, role FROM users WHERE user_id = %s AND is_active", (user_id,)).fetchone()
    if user is None:
        raise ApiError("not_logged_in", "Please log in.")
    return user


CurrentUser = Annotated[dict, Depends(current_user)]


def current_student(user: CurrentUser) -> dict:
    if user["role"] != "student":
        raise ApiError("not_allowed", "Only students can do this.")
    return user


CurrentStudent = Annotated[dict, Depends(current_student)]
