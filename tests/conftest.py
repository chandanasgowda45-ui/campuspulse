import os
import pathlib


def pytest_configure(config):
    """Set test database path BEFORE any app module is imported."""
    test_db = pathlib.Path(__file__).resolve().parent.parent / "campuspulse-test.db"
    # Use a fixed side-car DB so tests never touch campuspulse.db
    os.environ["DATABASE_PATH"] = "campuspulse-test.db"
    os.environ["DATABASE_URL"] = f"sqlite:///{test_db.as_posix()}"
    os.environ["FLASK_DEBUG"] = "true"
    os.environ["TESTING"] = "true"
    os.environ.setdefault("ADMIN_USERNAME", "test-admin")
    os.environ.setdefault("ADMIN_PASSWORD", "test-admin-password")
    os.environ.setdefault("SESSION_SECRET", "test-only-session-secret")


def pytest_sessionfinish(session, exitstatus):
    """Remove the test DB after all tests finish."""
    test_db = pathlib.Path(__file__).resolve().parent.parent / "campuspulse-test.db"
    if test_db.exists():
        try:
            test_db.unlink()
        except Exception:
            pass
