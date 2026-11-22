from engine import (
    CampusEngine,
    CAMERA_UNAVAILABLE,
    LOADS_OFF,
    OCCUPIED,
    POSSIBLY_EMPTY,
    WARNING,
    Room,
)


class FakeClock:
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


def make_engine(clock, **kwargs):
    return CampusEngine(
        [Room(id=1, name="Room 1", rated_w=800, **kwargs)],
        mode="DEMO",
        clock=clock,
    )


def test_empty_room_reaches_warning_then_cutoff():
    clock = FakeClock()
    engine = make_engine(clock)
    engine.tick()
    assert engine.room(1).state == POSSIBLY_EMPTY

    clock.advance(20)
    engine.tick()
    assert engine.room(1).state == WARNING

    clock.advance(10)
    engine.tick()
    assert engine.room(1).state == LOADS_OFF
    assert not engine.room(1).loads_on


def test_person_during_warning_cancels_warning_and_restores_loads():
    clock = FakeClock()
    engine = make_engine(clock)
    engine.tick()
    clock.advance(20)
    engine.tick()
    assert engine.room(1).state == WARNING

    engine.room(1).pir = True
    clock.advance(1)
    engine.tick()
    assert engine.room(1).state == OCCUPIED
    assert engine.room(1).loads_on
    assert engine.room(1).warnings_acted_on == 1


def test_scheduled_room_only_logs_reminder():
    clock = FakeClock()
    engine = make_engine(clock, scheduled_now=True)
    engine.tick()
    clock.advance(20)
    engine.tick()
    assert engine.room(1).state == POSSIBLY_EMPTY
    assert engine.room(1).loads_on
    assert [event["type"] for event in engine.events] == ["REMINDER"]


def test_next_class_within_10_minutes_never_warns_or_cuts_off():
    clock = FakeClock()
    engine = make_engine(clock, next_class_within_10=True)

    engine.tick()
    clock.advance(20)
    engine.tick()
    clock.advance(10)
    engine.tick()
    clock.advance(600)
    engine.tick()

    room = engine.room(1)
    assert room.state == POSSIBLY_EMPTY
    assert room.loads_on
    assert room.warnings_total == 0
    assert not any(event["type"] == "CUT_OFF" for event in engine.events)


def test_live_camera_fault_never_cuts_loads():
    clock = FakeClock()
    room = Room(id=11, name="Demo Room", kind="live", vision_ts=0)
    engine = CampusEngine([room], mode="DEMO", clock=clock, vision_stale_sec=8)
    engine.tick()
    clock.advance(9)
    engine.tick()
    assert room.state == CAMERA_UNAVAILABLE
    assert room.loads_on
    assert not any(event["type"] == "CUT_OFF" for event in engine.events)


def test_override_blocks_cutoff_for_lockout_period():
    clock = FakeClock()
    engine = make_engine(clock)
    engine.tick()
    engine.keep_on(1)
    clock.advance(29)
    engine.tick()
    assert engine.room(1).loads_on
    assert engine.room(1).state == POSSIBLY_EMPTY


def test_saved_energy_only_increases_after_cutoff():
    clock = FakeClock()
    engine = make_engine(clock)
    engine.tick()
    clock.advance(20)
    engine.tick()
    clock.advance(10)
    engine.tick()
    before = engine.room(1).saved_kwh
    clock.advance(3600)
    engine.tick()
    assert engine.room(1).saved_kwh > before
