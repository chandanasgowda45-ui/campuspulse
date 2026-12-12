import hashlib
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import (
    LoginManager,
    UserMixin,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from werkzeug.security import check_password_hash, generate_password_hash

from database.db import get_db, write_audit_log
from services.email_service import is_smtp_configured, render_otp_email, send_email
from services.otp_service import create_otp, verify_otp
from services.token_service import generate_password_reset_token, verify_password_reset_token
from security.rate_limiting import limiter

auth_bp = Blueprint("auth", __name__)
login_manager = LoginManager()


class User(UserMixin):
    def __init__(self, row):
        self.id = str(row["id"])
        self.username = row["username"]
        self.role = row["role"]
        self.active = bool(row["active"])
        self.email = row["email"] if "email" in row.keys() else None
        self.email_verified = bool(row["email_verified"]) if "email_verified" in row.keys() else False
        self.full_name = row["full_name"] if "full_name" in row.keys() else None
        self.auth_provider = row["auth_provider"] if "auth_provider" in row.keys() else "password"
        self.session_version = row["session_version"] if "session_version" in row.keys() else 1

    def get_id(self):
        return self.id

    @property
    def is_active(self):
        return self.active


@login_manager.user_loader
def load_user(user_id):
    row = get_db().execute(
        "SELECT * FROM users WHERE id=:id AND active=true",
        {"id": int(user_id)},
    ).fetchone()
    if not row:
        return None
    user = User(row)
    # Check session version if present in session cookie to support instant revocation
    if "session_version" in session and session["session_version"] != user.session_version:
        return None
    return user


@login_manager.unauthorized_handler
def unauthorized():
    if request.path.startswith("/api/"):
        return jsonify({"error": "Authentication required"}), 401
    return redirect(url_for("auth.login", next=request.full_path))


def require_role(*roles):
    def decorator(view):
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Authentication required"}), 401
                return redirect(url_for("auth.login", next=request.full_path))
            # On safe read-only GET requests, any authenticated user is permitted EXCEPT on strictly admin routes (/api/users)
            if request.method in {"GET", "HEAD", "OPTIONS"} and current_user.is_authenticated:
                if not request.path.startswith("/api/users"):
                    return view(*args, **kwargs)
            if current_user.role not in roles:
                return jsonify({"error": "Forbidden"}), 403
            return view(*args, **kwargs)
        wrapped.__name__ = view.__name__
        return wrapped
    return decorator



def csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def audit_username():
    return current_user.username if current_user.is_authenticated else None


def start_user_session(user_row, remember=False):
    csrf = session.get("_csrf_token")
    session.clear()
    if csrf:
        session["_csrf_token"] = csrf
    if not login_user(User(user_row), remember=remember):
        return False
    session["session_version"] = user_row["session_version"] if "session_version" in user_row.keys() else 1
    return True


def safe_next_url(target):
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return "/"
    parsed = urlsplit(target)
    if parsed.scheme or parsed.netloc:
        return "/"
    return target


@auth_bp.app_context_processor
def inject_auth():
    return {
        "csrf_token": csrf_token,
        "current_user": current_user,
        "google_enabled": bool(current_app.config.get("GOOGLE_CLIENT_ID")),
        "apple_enabled": bool(current_app.config.get("ENABLE_APPLE_AUTH")),
        "smtp_enabled": is_smtp_configured(),
    }


@auth_bp.before_app_request
def configure_auth_runtime():
    is_production = os.getenv("APP_ENV", "").strip().lower() == "production"
    current_app.config["SESSION_COOKIE_SECURE"] = is_production
    current_app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    current_app.config["SESSION_COOKIE_HTTPONLY"] = True
    if not is_production:
        current_app.config.pop("SESSION_COOKIE_DOMAIN", None)

    password = os.getenv("ADMIN_PASSWORD")
    if not password or current_app.extensions.get("campuspulse_admin_password_synced"):
        return
    username = os.getenv("ADMIN_USERNAME", "admin").strip()
    db = get_db()
    admin = db.execute("SELECT id, password_hash FROM users WHERE username=? AND role='admin'", (username,)).fetchone()
    if admin is None:
        return
    if not check_password_hash(admin["password_hash"], password):
        db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(password), admin["id"]))
        db.commit()
    current_app.extensions["campuspulse_admin_password_synced"] = True


@auth_bp.route("/guest-login", methods=["POST"])
@limiter.limit("10 per minute", methods=["POST"])
def guest_login():
    """Sign in an anonymous visitor with read-only guest demo privileges."""
    supplied = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if not supplied or supplied != session.get("_csrf_token"):
        return jsonify({"error": "Invalid CSRF token"}), 403
    db = get_db()
    row = db.execute("SELECT * FROM users WHERE username='guest' AND active=true").fetchone()
    if not row:
        db.execute("""INSERT INTO users (username, password_hash, role, active)
                      VALUES ('guest', ?, 'guest', true)""",
                   (generate_password_hash("guest-demo-mode"),))
        db.commit()
        row = db.execute("SELECT * FROM users WHERE username='guest' AND active=true").fetchone()

    if not start_user_session(row, remember=False):
        return render_template("login.html", error="Unable to start a guest session."), 403
    import time as _t
    session["guest_expires_at"] = _t.time() + 1800
    session.permanent = True
    write_audit_log(db, "guest_login", old_value=None, new_value="guest",
                    source="web", details="visitor continue-as-guest", username="guest")
    db.commit()
    return redirect("/")


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("20 per minute", methods=["POST"])
def login():
    if request.method == "GET":
        csrf_token()
        if current_user.is_authenticated:
            return redirect("/")
        tab = request.args.get("tab", "signin")
        return render_template("login.html", active_tab=tab)

    payload = request.form
    token = payload.get("csrf_token")
    if token != session.get("_csrf_token"):
        return render_template("login.html", error="Invalid CSRF token"), 403

    identifier = payload.get("username", "").strip()
    password = payload.get("password", "")
    remember = bool(payload.get("remember"))

    db = get_db()
    # Find user by username or email
    row = db.execute(
        """SELECT * FROM users
           WHERE (username=:ident OR lower(trim(email))=:email_ident) AND active=true""",
        {"ident": identifier, "email_ident": identifier.lower()},
    ).fetchone()

    now = datetime.now(timezone.utc)

    if row is not None:
        # Check lockout
        locked_until = row["locked_until"]
        if locked_until:
            if isinstance(locked_until, str):
                locked_until = datetime.fromisoformat(locked_until)
            if locked_until.tzinfo is None:
                locked_until = locked_until.replace(tzinfo=timezone.utc)
            if now < locked_until:
                diff_min = int((locked_until - now).total_seconds() / 60) + 1
                return render_template(
                    "login.html",
                    error=f"Account temporarily locked due to multiple failed attempts. Try again in {diff_min} minute(s)."
                ), 403

        # Check password
        if check_password_hash(row["password_hash"], password):
            # Reset failed attempts, update last login
            db.execute(
                "UPDATE users SET failed_login_count=0, locked_until=NULL, last_login=? WHERE id=?",
                (now, row["id"])
            )
            write_audit_log(db, "login", old_value=None, new_value=row["username"],
                            source="web", details="successful password login", username=row["username"])
            db.commit()

            if not start_user_session(row, remember=remember):
                return render_template("login.html", error="Invalid username/email or password"), 401
            next_url = safe_next_url(request.args.get("next"))
            return redirect(next_url)
        else:
            # Increment failed attempts
            failed = (row["failed_login_count"] or 0) + 1
            locked_time = None
            if failed >= 5:
                locked_time = now + timedelta(minutes=15)
                write_audit_log(db, "account_locked", old_value=str(failed), new_value="locked_15min",
                                source="web", details=f"lockout for user {row['username']}", username=row["username"])
            db.execute(
                "UPDATE users SET failed_login_count=?, locked_until=? WHERE id=?",
                (failed, locked_time, row["id"])
            )
            write_audit_log(db, "login_failed", old_value=None, new_value=row["username"],
                            source="web", details=f"bad password attempt {failed}/5", username=row["username"])
            db.commit()

            if failed >= 5:
                return render_template(
                    "login.html",
                    error="Account locked due to 5 failed attempts. Please try again in 15 minutes."
                ), 403
            return render_template("login.html", error="Invalid username/email or password"), 401

    return render_template("login.html", error="Invalid username/email or password"), 401


@auth_bp.route("/register", methods=["POST"])
def register():
    token = request.form.get("csrf_token")
    if token != session.get("_csrf_token"):
        return render_template("login.html", active_tab="signup", error="Invalid CSRF token"), 403

    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not full_name or not email or not password:
        return render_template("login.html", active_tab="signup", error="All fields are required."), 400
    if not re.match(r"[^@]+@[^@]+\.[^@]+", email):
        return render_template("login.html", active_tab="signup", error="Please enter a valid email address."), 400
    ok_pw, err_pw = validate_password_policy(password)
    if not ok_pw:
        return render_template("login.html", active_tab="signup", error=err_pw), 400
    if password != confirm_password:
        return render_template("login.html", active_tab="signup", error="Passwords do not match."), 400

    db = get_db()
    existing = db.execute(
        "SELECT id FROM users WHERE lower(trim(email))=? OR lower(trim(username))=?",
        (email, email),
    ).fetchone()
    if existing:
        return render_template(
            "login.html",
            active_tab="signup",
            error="An account with this email already exists. Sign in or reset your password.",
        ), 409

    now = datetime.now(timezone.utc)
    # Generate unique username from email
    base_user = email.split("@")[0][:24]
    username = base_user
    counter = 1
    while db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone():
        username = f"{base_user}_{counter}"
        counter += 1

    db.execute(
        """INSERT INTO users
           (username, password_hash, role, active, email, email_verified, full_name, auth_provider, created_at, session_version)
           VALUES (?, ?, 'viewer', true, ?, false, ?, 'password', ?, 1)""",
        (username, generate_password_hash(password), email, full_name, now)
    )
    user_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    write_audit_log(db, "user_registered", old_value=None, new_value="viewer",
                    source="web", details=f"registered {email}", username=username)
    db.commit()

    row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if not start_user_session(row):
        return render_template("login.html", active_tab="signup", error="Unable to start your account session."), 403
    return redirect("/")


@auth_bp.route("/verify-email", methods=["GET", "POST"])
def verify_email_page():
    email = session.get("pending_verification_email")
    if not email:
        return redirect(url_for("auth.login"))

    if request.method == "GET":
        csrf_token()
        return render_template("verify_email.html", email=email)

    token = request.form.get("csrf_token")
    if token != session.get("_csrf_token"):
        return render_template("verify_email.html", email=email, error="Invalid CSRF token"), 403

    code = re.sub(r"\D", "", request.form.get("otp_code", ""))
    if not code:
        # Check if individual digits were sent
        digits = [request.form.get(f"digit_{i}", "") for i in range(1, 7)]
        code = re.sub(r"\D", "", "".join(digits))

    success, msg = verify_otp(email, code, purpose="verification")
    if not success:
        return render_template("verify_email.html", email=email, error="Wrong or expired code."), 400

    db = get_db()
    db.execute("UPDATE users SET email_verified=true WHERE lower(trim(email))=?", (email.lower().strip(),))
    row = db.execute("SELECT * FROM users WHERE lower(trim(email))=?", (email.lower().strip(),)).fetchone()
    if row is None:
        return render_template("verify_email.html", email=email, error="This account is no longer available."), 404
    write_audit_log(db, "email_verified", old_value="unverified", new_value="verified",
                    source="web", details=email, username=row["username"])
    db.commit()

    session.pop("pending_verification_email", None)
    if not start_user_session(row):
        return render_template("verify_email.html", email=email, error="Unable to start your account session."), 403
    return redirect("/")


@auth_bp.route("/resend-otp", methods=["POST"])
@limiter.limit("3 per minute", methods=["POST"])
def resend_otp():
    email = session.get("pending_verification_email") or request.form.get("email")
    if not email:
        return jsonify({"error": "No email specified"}), 400

    token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if token != session.get("_csrf_token"):
        return jsonify({"error": "Invalid CSRF token"}), 403

    db = get_db()
    row = db.execute("SELECT id FROM users WHERE lower(trim(email))=?", (email.lower().strip(),)).fetchone()
    code = create_otp(email, purpose="verification", user_id=row["id"] if row else None)
    text_c, html_c = render_otp_email(code, purpose_label="email verification")
    send_email(email, "Your CampusPulse verification code", text_c, html_c)

    return jsonify({"success": True, "message": "A new verification code has been sent."})


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def forgot_password():
    if request.method == "GET":
        csrf_token()
        return render_template("forgot_password.html")

    token = request.form.get("csrf_token")
    if token != session.get("_csrf_token"):
        return render_template("forgot_password.html", error="Invalid CSRF token"), 403

    email = request.form.get("email", "").strip().lower()
    # Always show neutral message to prevent user enumeration
    neutral_msg = "If an account matches that email, a password reset link and verification code have been sent."

    if email:
        db = get_db()
        row = db.execute("SELECT * FROM users WHERE lower(trim(email))=? AND active=true", (email,)).fetchone()
        if row:
            reset_token = generate_password_reset_token(email, row["session_version"] or 1)
            reset_url = url_for("auth.reset_password_page", token=reset_token, _external=True)
            otp_code = create_otp(email, purpose="password_reset", user_id=row["id"], expiry_minutes=30)
            text_body = (
                f"CampusPulse Password Reset\n\n"
                f"Use code {otp_code} or open this link to reset your password:\n{reset_url}\n\n"
                f"This link and code will expire in 30 minutes.\n"
            )
            html_body = f"""
            <div style="background:#08111e;color:#edf5f7;padding:32px;font-family:sans-serif;">
              <h2 style="color:#36d7bd;">CampusPulse Password Reset</h2>
              <p>Your one-time reset code is: <b style="font-size:24px;color:#36d7bd;">{otp_code}</b></p>
              <p>Or click the button below to set a new password:</p>
              <p><a href="{reset_url}" style="display:inline-block;padding:12px 24px;background:#36d7bd;color:#071916;text-decoration:none;border-radius:6px;font-weight:bold;">Reset Password</a></p>
              <p style="font-size:12px;color:#8fa0b5;">Expires in 30 minutes. If you did not request this, please ignore.</p>
            </div>
            """
            send_email(email, "Reset your CampusPulse password", text_body, html_body)
            write_audit_log(db, "password_reset_requested", source="web", details=email, username=row["username"])
            db.commit()

    return render_template("forgot_password.html", message=neutral_msg)


@auth_bp.route("/reset-password", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def reset_password_page():
    reset_token = request.args.get("token") or request.form.get("token")
    if not reset_token:
        return redirect(url_for("auth.forgot_password"))

    token_data = verify_password_reset_token(reset_token, max_age_seconds=1800)
    if not token_data:
        return render_template("reset_password.html", error="This password reset link is invalid or has expired.", token=None), 400

    email = token_data.get("email")
    db = get_db()
    row = db.execute("SELECT * FROM users WHERE lower(trim(email))=? AND active=true", (email.strip().lower(),)).fetchone()
    if not row or (row["session_version"] or 1) != token_data.get("v"):
        return render_template("reset_password.html", error="This password reset link has already been used.", token=None), 400

    if request.method == "GET":
        csrf_token()
        return render_template("reset_password.html", token=reset_token, email=email)

    csrf = request.form.get("csrf_token")
    if csrf != session.get("_csrf_token"):
        return render_template("reset_password.html", token=reset_token, email=email, error="Invalid CSRF token"), 403

    new_password = request.form.get("password", "")
    confirm_password = request.form.get("confirm_password", "")

    ok_pw, err_pw = validate_password_policy(new_password)
    if not ok_pw:
        return render_template("reset_password.html", token=reset_token, email=email, error=err_pw), 400
    if new_password != confirm_password:
        return render_template("reset_password.html", token=reset_token, email=email, error="Passwords do not match."), 400

    # Increment session version to revoke all previous active sessions
    new_version = (row["session_version"] or 1) + 1
    db.execute(
        "UPDATE users SET password_hash=?, session_version=?, failed_login_count=0, locked_until=NULL WHERE id=?",
        (generate_password_hash(new_password), new_version, row["id"])
    )
    write_audit_log(db, "password_reset_completed", old_value=None, new_value="password_updated",
                    source="web", details=f"session_version={new_version}", username=row["username"])
    db.commit()

    fresh_user = db.execute("SELECT * FROM users WHERE id=?", (row["id"],)).fetchone()
    if not start_user_session(fresh_user):
        return render_template("login.html", error="Password reset succeeded, but automatic sign-in failed. Please sign in."), 403
    return redirect("/")


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "GET":
        csrf_token()
        return render_template("profile.html", user=current_user)

    token = request.form.get("csrf_token")
    if token != session.get("_csrf_token"):
        return render_template("profile.html", user=current_user, error="Invalid CSRF token"), 403

    action = request.form.get("action")
    db = get_db()
    user_row = db.execute("SELECT * FROM users WHERE id=?", (int(current_user.id),)).fetchone()

    if action == "change_password":
        current_pw = request.form.get("current_password", "")
        new_pw = request.form.get("new_password", "")
        confirm_pw = request.form.get("confirm_password", "")

        if not check_password_hash(user_row["password_hash"], current_pw):
            return render_template("profile.html", user=current_user, error="Incorrect current password."), 400
        ok_pw, err_pw = validate_password_policy(new_pw)
        if not ok_pw:
            return render_template("profile.html", user=current_user, error=err_pw), 400
        if new_pw != confirm_pw:
            return render_template("profile.html", user=current_user, error="New passwords do not match."), 400

        new_version = (user_row["session_version"] or 1) + 1
        db.execute(
            "UPDATE users SET password_hash=?, session_version=? WHERE id=?",
            (generate_password_hash(new_pw), new_version, user_row["id"])
        )
        session["session_version"] = new_version
        write_audit_log(db, "password_changed", source="web", details="user changed password", username=current_user.username)
        db.commit()
        return render_template("profile.html", user=current_user, success="Password updated successfully.")

    elif action == "update_info":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        current_pw = request.form.get("confirm_pw_for_info", "")

        if user_row["password_hash"] and not check_password_hash(user_row["password_hash"], current_pw):
            return render_template("profile.html", user=current_user, error="Current password is required to update details."), 400

        email_changed = email and email != user_row["email"]
        if email_changed:
            if not re.match(r"[^@]+@[^@]+\.[^@]+", email):
                return render_template("profile.html", user=current_user, error="Invalid email address."), 400
            if db.execute("SELECT id FROM users WHERE lower(trim(email))=? AND id!=?", (email, user_row["id"])).fetchone():
                return render_template("profile.html", user=current_user, error="Email already in use."), 409

        db.execute(
            "UPDATE users SET full_name=?, email=?, email_verified=? WHERE id=?",
            (full_name, email, 0 if email_changed else user_row["email_verified"], user_row["id"])
        )
        write_audit_log(db, "profile_updated", source="web", details=f"email={email}", username=current_user.username)
        db.commit()

        if email_changed:
            code = create_otp(email, purpose="verification", user_id=user_row["id"])
            text_c, html_c = render_otp_email(code, purpose_label="email verification")
            send_email(email, "Verify your new email address", text_c, html_c)
            session["pending_verification_email"] = email
            return redirect(url_for("auth.verify_email_page"))

        return render_template("profile.html", user=current_user, success="Profile updated successfully.")

    return redirect(url_for("auth.profile"))


@auth_bp.route("/logout", methods=["POST"])
def logout():
    supplied = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if not supplied or supplied != session.get("_csrf_token"):
        return jsonify({"error": "Invalid CSRF token"}), 403
    username = audit_username()
    db = get_db()
    write_audit_log(db, "logout", source="web", details="user logout",
                    username=username)
    db.commit()
    logout_user()
    session.clear()
    return redirect("/login")


# --- Users Management (Admin Only) ---

@auth_bp.route("/users")
@login_required
@require_role("admin")
def users_page():
    csrf_token()
    db = get_db()
    users = db.execute("SELECT * FROM users ORDER BY id").fetchall()
    return render_template("users.html", users=users)


@auth_bp.route("/api/users", methods=["GET"])
@login_required
@require_role("admin")
def list_users():
    rows = get_db().execute(
        "SELECT id, username, email, full_name, role, active, auth_provider, email_verified, failed_login_count, locked_until, last_login, created_at FROM users ORDER BY id"
    ).fetchall()
    return jsonify([dict(row) for row in rows])


@auth_bp.route("/api/users", methods=["POST"])
@login_required
@require_role("admin")
def create_user():
    payload = request.get_json(silent=True) or {}
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    role = str(payload.get("role", "viewer")).lower()
    email = str(payload.get("email", "")).strip().lower() or None
    full_name = str(payload.get("full_name", "")).strip() or None

    ok_pw, err_pw = validate_password_policy(password)
    if not username or not ok_pw:
        return jsonify({"error": err_pw or "Username is required and password must be at least 10 characters"}), 400
    if role not in {"admin", "faculty", "viewer"}:
        return jsonify({"error": "role must be admin, faculty, or viewer"}), 400

    db = get_db()
    if db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone():
        return jsonify({"error": "Username already exists"}), 409
    if email and db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone():
        return jsonify({"error": "Email already exists"}), 409

    now = datetime.now(timezone.utc)
    db.execute(
        """INSERT INTO users
           (username, password_hash, role, active, email, full_name, email_verified, auth_provider, created_at, session_version)
           VALUES (?, ?, ?, true, ?, ?, true, 'password', ?, 1)""",
        (username, generate_password_hash(password), role, email, full_name, now),
    )
    write_audit_log(db, "user_created", old_value=None, new_value=role,
                    source="api", details=username, username=audit_username())
    db.commit()
    return jsonify({"username": username, "role": role}), 201


@auth_bp.route("/api/users/<int:user_id>", methods=["PUT"])
@login_required
@require_role("admin")
def update_user(user_id):
    payload = request.get_json(silent=True) or {}
    db = get_db()
    row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if row is None:
        return jsonify({"error": "user not found"}), 404

    target_username = row["username"]
    role = str(payload.get("role", row["role"])).lower()
    if role not in {"admin", "faculty", "viewer"}:
        return jsonify({"error": "role must be admin, faculty, or viewer"}), 400

    # Prevent demoting the last active admin
    if row["role"] == "admin" and role != "admin":
        admin_count = db.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=true").fetchone()[0]
        if admin_count <= 1:
            return jsonify({"error": "Cannot demote the last remaining active admin"}), 400

    # Prevent admin demoting themselves
    if str(user_id) == str(current_user.id) and role != "admin":
        return jsonify({"error": "Cannot demote your own admin account"}), 400

    active_val = payload.get("active")
    active = row["active"] if active_val is None else bool(active_val)

    # Prevent deactivating the last active admin
    if row["role"] == "admin" and not active:
        admin_count = db.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=true").fetchone()[0]
        if admin_count <= 1:
            return jsonify({"error": "Cannot deactivate the last remaining active admin"}), 400
        if str(user_id) == str(current_user.id):
            return jsonify({"error": "Cannot deactivate your own admin account"}), 400

    locked = payload.get("unlock")
    locked_clause = ", locked_until=NULL, failed_login_count=0" if locked else ""

    password = payload.get("password")
    if password is not None:
        ok_pw, err_pw = validate_password_policy(str(password))
        if not ok_pw:
            return jsonify({"error": err_pw}), 400

    if password:
        new_version = (row["session_version"] or 1) + 1
        db.execute(
            f"UPDATE users SET role=?, active=?, password_hash=?, session_version=?{locked_clause} WHERE id=?",
            (role, active, generate_password_hash(str(password)), new_version, user_id)
        )
    else:
        db.execute(
            f"UPDATE users SET role=?, active=?{locked_clause} WHERE id=?",
            (role, active, user_id)
        )

    write_audit_log(db, "user_updated", old_value=row["role"], new_value=role,
                    source="api", details=target_username, username=audit_username())
    db.commit()
    return jsonify({"id": user_id, "username": target_username, "role": role, "active": active})


@auth_bp.route("/api/users/<int:user_id>", methods=["DELETE"])
@login_required
@require_role("admin")
def delete_user(user_id):
    db = get_db()
    row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if row is None:
        return jsonify({"error": "user not found"}), 404

    if row["username"] == current_user.username or str(user_id) == str(current_user.id):
        return jsonify({"error": "Cannot delete the current user"}), 400

    if row["role"] == "admin":
        admin_count = db.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=true").fetchone()[0]
        if admin_count <= 1:
            return jsonify({"error": "Cannot delete the last remaining active admin"}), 400

    db.execute("UPDATE users SET active=false WHERE id=:id", {"id": user_id})
    write_audit_log(db, "user_deleted", old_value=row["role"], new_value="inactive",
                    source="api", details=row["username"], username=audit_username())
    db.commit()
    return jsonify({"status": "deleted", "id": user_id})


# ---------------------------------------------------------------------------
# Passwordless Sign-In Flow: Continue with Email
# ---------------------------------------------------------------------------

@auth_bp.route("/auth/email-code/request", methods=["POST"])
@limiter.limit("10 per minute", methods=["POST"])
def email_code_request():
    expected_csrf = session.get("_csrf_token")
    token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if not expected_csrf or token != expected_csrf:
        return render_template("login.html", error="Invalid CSRF token", active_tab="email_code"), 403

    if not is_smtp_configured():
        return render_template(
            "login.html",
            error="Email sign-in is unavailable because SMTP is not configured in .env.",
            active_tab="email_code"
        ), 503

    email = request.form.get("email", "").strip().lower()
    if not email or not re.match(r"[^@]+@[^@]+\.[^@]+", email):
        return render_template("login.html", error="Please enter a valid email address.", active_tab="email_code"), 400

    db = get_db()
    user_row = db.execute("SELECT * FROM users WHERE lower(trim(email))=?", (email,)).fetchone()

    # If user exists and is locked, check lockout
    now = datetime.now(timezone.utc)
    is_locked = False
    if user_row:
        locked_until = user_row["locked_until"]
        if locked_until:
            if isinstance(locked_until, str):
                locked_until = datetime.fromisoformat(locked_until)
            if locked_until.tzinfo is None:
                locked_until = locked_until.replace(tzinfo=timezone.utc)
            if now < locked_until:
                is_locked = True
                write_audit_log(
                    db, "email_code_requested_blocked",
                    old_value=None, new_value=email,
                    source="web", details="account is currently locked",
                    username=user_row["username"]
                )
                db.commit()

    # If not locked, generate OTP code and send email
    if not is_locked:
        user_id = user_row["id"] if user_row else None
        code = create_otp(email, purpose="email_login", user_id=user_id, expiry_minutes=10)
        text_c, html_c = render_otp_email(code, purpose_label="sign-in")
        success, send_err = send_email(email, "Your CampusPulse Sign-In Code", text_c, html_c)
        if not success:
            write_audit_log(
                db, "email_code_send_failed",
                old_value=None, new_value=email,
                source="web", details=f"smtp error: {send_err}",
                username=user_row["username"] if user_row else None
            )
            db.commit()
            return render_template(
                "login.html",
                error=f"Failed to deliver email: {send_err}. Please verify SMTP settings.",
                active_tab="email_code"
            ), 502

        write_audit_log(
            db, "email_code_requested",
            old_value=None, new_value=email,
            source="web", details="login code sent",
            username=user_row["username"] if user_row else None
        )
        db.commit()

    # Always set session and redirect to verify screen with neutral message
    session["pending_email_code"] = email
    return redirect(url_for("auth.email_code_verify_page"))


@auth_bp.route("/auth/email-code/verify", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def email_code_verify_page():
    email = session.get("pending_email_code")
    if not email:
        return redirect(url_for("auth.login"))

    if request.method == "GET":
        csrf_token()
        return render_template("verify_email_code.html", email=email)

    expected_csrf = session.get("_csrf_token")
    token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if not expected_csrf or token != expected_csrf:
        return render_template("verify_email_code.html", email=email, error="Invalid CSRF token"), 403

    code = re.sub(r"\D", "", request.form.get("otp_code", ""))
    if not code:
        digits = [request.form.get(f"digit_{i}", "") for i in range(1, 7)]
        code = re.sub(r"\D", "", "".join(digits))

    db = get_db()
    user_row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    now = datetime.now(timezone.utc)

    # Check if account is locked
    if user_row:
        locked_until = user_row["locked_until"]
        if locked_until:
            if isinstance(locked_until, str):
                locked_until = datetime.fromisoformat(locked_until)
            if locked_until.tzinfo is None:
                locked_until = locked_until.replace(tzinfo=timezone.utc)
            if now < locked_until:
                write_audit_log(
                    db, "email_code_verify_blocked",
                    old_value=None, new_value=email,
                    source="web", details="account is locked",
                    username=user_row["username"]
                )
                db.commit()
                return render_template(
                    "verify_email_code.html",
                    email=email,
                    error="Account locked due to failed attempts. Please try again later."
                ), 403

    # Verify code
    success, msg = verify_otp(email, code, purpose="email_login")
    if not success:
        # If user exists, track failed attempts
        if user_row:
            failed = (user_row["failed_login_count"] or 0) + 1
            locked_time = None
            if failed >= 5:
                locked_time = now + timedelta(minutes=15)
                write_audit_log(
                    db, "account_locked",
                    old_value=str(failed), new_value="locked_15min",
                    source="web", details=f"lockout for user {user_row['username']}",
                    username=user_row["username"]
                )
            db.execute("UPDATE users SET failed_login_count=?, locked_until=? WHERE id=?",
                       (failed, locked_time, user_row["id"]))
            write_audit_log(
                db, "email_code_verify_failed",
                old_value=None, new_value=email,
                source="web", details=f"attempt {failed}/5: {msg}",
                username=user_row["username"]
            )
            db.commit()
            if failed >= 5:
                return render_template(
                    "verify_email_code.html",
                    email=email,
                    error="Account locked due to 5 failed attempts. Please try again in 15 minutes."
                ), 403
        else:
            write_audit_log(
                db, "email_code_verify_failed",
                old_value=None, new_value=email,
                source="web", details=f"unknown user attempt: {msg}",
                username=None
            )
            db.commit()

        return render_template("verify_email_code.html", email=email, error="Wrong or expired code."), 400

    # Verification succeeded!
    session.pop("pending_email_code", None)

    if user_row:
        # Existing user: reset failures, mark email verified if not already
        db.execute("UPDATE users SET failed_login_count=0, locked_until=NULL, email_verified=true WHERE id=?",
                   (user_row["id"],))
        write_audit_log(
            db, "email_code_login_success",
            old_value=None, new_value=user_row["role"],
            source="web", details="signed in via email code",
            username=user_row["username"]
        )
        db.commit()
        # Refetch fresh user
        fresh_user = db.execute("SELECT * FROM users WHERE id=?", (user_row["id"],)).fetchone()
        if not start_user_session(fresh_user):
            return render_template("login.html", error="Unable to start your account session."), 403
        return redirect("/")
    else:
        # New user: create viewer account with email verified
        base_user = email.split("@")[0][:24]
        username = base_user
        counter = 1
        while db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone():
            username = f"{base_user}_{counter}"
            counter += 1

        random_pw = secrets.token_urlsafe(24)
        db.execute(
            """INSERT INTO users
               (username, password_hash, role, active, email, email_verified, full_name, auth_provider, created_at, session_version)
               VALUES (?, ?, 'viewer', true, ?, true, ?, 'email_code', ?, 1)""",
            (username, generate_password_hash(random_pw), email, base_user.capitalize(), now)
        )
        new_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        write_audit_log(
            db, "user_registered_email_code",
            old_value=None, new_value="viewer",
            source="web", details=f"registered {email} via email code",
            username=username
        )
        db.commit()

        fresh_user = db.execute("SELECT * FROM users WHERE id=?", (new_id,)).fetchone()
        if not start_user_session(fresh_user):
            return render_template("login.html", error="Unable to start your account session."), 403
        # Store onboarding flag in session to ask for their name once
        session["needs_name_onboarding"] = True
        return redirect(url_for("auth.onboarding_name_page"))


@auth_bp.route("/auth/onboarding-name", methods=["GET", "POST"])
@login_required
def onboarding_name_page():
    if not session.get("needs_name_onboarding"):
        return redirect("/")

    if request.method == "GET":
        csrf_token()
        return render_template("onboarding_name.html", user=current_user)

    token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if token != session.get("_csrf_token"):
        return render_template("onboarding_name.html", user=current_user, error="Invalid CSRF token"), 403

    full_name = request.form.get("full_name", "").strip()
    if full_name:
        db = get_db()
        db.execute("UPDATE users SET full_name=? WHERE id=?", (full_name, int(current_user.id)))
        write_audit_log(
            db, "profile_name_updated",
            old_value=current_user.full_name, new_value=full_name,
            source="web", details="onboarding name set",
            username=current_user.username
        )
        db.commit()

    session.pop("needs_name_onboarding", None)
    return redirect("/")


@auth_bp.route("/auth/email-code/resend", methods=["POST"])
@limiter.limit("1 per minute", methods=["POST"])
def email_code_resend():
    email = session.get("pending_email_code")
    if not email:
        return jsonify({"error": "No pending email code session"}), 400

    token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if token != session.get("_csrf_token"):
        return jsonify({"error": "Invalid CSRF token"}), 403

    db = get_db()
    user_row = db.execute("SELECT id, username FROM users WHERE lower(trim(email))=?", (email,)).fetchone()
    code = create_otp(email, purpose="email_login", user_id=user_row["id"] if user_row else None, expiry_minutes=10)
    text_c, html_c = render_otp_email(code, purpose_label="sign-in")
    success, send_err = send_email(email, "Your CampusPulse Sign-In Code", text_c, html_c)
    if not success:
        return jsonify({"error": f"Failed to send email: {send_err}"}), 502

    write_audit_log(
        db, "email_code_resent",
        old_value=None, new_value=email,
        source="web", details="login code resent",
        username=user_row["username"] if user_row else None
    )
    db.commit()

    return jsonify({"success": True, "message": "A fresh sign-in code has been sent."})


COMMON_PASSWORDS = frozenset({
    "password", "password123", "1234567890", "admin12345", "qwerty1234", "campuspulse", "letmein123"
})


def validate_password_policy(password: str):
    """Enforce min length 10 and block common passwords. Returns (ok, error_msg)."""
    if not password or len(password) < 10:
        return False, "Password must be at least 10 characters."
    if password.lower() in COMMON_PASSWORDS:
        return False, "Password is too common. Choose a stronger password."
    return True, None
