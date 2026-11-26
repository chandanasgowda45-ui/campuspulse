import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Config:
    SESSION_SECRET = os.getenv("SESSION_SECRET", "")
    SECRET_KEY = SESSION_SECRET
    FLASK_ENV = os.getenv("FLASK_ENV", "development").lower()
    DEBUG = FLASK_ENV == "development" and os.getenv("FLASK_DEBUG", "false").lower() in {"1", "true", "yes"}
    TESTING = os.getenv("TESTING", "false").lower() in {"1", "true", "yes"}
    ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "")
    ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
    DATABASE_PATH = BASE_DIR / os.getenv("DATABASE_PATH", "campuspulse.db")
    DATABASE_URL = os.getenv(
        "DATABASE_URL",
        f"sqlite:///{(BASE_DIR / os.getenv('DATABASE_PATH', 'campuspulse.db')).as_posix()}",
    )
    if DATABASE_URL.startswith("postgresql://"):
        DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)
    SMTP_HOST = os.getenv("SMTP_HOST", "")
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587")) if os.getenv("SMTP_PORT", "").isdigit() else 587
    SMTP_USER = os.getenv("SMTP_USER", "")
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
    SMTP_FROM = os.getenv("SMTP_FROM", "")
    SMTP_USE_TLS = os.getenv("SMTP_USE_TLS", "true").lower() in {"1", "true", "yes"}

    GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
    GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
    BASE_URL = os.getenv("BASE_URL", "http://localhost:5000")

    ENABLE_APPLE_AUTH = os.getenv("ENABLE_APPLE_AUTH", "false").lower() in {"1", "true", "yes"}
    APPLE_CLIENT_ID = os.getenv("APPLE_CLIENT_ID", "")
    APPLE_TEAM_ID = os.getenv("APPLE_TEAM_ID", "")
    APPLE_KEY_ID = os.getenv("APPLE_KEY_ID", "")
    APPLE_PRIVATE_KEY = os.getenv("APPLE_PRIVATE_KEY", "")

    TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
    OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
    OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "nvidia/nemotron-3-ultra-550b-a55b:free")
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    ENABLE_WEBCAM = os.getenv("ENABLE_WEBCAM", "true").lower() in {"1", "true", "yes"}
    SIMULATION_SPEED = int(os.getenv("SIMULATION_SPEED", "1"))
    DATA_FREQUENCY_SECONDS = int(os.getenv("DATA_FREQUENCY_SECONDS", "30"))
    CAMERA_MODE = os.getenv("CAMERA_MODE", "simulated").lower()
    WEBCAM_INDEX = int(os.getenv("WEBCAM_INDEX", "0"))
    LOG_FILE = BASE_DIR / "logs" / "campuspulse.log"
    MODE = os.getenv("CAMPUSPULSE_MODE", "DEMO").upper()
    DEMO_VACANCY_SEC = 20
    DEMO_WARN_SEC = 10
    DEMO_MIN_ON_SEC = 10
    DEMO_OVERRIDE_LOCKOUT_SEC = 30
    REAL_VACANCY_SEC = 600
    REAL_WARN_SEC = 120
    REAL_MIN_ON_SEC = 120
    REAL_OVERRIDE_LOCKOUT_SEC = 600
    TICK_SEC = 2
    VISION_STALE_SEC = 8
    EMISSION_FACTOR = 0.71
    TARIFF_RS_PER_KWH = 8.0
    ROOM11_RATED_W = 844

    @classmethod
    def timing_for_mode(cls, mode=None):
        selected = (mode or cls.MODE).upper()
        if selected == "REAL":
            return {
                "vacancy_sec": cls.REAL_VACANCY_SEC,
                "warn_sec": cls.REAL_WARN_SEC,
                "min_on_sec": cls.REAL_MIN_ON_SEC,
                "override_lockout_sec": cls.REAL_OVERRIDE_LOCKOUT_SEC,
            }
        if selected == "DEMO":
            return {
                "vacancy_sec": cls.DEMO_VACANCY_SEC,
                "warn_sec": cls.DEMO_WARN_SEC,
                "min_on_sec": cls.DEMO_MIN_ON_SEC,
                "override_lockout_sec": cls.DEMO_OVERRIDE_LOCKOUT_SEC,
            }
        raise ValueError("mode must be DEMO or REAL")

