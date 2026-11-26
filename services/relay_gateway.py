import os
import time
import random
import logging
from abc import ABC, abstractmethod
from datetime import datetime
from database.db import get_db, write_audit_log

logger = logging.getLogger("campuspulse.relay_gateway")

class RelayDriver(ABC):
    """Abstract base class for relay drivers."""

    @abstractmethod
    def set_state(self, room_code: str, device: str, state: str) -> dict:
        """
        Switch device state.
        Returns dict: {"success": bool, "latency_ms": float, "error": str or None}
        """
        pass

    @abstractmethod
    def get_state(self, room_code: str, device: str) -> str:
        """Return current state of device ('ON' or 'OFF')."""
        pass


class VirtualRelayDriver(RelayDriver):
    """
    Default in-software virtual relay driver.
    Maintains instantaneous virtual states in memory with 0ms hardware latency.
    """
    def __init__(self):
        self._states = {}

    def _key(self, room_code: str, device: str) -> str:
        return f"{room_code}:{device}"

    def set_state(self, room_code: str, device: str, state: str) -> dict:
        t0 = time.perf_counter()
        self._states[self._key(room_code, device)] = state.upper()
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {"success": True, "latency_ms": max(0.1, latency_ms), "error": None}

    def get_state(self, room_code: str, device: str) -> str:
        return self._states.get(self._key(room_code, device), "OFF")


class MockHardwareDriver(RelayDriver):
    """
    Mock hardware relay driver simulating microcontroller/RS485/Modbus latency,
    acknowledgement handshakes, and configurable failure/timeout injection.
    """
    def __init__(self):
        self._states = {}
        self.force_failure = False

    def _key(self, room_code: str, device: str) -> str:
        return f"{room_code}:{device}"

    def set_state(self, room_code: str, device: str, state: str) -> dict:
        # Simulate network / bus transmission latency (15-60ms)
        simulated_delay = random.uniform(0.015, 0.055)
        time.sleep(simulated_delay)
        latency_ms = round(simulated_delay * 1000.0, 2)

        if self.force_failure:
            return {
                "success": False,
                "latency_ms": latency_ms,
                "error": "ERR_BUS_TIMEOUT: Gateway ACK not received within 50ms window"
            }

        self._states[self._key(room_code, device)] = state.upper()
        return {"success": True, "latency_ms": latency_ms, "error": None}

    def get_state(self, room_code: str, device: str) -> str:
        return self._states.get(self._key(room_code, device), "OFF")


class HttpRelayDriver(RelayDriver):
    """
    Disabled-by-default HTTP Relay Driver stub.
    Reads HTTP_RELAY_URL and HTTP_RELAY_TOKEN from environment variables.
    Note: Clearly labelled as not used in this software-only submission.
    """
    def __init__(self):
        self.url = os.getenv("HTTP_RELAY_URL", "http://192.168.1.200/api/relay")
        self.token = os.getenv("HTTP_RELAY_TOKEN", "stub-token")
        self.enabled = False  # Disabled by default in this submission

    def set_state(self, room_code: str, device: str, state: str) -> dict:
        if not self.enabled:
            return {
                "success": False,
                "latency_ms": 0.0,
                "error": "HttpRelayDriver is disabled: software-only submission mode active"
            }
        # Production stub payload
        return {"success": False, "latency_ms": 0.0, "error": "Hardware gateway disconnected"}

    def get_state(self, room_code: str, device: str) -> str:
        return "OFF"


# Gateway Manager Singleton
class RelayGateway:
    def __init__(self):
        self.virtual_driver = VirtualRelayDriver()
        self.mock_driver = MockHardwareDriver()
        self.http_driver = HttpRelayDriver()
        self.active_driver_name = "VirtualRelayDriver"

    @property
    def driver(self) -> RelayDriver:
        if self.active_driver_name == "MockHardwareDriver":
            return self.mock_driver
        if self.active_driver_name == "HttpRelayDriver":
            return self.http_driver
        return self.virtual_driver

    def set_active_driver(self, name: str):
        if name in {"VirtualRelayDriver", "MockHardwareDriver", "HttpRelayDriver"}:
            self.active_driver_name = name

    def dispatch_command(self, db, room_code: str, room_id: int, device: str, requested_state: str) -> dict:
        """
        Dispatches command to active driver.
        Retries up to 3 times on failure.
        On persistent failure: applies FAIL-SAFE (maintains last known state),
        raises a CRITICAL alert, and logs an audit trail event.
        """
        driver = self.driver
        driver_name = self.active_driver_name
        max_retries = 3
        attempt = 0
        success = False
        last_result = None
        total_latency = 0.0

        while attempt < max_retries and not success:
            attempt += 1
            result = driver.set_state(room_code, device, requested_state)
            total_latency += result.get("latency_ms", 0.0)
            if result.get("success"):
                success = True
                last_result = result
                break
            last_result = result
            if attempt < max_retries:
                time.sleep(0.01)  # Brief backoff before retry

        status = "acknowledged" if success else "failed"
        retry_count = attempt - 1
        avg_latency = round(total_latency / attempt, 2) if attempt > 0 else 0.0
        err_msg = last_result.get("error") if last_result else None

        # Log into relay_command_log
        now_iso = datetime.now().isoformat()
        try:
            db.execute("""
                INSERT INTO relay_command_log
                (timestamp, room_id, device, requested_state, driver, status, latency_ms, retry_count, error_details)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (now_iso, room_id, device, requested_state, driver_name, status, avg_latency, retry_count, err_msg))
            db.commit()
        except Exception as exc:
            logger.warning("Could not write relay_command_log: %s", exc)

        if not success:
            # FAIL-SAFE Triggered
            logger.error("FAIL-SAFE activated for %s %s: 3 retries exhausted on %s", room_code, device, driver_name)
            try:
                # Raise alert
                db.execute("""
                    INSERT INTO alerts (room_id, severity, category, message, status, timestamp)
                    VALUES (?, 'CRITICAL', 'HARDWARE', ?, 'OPEN', ?)
                """, (room_id, f"FAIL-SAFE: Relay command for {room_code} {device} failed after 3 retries on {driver_name}", now_iso))
                # Write audit log
                write_audit_log(
                    db,
                    action="relay_failsafe",
                    room_id=room_id,
                    old_value="COMMAND_SENT",
                    new_value="FAIL_SAFE_HOLD",
                    source=driver_name,
                    details=f"device={device} requested={requested_state} retries={retry_count} err={err_msg}",
                    username="relay-gateway"
                )
                db.commit()
            except Exception as e:
                logger.warning("Could not log failsafe audit/alert: %s", e)

        return {
            "success": success,
            "status": status,
            "driver": driver_name,
            "retries": retry_count,
            "latency_ms": avg_latency,
            "error": err_msg
        }

gateway = RelayGateway()
