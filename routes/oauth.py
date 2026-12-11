from datetime import datetime, timezone
import secrets
from flask import Blueprint, current_app, redirect, render_template, request, session, url_for
from flask_login import login_user
from database.db import get_db, write_audit_log
from services.oauth_service import oauth
from auth import User

oauth_bp = Blueprint("oauth", __name__, url_prefix="/auth")


@oauth_bp.route("/google/login")
def google_login():
    if not current_app.config.get("GOOGLE_CLIENT_ID"):
        return render_template("login.html", error="Google OAuth is not configured in .env."), 400

    base_url = current_app.config.get("BASE_URL", "http://localhost:5000").rstrip("/")
    redirect_uri = f"{base_url}/auth/google/callback"
    nonce = secrets.token_urlsafe(16)
    session["google_nonce"] = nonce
    return oauth.google.authorize_redirect(redirect_uri, nonce=nonce)


@oauth_bp.route("/google/callback")
def google_callback():
    if not current_app.config.get("GOOGLE_CLIENT_ID"):
        return render_template("login.html", error="Google OAuth is not configured in .env."), 400

    try:
        token = oauth.google.authorize_access_token()
        nonce = session.pop("google_nonce", None)
        userinfo = oauth.google.parse_id_token(token, nonce=nonce)
    except Exception as exc:
        current_app.logger.error("Google OAuth token exchange failed: %s", exc)
        return render_template("login.html", error="Google authentication failed. Please try again."), 400

    email = userinfo.get("email", "").lower().strip()
    email_verified = bool(userinfo.get("email_verified"))
    full_name = userinfo.get("name") or email.split("@")[0]

    if not email or not email_verified:
        return render_template("login.html", error="Your Google email address is not verified by Google."), 400

    db = get_db()
    existing_user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    now = datetime.now(timezone.utc)

    if existing_user:
        # Never auto-link to an admin account without password confirmation
        if existing_user["role"] == "admin" and existing_user["auth_provider"] != "google":
            return render_template(
                "login.html",
                error="Admin accounts cannot be linked via Google OAuth automatically. Please sign in with your password."
            ), 403

        # Update last login and ensure verified flag is true
        db.execute(
            "UPDATE users SET last_login=?, email_verified=true, failed_login_count=0, locked_until=NULL WHERE id=?",
            (now, existing_user["id"])
        )
        write_audit_log(db, "oauth_login", source="web", details=f"google:{email}", username=existing_user["username"])
        db.commit()
        user_row = db.execute("SELECT * FROM users WHERE id=?", (existing_user["id"],)).fetchone()
        login_user(User(user_row))
        return redirect("/")
    else:
        # Create a new viewer account
        base_username = email.split("@")[0][:24]
        username = base_username
        c = 1
        while db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone():
            username = f"{base_username}_{c}"
            c += 1

        db.execute(
            """INSERT INTO users
               (username, password_hash, role, active, email, email_verified, full_name, auth_provider, created_at, last_login, session_version)
               VALUES (?, '', 'viewer', true, ?, true, ?, 'google', ?, ?, 1)""",
            (username, email, full_name, now, now)
        )
        write_audit_log(db, "oauth_register", old_value=None, new_value="viewer",
                        source="web", details=f"google:{email}", username=username)
        db.commit()
        new_row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        login_user(User(new_row))
        return redirect("/")


@oauth_bp.route("/apple/login")
def apple_login():
    # Apple Sign-In is deferred and feature-flagged off by default
    if not current_app.config.get("ENABLE_APPLE_AUTH"):
        return render_template("login.html", error="Sign in with Apple is currently deferred and disabled."), 501
    return render_template("login.html", error="Apple sign-in requires an Apple Developer account and verified HTTPS domain. It cannot run on localhost."), 501


@oauth_bp.route("/apple/callback", methods=["POST", "GET"])
def apple_callback():
    # Apple OAuth callback is disabled unless explicitly configured.
    if not current_app.config.get("ENABLE_APPLE_AUTH"):
        return "", 404
    return render_template("login.html", error="Apple sign-in is not configured."), 501
