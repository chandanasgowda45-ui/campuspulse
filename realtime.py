from flask_socketio import SocketIO
from flask_login import current_user


socketio = SocketIO()


def init_realtime(app):
    import os
    base_url = os.getenv("BASE_URL", "").strip()
    if os.getenv("APP_ENV", "").lower() == "production" and not base_url:
        raise RuntimeError("BASE_URL must be set in production for Socket.IO CORS")
    origins = [base_url] if base_url else ["http://127.0.0.1:5000", "http://localhost:5000"]
    socketio.init_app(app, cors_allowed_origins=origins, async_mode="threading")


def emit_update(event, payload):
    socketio.emit(event, payload, namespace="/")


@socketio.on("connect")
def on_connect():
    if not current_user.is_authenticated:
        return False
    socketio.emit("health_update", {"status": "connected"}, namespace="/")
