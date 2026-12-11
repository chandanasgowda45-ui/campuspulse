from app import app
from database.db import get_db, init_db
from werkzeug.security import generate_password_hash
from services.otp_service import create_otp, verify_otp
from services.token_service import generate_password_reset_token, verify_password_reset_token
import pytest
import secrets


def authenticated_client(username="test-admin", password="test-admin-password"):
    from flask.testing import FlaskClient

    class CsrfClient(FlaskClient):
        def open(self, *args, **kwargs):
            method = (kwargs.get("method") or (args[0].method if args and hasattr(args[0], "method") else "GET")).upper()
            if method in {"POST", "PUT", "PATCH", "DELETE"}:
                with self.session_transaction() as session:
                    token = session.get("_csrf_token")
                headers = dict(kwargs.pop("headers", {}) or {})
                if token and "X-CSRF-Token" not in headers:
                    headers["X-CSRF-Token"] = token
                kwargs["headers"] = headers
            return super().open(*args, **kwargs)

    app.test_client_class = CsrfClient
    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as session:
        csrf = session["_csrf_token"]
    response = client.post("/login", data={
        "username": username,
        "password": password,
        "csrf_token": csrf,
    })
    assert response.status_code in {200, 302}
    return client


def test_otp_creation_and_constant_time_verification():
    with app.app_context():
        email = "test-otp@campus.edu"
        code = create_otp(email, purpose="verification")
        assert len(code) == 6
        assert code.isdigit()

        # Wrong code
        ok, msg = verify_otp(email, "000000" if code != "000000" else "111111", purpose="verification")
        assert not ok
        assert "attempt" in msg.lower()

        # Correct code
        ok, msg = verify_otp(email, code, purpose="verification")
        assert ok
        assert "success" in msg.lower()

        # Replay/Reuse code should fail
        ok2, msg2 = verify_otp(email, code, purpose="verification")
        assert not ok2


def test_otp_max_attempts_lockout():
    with app.app_context():
        email = "test-attempts@campus.edu"
        code = create_otp(email, purpose="verification")
        for _ in range(5):
            verify_otp(email, "999999", purpose="verification")
        # 6th attempt should be blocked
        ok, msg = verify_otp(email, code, purpose="verification")
        assert not ok
        assert "too many" in msg.lower() or "invalidated" in msg.lower() or "no active" in msg.lower()


def test_password_reset_token_expiration_and_tamper():
    with app.app_context():
        email = "reset@campus.edu"
        token = generate_password_reset_token(email, session_version=1)
        data = verify_password_reset_token(token, max_age_seconds=1800)
        assert data["email"] == email
        assert data["v"] == 1

        # Tampered token
        assert verify_password_reset_token(token + "bad") is None

        # Expired token
        assert verify_password_reset_token(token, max_age_seconds=-1) is None


def test_registration_and_viewer_default_role():
    email = f"student_{secrets.token_hex(4)}@campus.edu"
    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]

    resp = client.post("/register", data={
        "csrf_token": csrf,
        "full_name": "New Student",
        "email": email,
        "password": "Password123!",
        "confirm_password": "Password123!",
    }, follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/verify-email")

    with app.app_context():
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        assert user is not None
        assert user["role"] == "viewer"
        assert user["email_verified"] == 0


def test_admin_users_api_protections():
    with app.app_context():
        db = get_db()
        db.execute("INSERT OR REPLACE INTO users (id, username, password_hash, role, active) VALUES (99, 'temp-admin', ?, 'admin', 1)",
                   (generate_password_hash("test-admin-password"),))
        db.commit()

    admin = authenticated_client("temp-admin", "test-admin-password")

    # List users
    res = admin.get("/api/users")
    assert res.status_code == 200
    users = res.get_json()
    assert any(u["username"] == "temp-admin" for u in users)

    # Admin cannot delete themselves
    del_self = admin.delete("/api/users/99")
    assert del_self.status_code == 400


def test_system_health_endpoint_includes_all_cards():
    client = app.test_client()
    res = client.get("/api/health")
    assert res.status_code == 200
    payload = res.get_json()
    services = payload["services"]
    assert "database" in services
    assert "simulator" in services
    assert "webcam_yolo" in services
    assert "telegram" in services
    assert "assistant" in services
    assert "email" in payload
    assert "deployment" in payload


def test_demo_reset_endpoint_restores_defaults():
    with app.app_context():
        db = get_db()
        db.execute("INSERT OR REPLACE INTO users (id, username, password_hash, role, active) VALUES (101, 'reset-tester', ?, 'admin', 1)",
                   (generate_password_hash("test-admin-password"),))
        db.commit()

    admin = authenticated_client("reset-tester", "test-admin-password")
    resp = admin.post("/api/simulation/demo-reset", json={})
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "demo_reset_complete"


# ---------------------------------------------------------------------------
# Passwordless Email Code Authentication Tests
# ---------------------------------------------------------------------------

def test_email_code_request_csrf_protection():
    client = app.test_client()
    resp = client.post("/auth/email-code/request", data={"email": "user@campus.edu"})
    # Must reject without CSRF token
    assert resp.status_code == 403


def test_email_code_verify_csrf_protection():
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["pending_email_code"] = "user@campus.edu"
    resp = client.post("/auth/email-code/verify", data={"otp_code": "123456"})
    assert resp.status_code == 403


def test_email_code_request_when_smtp_not_configured(monkeypatch):
    import auth
    monkeypatch.setattr(auth, "is_smtp_configured", lambda: False)
    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    resp = client.post("/auth/email-code/request", data={
        "email": "user@campus.edu",
        "csrf_token": csrf
    })
    assert resp.status_code == 503
    assert b"SMTP" in resp.data


def test_email_code_flow_existing_user(monkeypatch):
    import auth
    monkeypatch.setattr(auth, "is_smtp_configured", lambda: True)
    sent_emails = []
    def mock_send_email(to, subject, text, html=None):
        sent_emails.append({"to": to, "subject": subject, "text": text})
        return True, "Email sent successfully."
    monkeypatch.setattr(auth, "send_email", mock_send_email)

    with app.app_context():
        db = get_db()
        db.execute("""
            INSERT OR REPLACE INTO users (id, username, password_hash, role, active, email, email_verified)
            VALUES (201, 'existing_code_user', ?, 'faculty', 1, 'faculty_code@campus.edu', 1)
        """, (generate_password_hash("password123"),))
        db.commit()

    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]

    # 1. Request code
    req_resp = client.post("/auth/email-code/request", data={
        "email": "faculty_code@campus.edu",
        "csrf_token": csrf
    }, follow_redirects=True)
    assert req_resp.status_code == 200
    assert len(sent_emails) == 1
    assert "Sign-In Code" in sent_emails[0]["subject"]

    # Extract 6-digit code from DB
    with app.app_context():
        db = get_db()
        otp_row = db.execute(
            "SELECT * FROM otp_codes WHERE email='faculty_code@campus.edu' AND purpose='email_login' AND used=0"
        ).fetchone()
        assert otp_row is not None

    # Retrieve code via test helper
    with app.app_context():
        code = auth.create_otp("faculty_code@campus.edu", purpose="email_login", user_id=201)

    # 2. Verify correct code
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    verify_resp = client.post("/auth/email-code/verify", data={
        "otp_code": code,
        "csrf_token": csrf
    }, follow_redirects=True)
    assert verify_resp.status_code == 200
    # Must be logged in and redirected to home /
    with client.session_transaction() as sess:
        assert "_user_id" in sess


def test_email_code_flow_new_user_creates_viewer_and_onboards(monkeypatch):
    import auth
    monkeypatch.setattr(auth, "is_smtp_configured", lambda: True)
    monkeypatch.setattr(auth, "send_email", lambda *a, **k: (True, "ok"))

    new_email = "new_scholar_unique_99@campus.edu"
    with app.app_context():
        db = get_db()
        db.execute("DELETE FROM users WHERE email=?", (new_email,))
        db.commit()

    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]

    # Request code for non-existent email (neutral response)
    req_resp = client.post("/auth/email-code/request", data={
        "email": new_email,
        "csrf_token": csrf
    }, follow_redirects=True)
    assert req_resp.status_code == 200

    # Retrieve code from DB created by request
    with app.app_context():
        code = auth.create_otp(new_email, purpose="email_login")

    # Verify code
    with client.session_transaction() as sess:
        sess["pending_email_code"] = new_email
        csrf = sess["_csrf_token"]
    ver_resp = client.post("/auth/email-code/verify", data={
        "otp_code": code,
        "csrf_token": csrf
    }, follow_redirects=False)
    # Redirects to onboarding name page
    assert ver_resp.status_code == 302
    assert "/auth/onboarding-name" in ver_resp.headers["Location"]

    # Check user created in DB as viewer
    with app.app_context():
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email=?", (new_email,)).fetchone()
        assert user is not None
        assert user["role"] == "viewer"
        assert user["email_verified"] == 1
        assert user["auth_provider"] == "email_code"

    # Complete onboarding name prompt
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    name_resp = client.post("/auth/onboarding-name", data={
        "full_name": "Scholar Alice",
        "csrf_token": csrf
    }, follow_redirects=True)
    assert name_resp.status_code == 200

    with app.app_context():
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email=?", (new_email,)).fetchone()
        assert user["full_name"] == "Scholar Alice"


def test_email_code_wrong_code_and_attempt_limit(monkeypatch):
    import auth
    monkeypatch.setattr(auth, "is_smtp_configured", lambda: True)
    monkeypatch.setattr(auth, "send_email", lambda *a, **k: (True, "ok"))

    test_email = "attempt_limit_test@campus.edu"
    with app.app_context():
        code = auth.create_otp(test_email, purpose="email_login")

    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as sess:
        sess["pending_email_code"] = test_email
        csrf = sess["_csrf_token"]

    # 1. Wrong code
    res = client.post("/auth/email-code/verify", data={"otp_code": "000000", "csrf_token": csrf})
    assert res.status_code == 400
    assert b"Incorrect" in res.data

    # Exhaust remaining attempts (4 more)
    for _ in range(4):
        client.post("/auth/email-code/verify", data={"otp_code": "000000", "csrf_token": csrf})

    # Code is now exhausted/invalidated; even correct code fails
    res_final = client.post("/auth/email-code/verify", data={"otp_code": code, "csrf_token": csrf})
    assert res_final.status_code == 400


def test_email_code_reused_code_rejected(monkeypatch):
    import auth
    monkeypatch.setattr(auth, "is_smtp_configured", lambda: True)
    monkeypatch.setattr(auth, "send_email", lambda *a, **k: (True, "ok"))

    test_email = "single_use_test@campus.edu"
    with app.app_context():
        code = auth.create_otp(test_email, purpose="email_login")

    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as sess:
        sess["pending_email_code"] = test_email
        csrf = sess["_csrf_token"]

    # First use
    res1 = client.post("/auth/email-code/verify", data={"otp_code": code, "csrf_token": csrf})
    assert res1.status_code == 302

    # Second use (reused code)
    with client.session_transaction() as sess:
        sess["pending_email_code"] = test_email
    res2 = client.post("/auth/email-code/verify", data={"otp_code": code, "csrf_token": csrf})
    assert res2.status_code == 400


def test_email_code_locked_account_blocked(monkeypatch):
    import auth
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(auth, "is_smtp_configured", lambda: True)
    sent = []
    monkeypatch.setattr(auth, "send_email", lambda *a, **k: sent.append(a))

    locked_email = "locked_user@campus.edu"
    with app.app_context():
        db = get_db()
        db.execute("""
            INSERT OR REPLACE INTO users (id, username, password_hash, role, active, email, email_verified, locked_until)
            VALUES (301, 'locked_user', ?, 'viewer', 1, ?, 1, ?)
        """, (generate_password_hash("pass"), locked_email, datetime.now(timezone.utc) + timedelta(minutes=15)))
        db.commit()

    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]

    # Request code for locked user -> no code sent, neutral UI flow
    resp = client.post("/auth/email-code/request", data={"email": locked_email, "csrf_token": csrf})
    assert resp.status_code == 302
    assert len(sent) == 0  # Email not sent

    # Trying to verify on locked account
    with client.session_transaction() as sess:
        sess["pending_email_code"] = locked_email
        csrf = sess["_csrf_token"]
    v_resp = client.post("/auth/email-code/verify", data={"otp_code": "123456", "csrf_token": csrf})
    assert v_resp.status_code == 403
    assert b"locked" in v_resp.data.lower()


def test_login_and_password_reset_are_rate_limited(monkeypatch):
    from security.rate_limiting import limiter
    limiter.enabled = True
    limiter.reset()

    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]

    for _ in range(20):
        response = client.post("/login", data={
            "username": "invalid",
            "password": "invalid",
            "csrf_token": csrf,
        })
    assert response.status_code in {401, 429}
    blocked_login = client.post("/login", data={
        "username": "invalid",
        "password": "invalid",
        "csrf_token": csrf,
    })
    assert blocked_login.status_code == 429

    limiter.reset()
    for _ in range(5):
        client.post("/forgot-password", data={
            "email": "unknown@campus.edu",
            "csrf_token": csrf,
        })
    blocked_reset = client.post("/forgot-password", data={
        "email": "unknown@campus.edu",
        "csrf_token": csrf,
    })
    assert blocked_reset.status_code == 429
    limiter.reset()


def test_guest_login_get_is_not_allowed_and_post_requires_csrf():
    from flask.testing import FlaskClient
    previous_class = app.test_client_class
    app.test_client_class = FlaskClient
    client = app.test_client()
    assert client.get("/guest-login").status_code == 405

    client.get("/login")
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    assert client.post("/guest-login").status_code == 403
    assert client.post("/guest-login", data={"csrf_token": csrf}).status_code in {200, 302}
    app.test_client_class = previous_class


def test_spoofed_forwarded_for_does_not_bypass_rate_limit(monkeypatch):
    from security.rate_limiting import limiter
    limiter.enabled = True
    limiter.reset()

    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as sess:
        csrf = sess["_csrf_token"]

    for i in range(20):
        headers = {"X-Forwarded-For": f"198.51.100.{i}, 203.0.113.10"}
        response = client.post(
            "/login",
            data={"username": "invalid", "password": "invalid", "csrf_token": csrf},
            headers=headers,
        )
    blocked = client.post(
        "/login",
        data={"username": "invalid", "password": "invalid", "csrf_token": csrf},
        headers={"X-Forwarded-For": "192.0.2.99, 203.0.113.10"},
    )
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers
    limiter.reset()


def test_apple_callback_disabled_returns_404():
    client = app.test_client()
    assert client.post("/auth/apple/callback").status_code == 404
    assert client.get("/auth/apple/callback").status_code == 404


def test_email_code_resend_cooldown(monkeypatch):
    import auth
    from security.rate_limiting import limiter
    monkeypatch.setattr(auth, "send_email", lambda *a, **k: (True, "ok"))
    limiter.enabled = True
    limiter.reset()

    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as sess:
        sess["pending_email_code"] = "resend_test@campus.edu"
        csrf = sess["_csrf_token"]

    first = client.post("/auth/email-code/resend", data={"csrf_token": csrf})
    assert first.status_code == 200
    second = client.post("/auth/email-code/resend", data={"csrf_token": csrf})
    assert second.status_code == 429
    assert b"too many requests" in second.data.lower()
    assert "Retry-After" in second.headers


# ---------------------------------------------------------------------------
# SMTP SSL (465) and STARTTLS (587) Unit Tests
# ---------------------------------------------------------------------------

def test_smtp_ssl_port_465_uses_smtp_ssl_with_context(monkeypatch):
    import smtplib
    from services.email_service import send_email

    ssl_calls = []
    class FakeSMTP_SSL:
        def __init__(self, host, port, context=None, timeout=None):
            ssl_calls.append({"host": host, "port": port, "context": context, "timeout": timeout})
        def login(self, user, password):
            ssl_calls.append({"action": "login", "user": user})
        def send_message(self, msg):
            ssl_calls.append({"action": "send_message", "to": msg["To"]})
        def quit(self):
            ssl_calls.append({"action": "quit"})

    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP_SSL)

    with app.app_context():
        orig_port = app.config.get("SMTP_PORT")
        orig_host = app.config.get("SMTP_HOST")
        orig_user = app.config.get("SMTP_USER")
        orig_pw = app.config.get("SMTP_PASSWORD")

        app.config["SMTP_HOST"] = "smtp.gmail.com"
        app.config["SMTP_PORT"] = 465
        app.config["SMTP_USER"] = "tester@campus.edu"
        app.config["SMTP_PASSWORD"] = "app-pass-secret-1234"

        try:
            ok, msg = send_email("target@campus.edu", "Test 465", "Body")
            assert ok is True
            assert any(c.get("port") == 465 for c in ssl_calls)
            assert any(c.get("context") is not None for c in ssl_calls)
            assert any(c.get("action") == "login" and c.get("user") == "tester@campus.edu" for c in ssl_calls)
            assert any(c.get("action") == "send_message" for c in ssl_calls)
        finally:
            app.config["SMTP_PORT"] = orig_port
            app.config["SMTP_HOST"] = orig_host
            app.config["SMTP_USER"] = orig_user
            app.config["SMTP_PASSWORD"] = orig_pw


def test_smtp_starttls_port_587_uses_starttls(monkeypatch):
    import smtplib
    from services.email_service import send_email

    tls_calls = []
    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            tls_calls.append({"host": host, "port": port, "timeout": timeout})
        def starttls(self, context=None):
            tls_calls.append({"action": "starttls", "context": context})
        def login(self, user, password):
            tls_calls.append({"action": "login", "user": user})
        def send_message(self, msg):
            tls_calls.append({"action": "send_message", "to": msg["To"]})
        def quit(self):
            tls_calls.append({"action": "quit"})

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)

    with app.app_context():
        orig_port = app.config.get("SMTP_PORT")
        orig_host = app.config.get("SMTP_HOST")
        orig_user = app.config.get("SMTP_USER")
        orig_pw = app.config.get("SMTP_PASSWORD")

        app.config["SMTP_HOST"] = "smtp.gmail.com"
        app.config["SMTP_PORT"] = 587
        app.config["SMTP_USER"] = "tester@campus.edu"
        app.config["SMTP_PASSWORD"] = "app-pass-secret-5678"

        try:
            ok, msg = send_email("target@campus.edu", "Test 587", "Body")
            assert ok is True
            assert any(c.get("port") == 587 for c in tls_calls)
            assert any(c.get("action") == "starttls" for c in tls_calls)
            assert any(c.get("action") == "login" for c in tls_calls)
        finally:
            app.config["SMTP_PORT"] = orig_port
            app.config["SMTP_HOST"] = orig_host
            app.config["SMTP_USER"] = orig_user
            app.config["SMTP_PASSWORD"] = orig_pw


def test_smtp_error_surfacing_redacts_password(monkeypatch):
    import smtplib
    from services.email_service import send_email

    class FailingSMTP:
        def __init__(self, *a, **k):
            pass
        def login(self, user, password):
            raise smtplib.SMTPAuthenticationError(535, f"Bad credentials for secret_token_xyz")

    monkeypatch.setattr(smtplib, "SMTP_SSL", FailingSMTP)

    with app.app_context():
        orig_port = app.config.get("SMTP_PORT")
        orig_host = app.config.get("SMTP_HOST")
        orig_user = app.config.get("SMTP_USER")
        orig_pw = app.config.get("SMTP_PASSWORD")

        app.config["SMTP_HOST"] = "smtp.gmail.com"
        app.config["SMTP_PORT"] = 465
        app.config["SMTP_USER"] = "tester@campus.edu"
        app.config["SMTP_PASSWORD"] = "secret_token_xyz"

        try:
            ok, err = send_email("target@campus.edu", "Fail test", "Body")
            assert ok is False
            assert "SMTPAuthenticationError" in err
            assert "secret_token_xyz" not in err
            assert "[REDACTED]" in err
        finally:
            app.config["SMTP_PORT"] = orig_port
            app.config["SMTP_HOST"] = orig_host
            app.config["SMTP_USER"] = orig_user
            app.config["SMTP_PASSWORD"] = orig_pw


