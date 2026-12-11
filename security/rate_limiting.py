import logging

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
