import logging

from flask import jsonify, request, render_template
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address


logger = logging.getLogger("campuspulse.rate_limit")

limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[],
    headers_enabled=True,
)


def init_limiter(app):
    redis_url = app.config.get("REDIS_URL") or app.config.get("RATELIMIT_STORAGE_URL")
    if redis_url:
        storage_uri = redis_url
    else:
        storage_uri = "memory://"
        logger.warning("REDIS_URL is not set; using in-memory Flask-Limiter storage")
    app.config.setdefault("RATELIMIT_STORAGE_URI", storage_uri)
    limiter.init_app(app)

    @app.errorhandler(429)
    def rate_limit_response(error):
        retry_after = getattr(error, "retry_after", None)
        if retry_after is None:
            retry_after = 60
        message = "Too many requests. Please wait before trying again."
        if request.accept_mimetypes.best == "application/json" or request.is_json:
            response = jsonify({"error": "rate_limited", "message": message}), 429
        else:
            response = render_template("429.html", message=message), 429
        response_body, status = response
        return response_body, status, {"Retry-After": str(retry_after)}
