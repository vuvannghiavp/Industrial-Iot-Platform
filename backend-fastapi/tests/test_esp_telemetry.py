import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.mqtt.service import (
    MqttService,
    normalize_esp_sensor_payload,
    parse_home_sensor_topic,
)


@pytest.mark.parametrize(
    ("topic", "expected"),
    [
        (
            "home/v1/7/bedroom/esp32-01/telemetry/dht22/temperature",
            ("esp32-01", "temperature"),
        ),
        (
            "home/v1/7/bedroom/esp32-01/telemetry/pir-01/occupancy",
            ("esp32-01", "motion"),
        ),
    ],
)
def test_parse_home_sensor_topic(topic: str, expected: tuple[str, str]) -> None:
    assert parse_home_sensor_topic(topic) == expected


@pytest.mark.parametrize(
    "topic",
    [
        "home/v1/user-01/bedroom/esp32-01/telemetry/dht22/temperature",
        "home/v1/7/bedroom/esp32-01/telemetry/dht22/unknown",
        "home/v1/7/bedroom/esp32-01/telemetry/temperature",
    ],
)
def test_reject_invalid_home_sensor_topic(topic: str) -> None:
    with pytest.raises(ValueError):
        parse_home_sensor_topic(topic)


def test_normalize_esp_sensor_payload_maps_occupancy_to_motion() -> None:
    payload = normalize_esp_sensor_payload(
        json.dumps({"value": True, "unit": "bool"}).encode(),
        device_id="esp32-01",
        sensor_type="motion",
        gateway_id="pi-gateway-01",
    )

    assert payload["device_id"] == "esp32-01"
    assert payload["gateway_id"] == "pi-gateway-01"
    assert payload["values"] == {"motion": 1.0}


def test_normalize_esp_sensor_payload_rejects_out_of_range_reading() -> None:
    with pytest.raises(ValidationError):
        normalize_esp_sensor_payload(
            b'{"value":140}',
            device_id="esp32-01",
            sensor_type="humidity",
            gateway_id="pi-gateway-01",
        )


def test_backend_subscribes_to_per_sensor_topics() -> None:
    service = MqttService(
        websocket_manager=None,
        event_loop=None,
        settings=SimpleNamespace(
            mqtt_topic_prefix="smarthome",
            mqtt_site_id="home-01",
            mqtt_gateway_id="pi-gateway-01",
        ),
    )

    class FakeMqttClient:
        def __init__(self) -> None:
            self.topics: list[str] = []

        def subscribe(self, topic: str, *, qos: int) -> tuple[int, int]:
            assert qos == 1
            self.topics.append(topic)
            return 0, len(self.topics)

    client = FakeMqttClient()
    service._on_connect(client, None, None, 0, None)

    assert "home/v1/+/+/+/telemetry/+/+" in client.topics
