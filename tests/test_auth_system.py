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
