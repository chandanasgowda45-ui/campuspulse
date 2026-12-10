import threading

_simulation = {"running": False, "thread": None, "speed": 1.0}
_lock = threading.Lock()
