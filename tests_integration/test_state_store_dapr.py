"""StateStore against a real Dapr sidecar (started by ci/test-state-store.sh)."""

from state_store import StateStore


def test_round_trip():
    hostile = "O'Brien\\'); DROP TABLE state; -- \N{SNOWMAN}"
    store = StateStore()
    assert store.get("registration-99") is None
    store.save("registration-99", {"last_name": hostile})
    assert store.get("registration-99") == {"last_name": hostile}
    store.save("event-5", [])
    assert store.get("event-5") == []
    store.save("event-5", [2])
    assert store.get("event-5") == [2]
    store.save("survey-7", True)
    assert store.get("survey-7") is True
    store.log_action("Event", hostile, None, "test")
