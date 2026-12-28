"""Opaque, revocable, same-site sessions. Guest identities are server generated."""

import os
import re
import secrets
import threading
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from fastapi import HTTPException, Request, Response
from backend import database as db

PROD = os.getenv("APP_ENV") == "production" or bool(os.getenv("VERCEL"))
COOKIE = "__Host-campus" if PROD else "campus_dev"
hasher = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1)
# Each Argon2 operation allocates 32 MiB. Bound parallel work on small hosts.
password_slots = threading.BoundedSemaphore(
    1 if os.getenv("CAMPUSBOT_CLOUD_RELEASE") == "1" else 4
)
dummy = hasher.hash(secrets.token_urlsafe())


def validate(password):
    if not 12 <= len(password) <= 128:
        raise HTTPException(400, "Use a password with 12 to 128 characters.")


def issue(response: Response, uid, name):
    token = secrets.token_urlsafe(32)
    db.save_auth_token(token, uid)
    response.set_cookie(
        COOKIE,
        token,
        secure=PROD,
        httponly=True,
        samesite="strict",
        max_age=43200,
        path="/",
    )
    return {"user": public(uid, name)}


def public(uid, name):
    guest = name.startswith("~")
    return {
        "id": uid,
        "username": "Guest" if guest else name,
        "guest": guest,
        "admin": not guest
        and bool(db.row("SELECT user_id FROM admins WHERE user_id=?", uid)),
    }


def register_user(response, name, password):
    name = name.strip().lower()
    if not re.fullmatch(r"[a-z0-9_]{3,32}", name) or name == "demo_student":
        raise HTTPException(
            400,
            "Use 3 to 32 letters, numbers or underscores. Choose a unique username.",
        )
    validate(password)
    with password_slots:
        encoded = hasher.hash(password)
    uid = db.create_user(name, "", encoded, "argon2id")
    if not uid:
        raise HTTPException(409, "Username unavailable.")
    return issue(response, uid, name)


def guest(response):
    name = "~" + secrets.token_hex(16)
    return issue(response, db.create_user(name, "", "disabled", ""), name)


def authenticate_user(response, name, password):
    user = db.get_user_by_username(name.strip().lower())
    allowed = (
        user
        and not user["username"].startswith("~")
        and user["username"] != "demo_student"
    )
    try:
        with password_slots:
            valid = hasher.verify(user["password_hash"] if allowed else dummy, password)
    except (VerificationError, InvalidHashError):
        valid = False
    if not allowed or not valid:
        raise HTTPException(401, "Invalid username or password.")
    return issue(response, user["id"], user["username"])


def get_current_user(request: Request):
    token = request.cookies.get(COOKIE)
    uid = db.get_auth_token_user_id(token) if token else None
    user = db.get_user_by_id(uid) if uid else None
    if not user:
        raise HTTPException(401, "Session expired. Please sign in again.")
    return public(uid, user["username"])


def admin(request: Request):
    user = get_current_user(request)
    if not user["admin"]:
        raise HTTPException(403, "Administrator access required.")
    return user


def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        db.delete_auth_token(token)
    response.delete_cookie(
        COOKIE, path="/", secure=PROD, httponly=True, samesite="strict"
    )
    return {"status": "signed out"}
