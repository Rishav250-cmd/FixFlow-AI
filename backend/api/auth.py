"""Login and roles: POST /auth/login, GET /auth/me, and who may use the other endpoints.

A password is stored only as a scrypt hash. After the login, the browser sends a signed token that
holds nothing but the user ID and an end time. The role is read from the database for each request,
so an account that is switched off loses access at once.
"""

import base64
import hashlib
import hmac
import os
import secrets
import time
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from mcp_servers.complaint.store import database

from .errors import ApiError


router = APIRouter()
TOKEN_SECONDS = 8 * 60 * 60
ALGORITHM = "HS256"
SCRYPT = (2**14, 8, 5)  # the cost: about 16 MB of memory for each password check
USER_FIELDS = "user_id, role, name, email, building_id, room_number"


# Passwords

def scrypt(password, salt, cost):
    n, r, p = cost
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)


def hash_password(password):
    """Return the text for users.password_hash: the method, its cost, a random salt and the hash."""
    salt = secrets.token_bytes(16)
    parts = [base64.b64encode(part).decode() for part in (salt, scrypt(password, salt, SCRYPT))]
    return "$".join(["scrypt", *map(str, SCRYPT), *parts])


# Checked when there is no such account, so the answer takes equally long and gives nothing away.
NO_ACCOUNT = hash_password(secrets.token_urlsafe())


def is_right_password(password, stored):
    _, n, r, p, salt, expected = (stored or NO_ACCOUNT).split("$")
    found = scrypt(password, base64.b64decode(salt), (int(n), int(r), int(p)))
    return hmac.compare_digest(found, base64.b64decode(expected)) and stored is not None


# Tokens

def secret():
    """The key that signs the tokens. Anyone who knows it can log in as anyone."""
    key = os.getenv("AUTH_SECRET", "").strip()
    if len(key) < 32:
        raise RuntimeError("Set AUTH_SECRET in the project-root .env file to at least 32 random characters")
    return key


def make_token(user_id):
    now = int(time.time())
    return jwt.encode({"sub": user_id, "iat": now, "exp": now + TOKEN_SECONDS}, secret(), ALGORITHM)


def read_token(token):
    """Return the user ID, or None if the token is changed, expired or not ours."""
    try:
        return jwt.decode(token, secret(), algorithms=[ALGORITHM], options={"require": ["sub", "exp"]})["sub"]
    except jwt.InvalidTokenError:
        return None


# Who is asking. The endpoints use the four types below.

def current_user(request: Request) -> dict:
    kind, _, token = request.headers.get("authorization", "").partition(" ")
    user_id = read_token(token.strip()) if kind.lower() == "bearer" else None
    user = None
    if user_id:
        with database() as db:
            user = db.execute("SELECT user_id, role FROM users WHERE user_id = %s AND is_active",
                              (user_id,)).fetchone()
    if user is None:
        raise ApiError("not_logged_in", "Please log in.")
    return user


CurrentUser = Annotated[dict, Depends(current_user)]


def current_student(user: CurrentUser) -> dict:
    if user["role"] != "student":
        raise ApiError("not_allowed", "Only students can do this.")
    return user


def current_technician(user: CurrentUser) -> dict:
    if user["role"] != "technician":
        raise ApiError("not_allowed", "Only technicians can do this.")
    return user


def current_admin(user: CurrentUser) -> dict:
    if user["role"] != "admin":
        raise ApiError("not_allowed", "Only admins can do this.")
    return user


CurrentStudent = Annotated[dict, Depends(current_student)]
CurrentTechnician = Annotated[dict, Depends(current_technician)]
CurrentAdmin = Annotated[dict, Depends(current_admin)]


# Endpoints

class Login(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=200)


@router.post("/auth/login")
def log_in(login: Login):
    email = login.email.replace("\0", "").strip().lower()
    with database() as db:
        user = db.execute(f"SELECT {USER_FIELDS}, password_hash FROM users WHERE email = %s AND is_active",
                          (email,)).fetchone()
    if not is_right_password(login.password, user and user["password_hash"]):
        # The same answer for an unknown email, a wrong password and a disabled account.
        raise ApiError("wrong_login", "The email or password is wrong.")
    del user["password_hash"]
    return {"access_token": make_token(user["user_id"]), "token_type": "bearer", "expires_in": TOKEN_SECONDS,
            "user": user}


@router.get("/auth/me")
def get_me(user: CurrentUser):
    with database() as db:
        return db.execute(f"SELECT {USER_FIELDS} FROM users WHERE user_id = %s", (user["user_id"],)).fetchone()
