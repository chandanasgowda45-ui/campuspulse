import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from database.db import get_db, write_audit_log


def generate_otp_code():
    """Generate a cryptographically secure 6-digit numeric string."""
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_otp_code(code: str) -> str:
    """Hash code with SHA-256 for secure constant-time verification."""
    return hashlib.sha256(code.strip().encode("utf-8")).hexdigest()


def create_otp(email: str, purpose: str, user_id=None, expiry_minutes=10) -> str:
    """Store hashed OTP code in database with expiration and attempt count."""
    code = generate_otp_code()
    code_hash = hash_otp_code(code)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=expiry_minutes)

    db = get_db()
    # Invalidate previous unused OTPs for the same email and purpose
    db.execute(
        """UPDATE otp_codes SET used=1
           WHERE email=? AND purpose=? AND used=0""",
        (email.lower().strip(), purpose)
    )
    db.execute(
        """INSERT INTO otp_codes (user_id, email, code_hash, purpose, attempts, max_attempts, used, expires_at, created_at)
           VALUES (?, ?, ?, ?, 0, 5, 0, ?, ?)""",
        (user_id, email.lower().strip(), code_hash, purpose, expires_at, now)
    )
    db.commit()
    return code


def verify_otp(email: str, code: str, purpose: str):
    """
    Verify OTP with constant-time comparison, single-use enforcement,
    and a 5-attempt limit.
    Returns (success: bool, message: str)
    """
    db = get_db()
    row = db.execute(
        """SELECT * FROM otp_codes
           WHERE email=? AND purpose=? AND used=0
           ORDER BY id DESC LIMIT 1""",
        (email.lower().strip(), purpose)
    ).fetchone()

    if not row:
        return False, "No active verification code found. Please request a new one."

    # Check attempt limit
    if row["attempts"] >= row["max_attempts"]:
        db.execute("UPDATE otp_codes SET used=1 WHERE id=?", (row["id"],))
        db.commit()
        return False, "Too many failed attempts. This code has been invalidated. Please request a new one."

    # Check expiry
    expires_at = row["expires_at"]
    if isinstance(expires_at, str):
        expires_at = datetime.fromisoformat(expires_at)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > expires_at:
        db.execute("UPDATE otp_codes SET used=1 WHERE id=?", (row["id"],))
        db.commit()
        return False, "Verification code has expired. Please request a new one."

    candidate_hash = hash_otp_code(code)
    # Constant-time comparison
    if hmac.compare_digest(candidate_hash, row["code_hash"]):
        db.execute("UPDATE otp_codes SET used=1 WHERE id=?", (row["id"],))
        db.commit()
        return True, "Code verified successfully."
    else:
        new_attempts = row["attempts"] + 1
        is_used = 1 if new_attempts >= row["max_attempts"] else 0
        db.execute(
            "UPDATE otp_codes SET attempts=?, used=? WHERE id=?",
            (new_attempts, is_used, row["id"])
        )
        db.commit()
        remaining = row["max_attempts"] - new_attempts
        if remaining <= 0:
            return False, "Incorrect code. Maximum attempts reached. Please request a new code."
        return False, f"Incorrect verification code. {remaining} attempt(s) remaining."
