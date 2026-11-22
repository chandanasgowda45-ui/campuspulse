"""Decision engine and energy estimate."""


def decide(camera_ok, class_finished, next_class_soon, people_count,
           empty_seconds, empty_timeout, lights_status, fans_status):
    # A camera failure must NEVER be read as an empty room.
    if not camera_ok:
        return "CAMERA_UNAVAILABLE"
    if not class_finished or next_class_soon:
        return "NORMAL"
    if people_count > 0:
        return "ROOM_OCCUPIED"
    if empty_seconds < empty_timeout:
        return "VERIFYING"
    if lights_status == "ON" or fans_status == "ON":
        return "POTENTIAL_ENERGY_WASTE_ALERT"
    if "UNCERTAIN" in (lights_status, fans_status):
        return "MANUAL_VERIFICATION"
    return "EMPTY_NO_VISIBLE_WASTE"


def energy_estimate(appliances, hours, tariff):
    """appliances: {name: {"qty":, "watts":}}; hours: {name: float} (missing = 0).
    Returns (total_kwh, total_cost, per_appliance_dict). Theoretical, not metered."""
    per = {}
    for name, spec in appliances.items():
        kw = spec["qty"] * spec["watts"] / 1000.0
        per[name] = round(kw * hours.get(name, 0.0), 3)
    total = round(sum(per.values()), 3)
    return total, round(total * tariff, 2), per


if __name__ == "__main__":
    # Self-test mirroring the guide's table (all load ON for 2 h -> 1.22 kWh, Rs 9.76)
    from config import settings as S
    t, c, _ = energy_estimate(S.APPLIANCES, {k: 2 for k in S.APPLIANCES}, S.TARIFF_PER_UNIT)
    assert t == 1.22 and c == 9.76, (t, c)
    assert decide(False, True, False, 0, 999, 300, "ON", "ON") == "CAMERA_UNAVAILABLE"
    assert decide(True, True, False, 0, 400, 300, "ON", "OFF") == "POTENTIAL_ENERGY_WASTE_ALERT"
    assert decide(True, True, False, 0, 400, 300, "UNCERTAIN", "OFF") == "MANUAL_VERIFICATION"
    assert decide(True, True, True, 0, 400, 300, "ON", "ON") == "NORMAL"
    assert decide(True, True, False, 2, 0, 300, "ON", "ON") == "ROOM_OCCUPIED"
    print("decision + energy self-test passed:", t, "kWh, Rs", c)
