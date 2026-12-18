"""PLAS (Password & Login Authentication System) — PBKDF2 hashing, policy checks, lockouts & sessions."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
from datetime import datetime, timedelta
from typing import Any

from .db import new_id, utc_now_iso

PBKDF2_ITERATIONS = 120_000
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 5
SESSION_HOURS = 12

# Demo desk passwords (seeded only as PBKDF2-HMAC-SHA256 salted hashes; never stored in plaintext in DB)
DEMO_DESK_CREDENTIALS = {
    "admin.ops": "Admin@123",
    "nurse.ward": "Nurse@123",
    "pharmacy.disp": "Pharma@123",
    "transport.fleet": "Trans@123",
}


class AuthError(Exception):
    """Raised on authentication, policy, or lockout failure."""

    def __init__(self, status: int, message: str, code: str = "auth_error") -> None:
        self.status = status
        self.message = message
        self.code = code
        super().__init__(message)


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    """Derive a salted PBKDF2-HMAC-SHA256 hash."""
    salt_val = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt_val.encode("utf-8"), PBKDF2_ITERATIONS
    )
    return dk.hex(), salt_val


def verify_password(password: str, stored_hash: str, salt: str) -> bool:
    """Constant-time PBKDF2 password verification."""
    candidate_hash, _ = hash_password(password, salt)
    return hmac.compare_digest(candidate_hash, stored_hash)


def validate_password_strength(password: str) -> dict[str, Any]:
    """Evaluate PLAS password complexity rules and return strength score."""
    checks = {
        "min_length": len(password) >= 8,
        "has_upper": bool(re.search(r"[A-Z]", password)),
        "has_lower": bool(re.search(r"[a-z]", password)),
        "has_digit": bool(re.search(r"\d", password)),
        "has_special": bool(re.search(r"[^A-Za-z0-9]", password)),
    }
    passed = sum(1 for v in checks.values() if v)
    score = int((passed / len(checks)) * 100)
    missing = []
    if not checks["min_length"]:
        missing.append("at least 8 characters")
    if not checks["has_upper"]:
        missing.append("1 uppercase letter")
    if not checks["has_lower"]:
        missing.append("1 lowercase letter")
    if not checks["has_digit"]:
        missing.append("1 digit")
    if not checks["has_special"]:
        missing.append("1 special character")

    return {
        "valid": all(checks.values()),
        "score": score,
        "checks": checks,
        "missing": missing,
    }


def log_plas_event(
    conn: sqlite3.Connection,
    *,
    user_id: str | None,
    username: str,
    desk_role: str,
    event_type: str,
    detail: str,
    success: bool,
) -> None:
    conn.execute(
        """
        INSERT INTO plas_login_logs (log_id, user_id, username, desk_role, event_type, detail, success, timestamp)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            new_id("PLAS"),
            user_id,
            username,
            desk_role,
            event_type,
            detail,
            1 if success else 0,
            utc_now_iso(),
        ),
    )


def authenticate_desk_user(
    conn: sqlite3.Connection,
    *,
    username: str,
    password: str,
    expected_desk: str | None = None,
) -> dict[str, Any]:
    """Authenticate username + password against PLAS credential store and issue session token."""
    uname = username.strip().lower()
    if not uname or not password:
        raise AuthError(400, "Username and password are required.", "validation_error")

    user_row = conn.execute(
        "SELECT * FROM users WHERE LOWER(username) = ? AND active = 1",
        (uname,),
    ).fetchone()

    if user_row is None:
        log_plas_event(
            conn,
            user_id=None,
            username=uname,
            desk_role=expected_desk or "unknown",
            event_type="LOGIN_FAILED",
            detail="Unknown username attempted sign-in",
            success=False,
        )
        conn.commit()
        raise AuthError(401, "Invalid desk username or password.", "invalid_credentials")

    user = dict(user_row)
    if expected_desk and user["role"] != expected_desk:
        log_plas_event(
            conn,
            user_id=user["user_id"],
            username=user["username"],
            desk_role=expected_desk,
            event_type="DESK_MISMATCH",
            detail=f"Account role '{user['role']}' attempted login on '{expected_desk}' desk",
            success=False,
        )
        conn.commit()
        raise AuthError(
            403,
            f"Account '{user['username']}' belongs to the {user['role'].title()} Desk, not {expected_desk.title()} Desk.",
            "desk_mismatch",
        )

    # Check active lockout
    now_dt = datetime.now().astimezone()
    locked_until = user.get("locked_until")
    if locked_until:
        lock_dt = datetime.fromisoformat(locked_until)
        if lock_dt > now_dt:
            mins = max(1, int((lock_dt - now_dt).total_seconds() // 60) + 1)
            log_plas_event(
                conn,
                user_id=user["user_id"],
                username=user["username"],
                desk_role=user["role"],
                event_type="LOCKOUT_BLOCKED",
                detail="Sign-in blocked while PLAS lockout active",
                success=False,
            )
            conn.commit()
            raise AuthError(
                423,
                f"Account locked by PLAS after failed attempts. Retry in ~{mins} min or ask Admin Desk to unlock.",
                "account_locked",
            )
        # Clear expired lock
        conn.execute(
            "UPDATE users SET locked_until = NULL, failed_attempts = 0 WHERE user_id = ?",
            (user["user_id"],),
        )
        user["failed_attempts"] = 0

    if not verify_password(password, user["password_hash"], user["password_salt"]):
        fails = int(user.get("failed_attempts") or 0) + 1
        lock_iso = None
        if fails >= MAX_FAILED_ATTEMPTS:
            lock_iso = (now_dt + timedelta(minutes=LOCKOUT_MINUTES)).isoformat(timespec="seconds")
        conn.execute(
            "UPDATE users SET failed_attempts = ?, locked_until = ? WHERE user_id = ?",
            (fails, lock_iso, user["user_id"]),
        )
        remaining = max(MAX_FAILED_ATTEMPTS - fails, 0)
        detail = (
            f"Invalid password ({fails}/{MAX_FAILED_ATTEMPTS}; locked for {LOCKOUT_MINUTES}m)"
            if lock_iso
            else f"Invalid password ({remaining} attempts remaining)"
        )
        log_plas_event(
            conn,
            user_id=user["user_id"],
            username=user["username"],
            desk_role=user["role"],
            event_type="LOGIN_FAILED",
            detail=detail,
            success=False,
        )
        conn.commit()
        if lock_iso:
            raise AuthError(
                423,
                f"Account locked by PLAS for {LOCKOUT_MINUTES} minutes after {MAX_FAILED_ATTEMPTS} failed password attempts.",
                "account_locked",
            )
        raise AuthError(
            401,
            f"Invalid password. {remaining} attempt(s) remaining before PLAS lockout.",
            "invalid_credentials",
        )

    # Valid credentials -> reset fail counter, issue session token
    token = secrets.token_urlsafe(32)
    now_iso = now_dt.isoformat(timespec="seconds")
    expires_iso = (now_dt + timedelta(hours=SESSION_HOURS)).isoformat(timespec="seconds")
    conn.execute(
        "UPDATE users SET failed_attempts = 0, locked_until = NULL, last_login_at = ? WHERE user_id = ?",
        (now_iso, user["user_id"]),
    )
    conn.execute(
        """
        INSERT INTO plas_sessions (token, user_id, desk_role, created_at, expires_at, revoked)
        VALUES (?, ?, ?, ?, ?, 0)
        """,
        (token, user["user_id"], user["role"], now_iso, expires_iso),
    )
    log_plas_event(
        conn,
        user_id=user["user_id"],
        username=user["username"],
        desk_role=user["role"],
        event_type="LOGIN_SUCCESS",
        detail=f"Authenticated on {user['role'].title()} Desk",
        success=True,
    )
    return {
        "token": token,
        "expires_at": expires_iso,
        "user": sanitize_user(dict(conn.execute("SELECT * FROM users WHERE user_id = ?", (user["user_id"],)).fetchone())),
    }


def resolve_session_user(conn: sqlite3.Connection, token: str | None) -> dict[str, Any]:
    """Validate an active PLAS session token and return sanitized user dict."""
    if not token:
        raise AuthError(401, "PLAS session required. Please sign in to a Desk.", "unauthenticated")

    sess = conn.execute(
        "SELECT * FROM plas_sessions WHERE token = ? AND revoked = 0",
        (token,),
    ).fetchone()
    if sess is None:
        raise AuthError(401, "Invalid or expired PLAS session. Please sign in again.", "invalid_session")

    if datetime.fromisoformat(sess["expires_at"]) <= datetime.now().astimezone():
        conn.execute("UPDATE plas_sessions SET revoked = 1 WHERE token = ?", (token,))
        conn.commit()
        raise AuthError(401, "PLAS session expired. Please sign in again.", "session_expired")

    user = conn.execute(
        "SELECT * FROM users WHERE user_id = ? AND active = 1",
        (sess["user_id"],),
    ).fetchone()
    if user is None:
        raise AuthError(401, "User account is inactive.", "inactive_user")
    return sanitize_user(dict(user))


def revoke_session(conn: sqlite3.Connection, token: str | None) -> None:
    if not token:
        return
    sess = conn.execute("SELECT * FROM plas_sessions WHERE token = ?", (token,)).fetchone()
    if sess is not None:
        user = conn.execute("SELECT username, role FROM users WHERE user_id = ?", (sess["user_id"],)).fetchone()
        conn.execute("UPDATE plas_sessions SET revoked = 1 WHERE token = ?", (token,))
        if user:
            log_plas_event(
                conn,
                user_id=sess["user_id"],
                username=user["username"],
                desk_role=user["role"],
                event_type="LOGOUT",
                detail="Signed out from Desk session",
                success=True,
            )


def change_own_password(
    conn: sqlite3.Connection,
    *,
    user_id: str,
    current_password: str,
    new_password: str,
) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    if row is None:
        raise AuthError(404, "User not found.", "not_found")
    if not verify_password(current_password, row["password_hash"], row["password_salt"]):
        log_plas_event(
            conn,
            user_id=user_id,
            username=row["username"],
            desk_role=row["role"],
            event_type="PASSWORD_CHANGE_FAILED",
            detail="Current password verification failed",
            success=False,
        )
        conn.commit()
        raise AuthError(401, "Current password is incorrect.", "invalid_credentials")

    strength = validate_password_strength(new_password)
    if not strength["valid"]:
        raise AuthError(
            400,
            f"Password must include {', '.join(strength['missing'])}.",
            "weak_password",
        )
    if current_password == new_password:
        raise AuthError(400, "New password must differ from your current password.", "same_password")

    new_hash, new_salt = hash_password(new_password)
    now = utc_now_iso()
    conn.execute(
        """
        UPDATE users
        SET password_hash = ?, password_salt = ?, password_updated_at = ?, must_rotate = 0
        WHERE user_id = ?
        """,
        (new_hash, new_salt, now, user_id),
    )
    log_plas_event(
        conn,
        user_id=user_id,
        username=row["username"],
        desk_role=row["role"],
        event_type="PASSWORD_CHANGED",
        detail="User updated PLAS password",
        success=True,
    )
    updated = dict(conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone())
    return sanitize_user(updated)


def admin_rotate_password(
    conn: sqlite3.Connection,
    *,
    admin_user: dict[str, Any],
    target_user_id: str,
    new_password: str | None = None,
    force_rotate: bool = True,
    unlock_only: bool = False,
) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM users WHERE user_id = ?", (target_user_id,)).fetchone()
    if row is None:
        raise AuthError(404, "Target user not found.", "not_found")

    now = utc_now_iso()
    if unlock_only:
        conn.execute(
            "UPDATE users SET failed_attempts = 0, locked_until = NULL WHERE user_id = ?",
            (target_user_id,),
        )
        log_plas_event(
            conn,
            user_id=target_user_id,
            username=row["username"],
            desk_role=row["role"],
            event_type="ACCOUNT_UNLOCKED",
            detail=f"Unlocked by {admin_user['display_name']}",
            success=True,
        )
        updated = dict(conn.execute("SELECT * FROM users WHERE user_id = ?", (target_user_id,)).fetchone())
        return {"user": sanitize_user(updated), "generated_password": None}

    generated = None
    pwd = (new_password or "").strip()
    if not pwd:
        # Generate compliant LAPS-style rotated password
        pwd = f"Hc!{secrets.token_hex(3).capitalize()}9#{secrets.randbelow(90)+10}"
        generated = pwd
    else:
        strength = validate_password_strength(pwd)
        if not strength["valid"]:
            raise AuthError(
                400,
                f"Rotated password must include {', '.join(strength['missing'])}.",
                "weak_password",
            )

    new_hash, new_salt = hash_password(pwd)
    conn.execute(
        """
        UPDATE users
        SET password_hash = ?, password_salt = ?, password_updated_at = ?, must_rotate = ?, failed_attempts = 0, locked_until = NULL
        WHERE user_id = ?
        """,
        (new_hash, new_salt, now, 1 if force_rotate else 0, target_user_id),
    )
    # Revoke prior sessions for the rotated account unless admin rotated self
    if target_user_id != admin_user["user_id"]:
        conn.execute(
            "UPDATE plas_sessions SET revoked = 1 WHERE user_id = ?",
            (target_user_id,),
        )
    log_plas_event(
        conn,
        user_id=target_user_id,
        username=row["username"],
        desk_role=row["role"],
        event_type="ADMIN_ROTATED_PASSWORD",
        detail=f"Credential rotated by {admin_user['display_name']} (force_rotate={force_rotate})",
        success=True,
    )
    updated = dict(conn.execute("SELECT * FROM users WHERE user_id = ?", (target_user_id,)).fetchone())
    return {"user": sanitize_user(updated), "generated_password": generated}


def sanitize_user(user: dict[str, Any]) -> dict[str, Any]:
    """Strip sensitive PBKDF2 hash/salt before returning user object in API responses."""
    clean = dict(user)
    clean.pop("password_hash", None)
    clean.pop("password_salt", None)
    clean["is_locked"] = bool(
        clean.get("locked_until")
        and datetime.fromisoformat(clean["locked_until"]) > datetime.now().astimezone()
    )
    return clean
