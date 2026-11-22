from ai_engine.decision_engine import recommend_action


def test_decision_engine_basics():
    assert recommend_action(True, "ON") == "KEEP_ON"
    assert recommend_action(False, "STANDBY") == "KEEP_STANDBY"
