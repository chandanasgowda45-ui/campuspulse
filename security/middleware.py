"""Security headers and guest read-only session middleware."""
import os
import secrets
import time
from typing import Optional
from flask import Flask, g, jsonify, redirect, request, session, url_for
from flask_login import current_user, logout_user

GUEST_ALLOWED_PAGES = frozenset({
    "/", "/control", "/twin", "/rooms", "/rooms-3d", "/welcome", "/about",
    "/about-data", "/privacy-limitations", "/audit-trail",
    "/analytics", "/ai-insights", "/esg", "/alerts", "/privacy", "/timetable",
    "/whatif", "/system-health", "/docs/integration", "/logout",
})

GUEST_ALLOWED_APIS = frozenset({
    "/api/health", "/api/rooms", "/api/state", "/api/summary",
    "/api/control/rooms", "/api/camera/status", "/api/camera/snapshot.jpg",
    "/api/alerts", "/api/insights/forecast", "/api/whatif",
    "/api/timetable/entries", "/api/timetable/comparison", "/api/pilot/summary",
    "/api/relay-gateway/status", "/api/privacy/status", "/api/settings",
    "/api/audit/public", "/api/ai", "/api/assistant/insights", "/api/history",
})


def register_security_middleware(app: Flask) -> None:
    """Attach security headers and guest session/read-only enforcement."""

    @app.before_request
    def set_csp_nonce():
        g.csp_nonce = secrets.token_urlsafe(16)

    @app.after_request
    def add_security_headers(response):
        if os.getenv("APP_ENV", "").lower() != "production":
            app.config["SESSION_COOKIE_DOMAIN"] = None
        nonce = getattr(g, "csp_nonce", "")
        script_sources = "'self' 'nonce-" + nonce + "' https://cdn.jsdelivr.net"
        if request.path == "/camera-browser" and os.getenv("APP_ENV", "").lower() != "production":
            # TensorFlow.js uses eval for kernel dispatch; keep this exception page-scoped.
            script_sources += " 'unsafe-eval'"
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src " + script_sources + "; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "connect-src 'self' ws: wss:; frame-ancestors 'none'; report-uri /csp-report;",
        )
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if os.getenv("APP_ENV", "").lower() == "production":
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    @app.before_request
    def enforce_guest_session_and_readonly() -> Optional[object]:
        if (
            request.path in {"/healthz", "/csp-report", "/login", "/register", "/guest-login", "/favicon.ico"}
            or request.path.startswith("/static/")
            or request.path.startswith("/socket.io/")
        ):
            return None
        if os.getenv("APP_ENV", "").lower() == "production" and (
            request.path.startswith("/camera-test") or request.path.startswith("/camera-browser")
        ):
            return jsonify({"error": "Camera test disabled in production"}), 403
        if current_user.is_authenticated and getattr(current_user, "role", None) == "guest":
            exp = session.get("guest_expires_at")
            if exp and time.time() > float(exp):
                logout_user()
                session.clear()
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Demo session ended"}), 401
                return redirect(url_for("auth.login", msg="Demo session ended"))
            if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.path != "/logout":
                return jsonify({"error": "Read-only guest demo"}), 403
            if request.path.startswith("/api/"):
                if request.path not in GUEST_ALLOWED_APIS:
                    return jsonify({"error": "Forbidden for guest"}), 403
            elif request.path not in GUEST_ALLOWED_PAGES:
                return jsonify({"error": "Forbidden for guest"}), 403
        return None
