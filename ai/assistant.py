import os
import threading
import time
from datetime import datetime, timedelta

import requests


class AssistantClient:
    def __init__(self, provider=None, api_key=None, model=None, api_url=None):
        self.provider = provider or os.getenv("AI_PROVIDER", "openai")
        self.api_key = api_key if api_key is not None else os.getenv("AI_API_KEY", "")
        self.model = model or os.getenv("AI_MODEL", "")
        self.api_url = api_url or os.getenv(
            "AI_API_URL",
            "https://api.openai.com/v1/chat/completions",
        )

    def generate(self, question, context):
        if not self.api_key:
            return None, "AI_API_KEY is not configured"
        if not self.model:
            return None, "AI_MODEL is not configured"
        system = (
            "You are CampusPulse's advisory AI assistant. Answer ONLY from the "
            "provided campus data context. Never invent numbers or imply access "
            "to control systems. If data is insufficient, explicitly say you do "
            "not know. You may recommend review or operator attention but must "
            "not claim that you changed relays or settings."
        )
        try:
            response = requests.post(
                self.api_url,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": (
                            "Campus data context:\n" + context
                            + "\n\nUser question:\n" + question
                        )},
                    ],
                    "temperature": 0.2,
                },
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
            choices = payload.get("choices") or []
            if choices:
                content = choices[0].get("message", {}).get("content")
                if content:
                    return content.strip(), None
            if isinstance(payload.get("text"), str):
                return payload["text"].strip(), None
            return None, "AI provider returned no usable response"
        except requests.RequestException as error:
            return None, f"AI provider request failed: {error}"
        except (ValueError, TypeError) as error:
            return None, f"AI provider returned invalid data: {error}"


assistant_client = AssistantClient()


def set_assistant_config(app=None):
    global assistant_client
    if app is not None:
        assistant_client = AssistantClient(
            provider=app.config.get("AI_PROVIDER"),
            api_key=app.config.get("AI_API_KEY"),
            model=app.config.get("AI_MODEL"),
            api_url=app.config.get("AI_API_URL"),
        )
    return assistant_client


class RateLimiter:
    def __init__(self, limit=20, window_seconds=60):
        self.limit = limit
        self.window_seconds = window_seconds
        self.requests = {}
        self.lock = threading.Lock()

    def allow(self, key):
        now = time.monotonic()
        with self.lock:
            timestamps = [
                timestamp for timestamp in self.requests.get(key, [])
                if now - timestamp < self.window_seconds
            ]
            if len(timestamps) >= self.limit:
                self.requests[key] = timestamps
                return False
            timestamps.append(now)
            self.requests[key] = timestamps
            return True


rate_limiter = RateLimiter()


_insights_cache = {"expires": 0.0, "value": None}
_insights_lock = threading.Lock()


def fallback_summary(context):
    return (
        "Advisory summary (rule-based fallback):\n"
        + context
        + "\nNo numbers were added beyond the available CampusPulse data."
    )


def get_cached_insights(builder):
    now = time.monotonic()
    with _insights_lock:
        if _insights_cache["value"] is not None and now < _insights_cache["expires"]:
            return dict(_insights_cache["value"])
    value = builder()
    with _insights_lock:
        _insights_cache["value"] = value
        _insights_cache["expires"] = time.monotonic() + 900
    return dict(value)


def build_assistant_context(db):
    from ai_engine.demand_forecast import train_and_forecast
    from ai_engine.anomaly_detection import detect_anomalies
    from database.settings import load_settings

    rooms = db.execute("""
        SELECT r.room_code, r.occupied, r.operating_status,
               r.estimated_power_kw, r.data_source
        FROM rooms r
        ORDER BY r.room_code
    """).fetchall()
    settings = load_settings(db)
    now = datetime.now()
    cutoff_24h = now - timedelta(hours=24)
    cutoff_7d = now - timedelta(days=7)

    energy_24h = db.execute("""
        SELECT r.room_code,
               COALESCE(SUM(e.estimated_kwh), 0) AS kwh,
               COALESCE(SUM(e.lights_wasted_kwh + e.fans_wasted_kwh +
                            e.projector_wasted_kwh), 0) AS wasted_kwh
        FROM rooms r
        LEFT JOIN energy_readings e ON e.room_id=r.id
          AND e.timestamp >= :cutoff
        GROUP BY r.id, r.room_code
        ORDER BY kwh DESC
    """, {"cutoff": cutoff_24h}).fetchall()
    energy_7d = db.execute("""
        SELECT r.room_code,
               COALESCE(SUM(e.estimated_kwh), 0) AS kwh
        FROM rooms r
        LEFT JOIN energy_readings e ON e.room_id=r.id
          AND e.timestamp >= :cutoff
        GROUP BY r.id, r.room_code
        ORDER BY kwh DESC
    """, {"cutoff": cutoff_7d}).fetchall()
    alerts = db.execute("""
        SELECT r.room_code, a.severity, a.category, a.message
        FROM alerts a LEFT JOIN rooms r ON r.id=a.room_id
        WHERE a.status='OPEN'
        ORDER BY a.timestamp DESC LIMIT 50
    """).fetchall()
    forecast = train_and_forecast(db)
    anomalies = detect_anomalies(db)

    room_lines = [
        (
            f"{row['room_code']}: occupied={bool(row['occupied'])}, "
            f"relay_status={row['operating_status']}, "
            f"estimated_power_kw={float(row['estimated_power_kw']):.3f}, "
            f"source={row['data_source']}"
        )
        for row in rooms
    ]
    energy24_lines = [
        f"{row['room_code']}={float(row['kwh']):.3f} kWh"
        for row in energy_24h
    ]
    wasted_lines = [
        f"{row['room_code']}={float(row['wasted_kwh']):.3f} kWh"
        for row in energy_24h
    ]
    energy7_lines = [
        f"{row['room_code']}={float(row['kwh']):.3f} kWh"
        for row in energy_7d
    ]
    alert_lines = [
        f"{row['room_code'] or 'Unknown'}: {row['severity']} "
        f"{row['category']} - {row['message']}"
        for row in alerts
    ]

    anomaly_lines = []
    if isinstance(anomalies, list):
        for anomaly in anomalies[:20]:
            if isinstance(anomaly, dict):
                anomaly_lines.append(str(anomaly))
    forecast_line = (
        f"status={forecast.get('status')}; model_mae={forecast.get('model_mae')}; "
        f"baseline_mae={forecast.get('baseline_mae')}; "
        f"model_beats_baseline={forecast.get('model_beats_baseline')}; "
        f"predicted_kw={forecast.get('predicted_kw')}"
    )

    return "\n".join([
        "ROOM STATUS:",
        *room_lines,
        "LAST 24H ENERGY:",
        *energy24_lines,
        "LAST 24H WASTED/UNUSED ESTIMATE:",
        *wasted_lines,
        "LAST 7D ENERGY:",
        *energy7_lines,
        "ACTIVE ALERTS:",
        *(alert_lines or ["None"]),
        "FORECAST:",
        forecast_line,
        "ANOMALIES:",
        *(anomaly_lines or ["None"]),
        "SETTINGS:",
        f"tariff_per_kwh={settings['tariff_per_kwh']}; "
        f"co2_kg_per_kwh={settings['co2_kg_per_kwh']}",
    ])
