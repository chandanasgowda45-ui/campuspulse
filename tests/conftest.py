import os
import pathlib
import sqlite3
import datetime
import pytest

# Register explicit sqlite3 adapters/converters early for all test executions
sqlite3.register_adapter(datetime.datetime, lambda d: d.isoformat(" "))
sqlite3.register_adapter(datetime.date, lambda d: d.isoformat())
sqlite3.register_converter("timestamp", lambda b: datetime.datetime.fromisoformat(b.decode()))
sqlite3.register_converter("datetime", lambda b: datetime.datetime.fromisoformat(b.decode()))
sqlite3.register_converter("date", lambda b: datetime.date.fromisoformat(b.decode()))


def pytest_configure(config):
    """Set test database path BEFORE any app module is imported."""
    test_db = pathlib.Path(__file__).resolve().parent.parent / "campuspulse-test.db"
    # Use a fixed side-car DB so tests never touch campuspulse.db
    os.environ["DATABASE_PATH"] = "campuspulse-test.db"
    os.environ["DATABASE_URL"] = f"sqlite:///{test_db.as_posix()}"
    os.environ["FLASK_DEBUG"] = "true"
    os.environ["TESTING"] = "true"
    os.environ["CAMERA_MODE"] = "simulated"
    os.environ.setdefault("ADMIN_USERNAME", "test-admin")
    os.environ.setdefault("ADMIN_PASSWORD", "test-admin-password")
    os.environ.setdefault("SESSION_SECRET", "test-only-session-secret")


@pytest.fixture(autouse=True)
def reset_rate_limiter_between_tests():
    from security.rate_limiting import limiter
    limiter.enabled = False
    limiter.reset()
    yield
    limiter.enabled = False
    limiter.reset()


def pytest_sessionfinish(session, exitstatus):
    """Remove the test DB after all tests finish."""
    test_db = pathlib.Path(__file__).resolve().parent.parent / "campuspulse-test.db"
    if test_db.exists():
        try:
            test_db.unlink()
        except Exception:
            pass
