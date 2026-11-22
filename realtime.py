from flask_socketio import SocketIO
from flask_login import current_user


socketio = SocketIO()


def init_realtime(app):
    socketio.init_app(app, cors_allowed_origins="*", async_mode="threading")


def emit_update(event, payload):
    socketio.emit(event, payload, namespace="/")


@socketio.on("connect")
def on_connect():
    if not current_user.is_authenticated:
        return False
    socketio.emit("health_update", {"status": "connected"}, namespace="/")
