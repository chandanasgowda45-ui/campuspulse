"""Gunicorn configuration for CampusPulse."""


def post_fork(server, worker):
    """Start background workers lazily after gunicorn forks the worker process."""
    try:
        if worker.__class__.__module__.endswith(".ggevent"):
            from gevent import monkey
            monkey.patch_all()
        from app import app, ensure_background_workers_started
        ensure_background_workers_started(app)
    except Exception as exc:
        server.log.warning("post_fork worker startup warning: %s", exc)
