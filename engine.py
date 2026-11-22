"""Safety-first room state machine for the CampusPulse demo."""

from dataclasses import dataclass, field
import random
import time
from typing import Callable, Dict, List, Optional

from config import Config


OCCUPIED = "OCCUPIED"
POSSIBLY_EMPTY = "POSSIBLY_EMPTY"
WARNING = "WARNING"
LOADS_OFF = "LOADS_OFF"
FAULT = "FAULT"
CAMERA_UNAVAILABLE = "CAMERA_UNAVAILABLE"


@dataclass
class Room:
    id: int
    name: str
    kind: str = "sim"
    rated_w: float = 800.0
    loads_on: bool = True
    state: str = OCCUPIED
    empty_since: Optional[float] = None
    warn_started: Optional[float] = None
    override_until: float = 0.0
    last_on_change: float = 0.0
    scheduled_now: bool = False
    pir: bool = False
    vision_count: int = 0
    vision_ts: float = 0.0
    fault: bool = False
    wasted_kwh: float = 0.0
    saved_kwh: float = 0.0
    total_kwh: float = 0.0
    warnings_total: int = 0
    warnings_acted_on: int = 0
    false_cutoffs: int = 0
    _cutoff_at: Optional[float] = field(default=None, repr=False)
    _fault_logged: bool = field(default=False, repr=False)
    _scheduled_reminder_logged: bool = field(default=False, repr=False)
    appliance_watts: Dict[str, float] = field(default_factory=lambda: {
        "lights": 360.0, "fans": 280.0, "projector": 160.0
    })
    wasted_kwh_by_appliance: Dict[str, float] = field(default_factory=dict)
    saved_kwh_by_appliance: Dict[str, float] = field(default_factory=dict)
    next_class_within_10: bool = False


class CampusEngine:
    """Apply occupancy, schedule, sensor-health, and relay safety rules."""

    def __init__(
        self,
        rooms: Optional[List[Room]] = None,
        mode: str = "DEMO",
        clock: Callable[[], float] = time.time,
        vision_stale_sec: float = Config.VISION_STALE_SEC,
        rng: Optional[random.Random] = None,
    ):
        self.clock = clock
        self.mode = mode.upper()
        self.vision_stale_sec = vision_stale_sec
        self.rng = rng or random.Random(42)
        self.rooms = rooms or []
        self.events: List[Dict[str, object]] = []
        self._last_tick: Optional[float] = None
        self.set_mode(self.mode)

    def set_mode(self, mode: str) -> None:
        self.mode = mode.upper()
        timings = Config.timing_for_mode(self.mode)
        self.vacancy_sec = timings["vacancy_sec"]
        self.warn_sec = timings["warn_sec"]
        self.min_on_sec = timings["min_on_sec"]
        self.override_lockout_sec = timings["override_lockout_sec"]

    def _event(self, room: Room, event_type: str, message: str, now: float) -> None:
        self.events.append({
            "time": now,
            "room": room.id,
            "type": event_type,
            "message": message,
        })

    def _present(self, room: Room, now: float) -> bool:
        if room.kind == "live":
            camera_ok = now - room.vision_ts <= self.vision_stale_sec
            return camera_ok and room.vision_count > 0 or room.pir
        return room.pir

    def _camera_ok(self, room: Room, now: float) -> bool:
        return room.kind != "live" or now - room.vision_ts <= self.vision_stale_sec

    def _switch(self, room: Room, on: bool, now: float, event_type: str, message: str) -> None:
        if room.loads_on == on:
            return
        room.loads_on = on
        room.last_on_change = now
        self._event(room, event_type, message, now)

    def _account_energy(self, room: Room, dt: float, present: bool) -> None:
        if dt <= 0:
            return
        power_w = room.rated_w
        if room.kind == "sim":
            power_w *= self.rng.uniform(0.9, 1.1)
        kwh = power_w / 1000 * dt / 3600 if room.loads_on else 0
        room.total_kwh += kwh
        if not present and room.loads_on:
            room.wasted_kwh += kwh
            if dt:
                for appliance, watts in room.appliance_watts.items():
                    room.wasted_kwh_by_appliance[appliance] = (
                        room.wasted_kwh_by_appliance.get(appliance, 0.0)
                        + watts / 1000 * dt / 3600
                    )
        if not present and not room.loads_on and room._cutoff_at is not None:
            room.saved_kwh += room.rated_w / 1000 * dt / 3600
            for appliance, watts in room.appliance_watts.items():
                room.saved_kwh_by_appliance[appliance] = (
                    room.saved_kwh_by_appliance.get(appliance, 0.0)
                    + watts / 1000 * dt / 3600
                )

    def tick(self, now: Optional[float] = None) -> None:
        now = self.clock() if now is None else now
        dt = 0 if self._last_tick is None else max(0, now - self._last_tick)
        self._last_tick = now

        for room in self.rooms:
            present = self._present(room, now)
            self._account_energy(room, dt, present)
            if room.fault or not self._camera_ok(room, now):
                room.state = CAMERA_UNAVAILABLE
                if not room._fault_logged:
                    self._event(room, CAMERA_UNAVAILABLE, "CAMERA_UNAVAILABLE; automatic cut-off blocked", now)
                    room._fault_logged = True
                continue
            room._fault_logged = False

            if present:
                was_warning = room.state == WARNING
                room.empty_since = None
                room.warn_started = None
                room._scheduled_reminder_logged = False
                room.state = OCCUPIED
                if was_warning:
                    room.warnings_acted_on += 1
                    self._event(room, "WARNING_CANCELLED", "Presence returned during warning", now)
                if room._cutoff_at is not None and now - room._cutoff_at <= 60:
                    room.false_cutoffs += 1
                if not room.loads_on:
                    self._switch(room, True, now, "AUTO_ON", "Presence detected")
                room._cutoff_at = None
                continue

            if room.empty_since is None:
                room.empty_since = now
                room.state = POSSIBLY_EMPTY
                continue

            if room.override_until > now:
                room.state = POSSIBLY_EMPTY
                room.warn_started = None
                continue

            if room.state == WARNING:
                if now - (room.warn_started or now) >= self.warn_sec:
                    self._switch(
                        room, False, now, "CUT_OFF",
                        f"Empty for {now - room.empty_since:.0f} s on all sources, "
                        "no class scheduled, no override",
                    )
                    room.state = LOADS_OFF
                    room._cutoff_at = now
                continue

            if room.state == LOADS_OFF:
                continue

            if now - room.empty_since < self.vacancy_sec:
                room.state = POSSIBLY_EMPTY
                continue

            if room.scheduled_now:
                room.state = POSSIBLY_EMPTY
                if not room._scheduled_reminder_logged:
                    self._event(room, "REMINDER", "Empty but class scheduled; no automatic cut-off", now)
                    room._scheduled_reminder_logged = True
                room.empty_since = now
                continue

            if room.next_class_within_10:
                room.state = POSSIBLY_EMPTY
                room.empty_since = now
                continue

            if now - room.last_on_change < self.min_on_sec:
                room.state = POSSIBLY_EMPTY
                continue

            room.state = WARNING
            room.warn_started = now
            room.warnings_total += 1
            self._event(room, "WARNING", "Potential energy waste (verify)", now)

    def keep_on(self, room_id: int, now: Optional[float] = None) -> None:
        now = self.clock() if now is None else now
        room = self.room(room_id)
        room.override_until = now + self.override_lockout_sec
        room.empty_since = now
        room.warn_started = None
        room.state = OCCUPIED if self._present(room, now) else POSSIBLY_EMPTY
        self._switch(room, True, now, "OVERRIDE", "Faculty Keep ON override")

    def room(self, room_id: int) -> Room:
        for room in self.rooms:
            if room.id == room_id:
                return room
        raise KeyError(f"Unknown room: {room_id}")

    def summary(self) -> Dict[str, float]:
        total = sum(room.total_kwh for room in self.rooms)
        wasted = sum(room.wasted_kwh for room in self.rooms)
        saved = sum(room.saved_kwh for room in self.rooms)
        return {
            "saved_kwh": saved,
            "co2_kg": saved * Config.EMISSION_FACTOR,
            "rupees": saved * Config.TARIFF_RS_PER_KWH,
            "idle_share_percent": wasted / total * 100 if total else 0.0,
            "warnings_total": sum(room.warnings_total for room in self.rooms),
            "warnings_acted_on": sum(room.warnings_acted_on for room in self.rooms),
            "false_cutoffs": sum(room.false_cutoffs for room in self.rooms),
        }
