"""Trusted operator commands. Never give the public API a password reset or promotion switch."""

import argparse
import getpass
import secrets
import time
from pathlib import Path
from backend import database as db, auth


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command", choices=["admin", "revoke", "reset", "prune", "backup", "metrics"]
    )
    parser.add_argument("username", nargs="?")
    args = parser.parse_args()
    db.init_db()
    if args.command == "prune":
        db.retention()
    elif args.command == "metrics":
        from backend.monitor import stats

        print(stats())
    elif args.command == "backup":
        if db.USE_POSTGRES:
            parser.error("Use pg_dump for PostgreSQL")
        import sqlite3

        path = Path(".runtime") / f"backup-{time.time_ns()}.db"
        path.parent.mkdir(exist_ok=True)
        with db.transaction() as conn, sqlite3.connect(path) as out:
            conn.backup(out)
            if out.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Backup check failed")
        print(path)
    else:
        user = db.get_user_by_username(args.username or "")
        if not user or user["username"].startswith("~"):
            parser.error("Registered account required")
        uid = user["id"]
        if args.command == "reset":
            password = getpass.getpass("New password (12+ characters): ")
            auth.validate(password)
            if password != getpass.getpass("Repeat password: "):
                parser.error("Passwords differ")
        with db.transaction() as c:
            if args.command == "admin":
                c.execute(
                    "INSERT INTO admins VALUES (?) ON CONFLICT DO NOTHING", (uid,)
                )
            if args.command == "revoke":
                c.execute("DELETE FROM admins WHERE user_id=?", (uid,))
            if args.command == "reset":
                c.execute(
                    "UPDATE users SET password_hash=?,salt='argon2id' WHERE id=?",
                    (auth.hasher.hash(password), uid),
                )
            c.execute("DELETE FROM auth_tokens WHERE user_id=?", (uid,))
        db.record(secrets.token_hex(12), "operator." + args.command, provider=str(uid))
        print("Done. Existing sessions revoked.")


if __name__ == "__main__":
    main()
