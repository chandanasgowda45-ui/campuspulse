from itsdangerous import URLSafeTimedSerializer
from flask import current_app


def get_token_serializer():
    secret_key = current_app.config.get("SECRET_KEY") or current_app.config.get("SESSION_SECRET") or "default-secret"
    return URLSafeTimedSerializer(secret_key, salt="campuspulse-password-reset")


def generate_password_reset_token(email: str, session_version: int = 1) -> str:
    s = get_token_serializer()
    return s.dumps({"email": email.lower().strip(), "v": session_version})


def verify_password_reset_token(token: str, max_age_seconds: int = 1800):
    """Verify reset token with 30 minute expiry (default 1800s). Returns dict or None."""
    s = get_token_serializer()
    try:
        data = s.loads(token, max_age=max_age_seconds)
        return data
    except Exception:
        return None
