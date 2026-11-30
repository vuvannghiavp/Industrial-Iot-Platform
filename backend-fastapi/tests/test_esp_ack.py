import pytest

from app.mqtt.service import coerce_switch_state, parse_home_state_topic


@pytest.mark.parametrize(
    ("topic", "expected"),
    [
        ("home/v1/7/bedroom/esp32-01/state/fan", ("esp32-01", "fan")),
        ("home/v1/7/bedroom/esp32-01/state/led", ("esp32-01", "led")),
        ("home/v1/7/bedroom/esp32-01/state/led/control", ("esp32-01", "led/control")),
        ("home/v1/7/bedroom/esp32-01/state/led/mode", ("esp32-01", "led/mode")),
    ],
)
def test_parse_home_state_topic(topic: str, expected: tuple[str, str]) -> None:
    assert parse_home_state_topic(topic) == expected


@pytest.mark.parametrize(
    "topic",
    [
        "smarthome/home/gateway/state/fan",
        "home/v1/7/bedroom/esp32-01/telemetry/fan",
        "home/v1/7/bedroom/esp32-01/state/unknown",
        "home/v1/user-01/bedroom/esp32-01/state/fan",
    ],
)
def test_reject_invalid_home_state_topic(topic: str) -> None:
    with pytest.raises(ValueError):
        parse_home_state_topic(topic)


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"value": True}, True),
        ({"state": "ON"}, True),
        ({"state": "off"}, False),
        ({"state": 0}, False),
        ({"state": "invalid"}, None),
    ],
)
def test_coerce_switch_state(payload: dict, expected: bool | None) -> None:
    assert coerce_switch_state(payload) is expected
