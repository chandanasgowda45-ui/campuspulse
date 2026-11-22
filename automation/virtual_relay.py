def relay_action(room_code, state, reason="manual demonstration"):
    state = str(state).upper()
    if state not in {"ON", "OFF"}:
        raise ValueError("Virtual relay state must be ON or OFF")
    return {"room": room_code, "state": state, "reason": reason, "simulated": True}
