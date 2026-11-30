"""Mosquitto subscriber/publisher backed by Paho MQTT's network thread."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

import paho.mqtt.client as mqtt
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import Settings, get_settings
from app.core.database import SessionLocal
from app.models import Alert, Device, DeviceCommand, SensorReading
from app.schemas.telemetry import (
    AlertPayload,
    EspSensorPayload,
    EspStatePayload,
    TelemetryPayload,
)

LOG = logging.getLogger(__name__)

HOME_SENSOR_TYPES = {
    "temperature": "temperature",
    "humidity": "humidity",
    "illuminance": "illuminance",
    "occupancy": "motion",
}


def parse_home_state_topic(topic: str) -> tuple[str, str]:
    """Return ``(device_id, state_path)`` for a validated home state topic."""
    parts = topic.split("/")
    if (
        len(parts) < 7
        or parts[0] != "home"
        or parts[1] != "v1"
        or re.fullmatch(r"[1-9][0-9]*", parts[2], flags=re.ASCII) is None
        or parts[5] != "state"
        or not all(parts[index] for index in (2, 3, 4))
    ):
        raise ValueError("Invalid home state topic")
    state_path = "/".join(parts[6:])
    if state_path not in {"fan", "led", "led/control", "led/mode"}:
        raise ValueError("Unsupported ESP state topic")
    return parts[4], state_path


def parse_home_sensor_topic(topic: str) -> tuple[str, str]:
    """Return ``(device_id, sensor_type)`` for a supported ESP sensor topic."""
    parts = topic.split("/")
    if (
        len(parts) != 8
        or parts[0] != "home"
        or parts[1] != "v1"
        or re.fullmatch(r"[1-9][0-9]*", parts[2], flags=re.ASCII) is None
        or parts[5] != "telemetry"
        or not all(parts[index] for index in (2, 3, 4, 6))
    ):
        raise ValueError("Invalid home sensor topic")
    sensor_type = HOME_SENSOR_TYPES.get(parts[7])
    if sensor_type is None:
        raise ValueError("Unsupported home sensor measurement")
    return parts[4], sensor_type


def normalize_esp_sensor_payload(
    payload: bytes,
    *,
    device_id: str,
    sensor_type: str,
    gateway_id: str,
) -> dict[str, Any]:
    """Validate a per-sensor ESP payload and adapt it to the aggregate schema."""
    reading = EspSensorPayload.model_validate_json(payload)
    value = reading.value
    if sensor_type == "motion":
        if isinstance(value, bool):
            value = float(value)
        elif isinstance(value, (int, float)) and value in (0, 1):
            value = float(value)
        else:
            raise ValueError("Motion sensor value must be boolean or 0/1")
    elif isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{sensor_type} sensor value must be numeric")

    telemetry = TelemetryPayload(
        gateway_id=gateway_id,
        device_id=device_id,
        timestamp=reading.timestamp,
        values={sensor_type: float(value)},
    )
    return telemetry.model_dump(mode="json", exclude_none=True)


def coerce_switch_state(payload: dict[str, Any]) -> bool | None:
    value = payload.get("value", payload.get("state"))
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"on", "true", "1"}:
            return True
        if normalized in {"off", "false", "0"}:
            return False
    return None


class MqttService:
    def __init__(self, websocket_manager: Any, event_loop: asyncio.AbstractEventLoop, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.websocket_manager = websocket_manager
        self.event_loop = event_loop
        self.client: mqtt.Client | None = None
        self.connected = False

    def start(self) -> None:
        if not self.settings.mqtt_enabled:
            LOG.warning("MQTT integration disabled (MQTT_ENABLED=false)")
            return
        if not all((self.settings.mqtt_host, self.settings.mqtt_username, self.settings.mqtt_password)):
            LOG.error("MQTT host or credentials missing; MQTT client not started")
            return
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="smarthome-fastapi", clean_session=False)
        self.client.reconnect_delay_set(min_delay=1, max_delay=60)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.username_pw_set(self.settings.mqtt_username, self.settings.mqtt_password)
        self.client.connect_async(self.settings.mqtt_host, self.settings.mqtt_port, keepalive=self.settings.mqtt_keepalive)
        self.client.loop_start()

    def stop(self) -> None:
        if self.client:
            self.client.loop_stop()
            self.client.disconnect()

    def _on_connect(self, client: mqtt.Client, _userdata: Any, _flags: Any, reason_code: Any, _properties: Any) -> None:
        if reason_code != 0:
            LOG.error("MQTT connection refused: %s", reason_code)
            return
        self.connected = True
        gateway_topic = (
            f"{self.settings.mqtt_topic_prefix}/"
            f"{self.settings.mqtt_site_id}/{self.settings.mqtt_gateway_id}"
        )
        client.subscribe(f"{gateway_topic}/telemetry", qos=1)
        client.subscribe(f"{gateway_topic}/alerts", qos=1)
        client.subscribe("home/v1/+/+/+/telemetry/+/+", qos=1)
        client.subscribe("home/v1/+/+/+/state/#", qos=1)
        LOG.info(
            "Subscribed to aggregate and per-sensor telemetry, alerts, and device state"
        )

    def _on_disconnect(self, _client: mqtt.Client, _userdata: Any, _disconnect_flags: Any, reason_code: Any, _properties: Any) -> None:
        self.connected = False
        LOG.warning("MQTT disconnected: %s", reason_code)

    def _on_message(self, _client: mqtt.Client, _userdata: Any, message: mqtt.MQTTMessage) -> None:
        try:
            topic = message.topic
            if topic.endswith("/telemetry"):
                payload = TelemetryPayload.model_validate_json(message.payload).model_dump(
                    mode="json", exclude_none=True
                )
                event = self._store_telemetry(payload)
            elif topic.endswith("/alerts"):
                payload = AlertPayload.model_validate_json(message.payload).model_dump(
                    mode="json", exclude_none=True
                )
                event = self._store_alert(payload)
            elif topic.startswith("home/v1/") and "/state/" in topic:
                payload = EspStatePayload.model_validate_json(message.payload).model_dump(
                    mode="json", exclude_none=True
                )
                event = self._store_esp_state(topic, payload)
            elif topic.startswith("home/v1/") and "/telemetry/" in topic:
                device_id, sensor_type = parse_home_sensor_topic(topic)
                payload = normalize_esp_sensor_payload(
                    message.payload,
                    device_id=device_id,
                    sensor_type=sensor_type,
                    gateway_id=self.settings.mqtt_gateway_id,
                )
                event = self._store_telemetry(payload, device_kind="esp32")
            else:
                return
            asyncio.run_coroutine_threadsafe(self.websocket_manager.broadcast(event), self.event_loop)
        except Exception:
            LOG.exception("Failed to handle MQTT message on %s", message.topic)

    def _store_telemetry(
        self,
        payload: dict[str, Any],
        *,
        device_kind: str = "stm32",
    ) -> dict[str, Any]:
        device_id = str(payload["device_id"])
        gateway_id = str(payload["gateway_id"])
        raw_time = payload.get("timestamp")
        measured_at = datetime.fromisoformat(raw_time.replace("Z", "+00:00")) if raw_time else datetime.now(UTC)
        if measured_at.tzinfo is None:
            measured_at = measured_at.replace(tzinfo=UTC)
        values = payload.get("values")
        if not isinstance(values, dict):
            raise ValueError("Telemetry values must be an object")
        values = dict(values)
        # ``light`` was the legacy key for illuminance readings. Persist one
        # canonical sensor type only; if both keys arrive, trust illuminance.
        if "light" in values:
            values.setdefault("illuminance", values["light"])
            del values["light"]
        payload["values"] = values
        actuators = payload.get("actuators", {})
        if not isinstance(actuators, dict):
            raise ValueError("Telemetry actuators must be an object")
        with SessionLocal() as db:
            device = db.get(Device, device_id)
            if device is None:
                device = Device(
                    id=device_id,
                    gateway_id=gateway_id,
                    name=device_id,
                    kind=device_kind,
                )
                db.add(device)
            device.gateway_id = gateway_id
            device.kind = device_kind
            device.is_online = True
            device.last_seen_at = measured_at
            if isinstance(actuators.get("fan"), bool):
                device.fan_state = actuators["fan"]
            if isinstance(actuators.get("light"), bool):
                device.light_state = actuators["light"]
            db.flush()
            readings = [
                {
                    "time": measured_at,
                    "device_id": device_id,
                    "sensor_type": str(sensor_type),
                    "value": float(value),
                }
                for sensor_type, value in values.items()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            ]
            if readings:
                db.execute(
                    pg_insert(SensorReading)
                    .values(readings)
                    .on_conflict_do_nothing(
                        index_elements=[
                            SensorReading.time,
                            SensorReading.device_id,
                            SensorReading.sensor_type,
                        ]
                    )
                )
            command_id = payload.get("command_id")
            command_status = payload.get("command_status")
            if command_id and command_status:
                command = db.get(DeviceCommand, command_id)
                if (
                    command is not None
                    and command.device_id == device_id
                    and command.status == "accepted"
                ):
                    command.status = command_status
                    command.error = payload.get("command_error")
                    command.completed_at = datetime.now(UTC)
            db.commit()
        return {"event": "telemetry", "data": payload}

    def _store_esp_state(self, topic: str, payload: dict[str, Any]) -> dict[str, Any]:
        device_id, state_path = parse_home_state_topic(topic)
        raw_time = payload.get("timestamp")
        measured_at = (
            datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
            if raw_time
            else datetime.now(UTC)
        )
        if measured_at.tzinfo is None:
            measured_at = measured_at.replace(tzinfo=UTC)

        expected_target = "fan" if state_path == "fan" else "light"
        if state_path == "led/mode":
            expected_target = "light_mode"
        actual_state = coerce_switch_state(payload)
        actuators: dict[str, bool] = {}
        if actual_state is not None and expected_target in {"fan", "light"}:
            actuators[expected_target] = actual_state

        command_id = payload.get("command_id")
        command_status = payload.get("command_status")
        with SessionLocal() as db:
            device = db.get(Device, device_id)
            if device is None:
                device = Device(
                    id=device_id,
                    gateway_id=self.settings.mqtt_gateway_id,
                    name=device_id,
                    kind="esp32",
                )
                db.add(device)
            device.kind = "esp32"
            device.is_online = True
            device.last_seen_at = measured_at
            if "fan" in actuators:
                device.fan_state = actuators["fan"]
            if "light" in actuators:
                device.light_state = actuators["light"]

            if command_id and command_status:
                command = db.get(DeviceCommand, command_id)
                if (
                    command is not None
                    and command.device_id == device_id
                    and command.target == expected_target
                    and command.status == "accepted"
                ):
                    command.status = command_status
                    command.error = payload.get("command_error")
                    command.completed_at = datetime.now(UTC)
            db.commit()

        event_data: dict[str, Any] = {
            "device_id": device_id,
            "gateway_id": self.settings.mqtt_gateway_id,
            "timestamp": measured_at.isoformat(),
            "values": {},
            "actuators": actuators,
        }
        for key in ("command_id", "command_status", "command_error", "mode", "auto_mode"):
            if key in payload:
                event_data[key] = payload[key]
        return {"event": "telemetry", "data": event_data}

    def _store_alert(self, payload: dict[str, Any]) -> dict[str, Any]:
        with SessionLocal() as db:
            alert = Alert(
                device_id=payload.get("device_id"),
                alert_type=str(payload.get("type", "unknown")),
                severity=str(payload.get("severity", "warning")),
                message=str(payload.get("message", "Alert received from gateway")),
            )
            db.add(alert)
            db.commit()
            db.refresh(alert)
            event = {
                "event": "alert",
                "data": {"id": alert.id, "device_id": alert.device_id, "type": alert.alert_type,
                         "severity": alert.severity, "message": alert.message, "created_at": alert.created_at.isoformat()},
            }
        return event

    def publish_command(self, device: Device, command: dict[str, Any]) -> bool:
        if not self.client or not self.connected:
            return False
        payload = {**command, "device_id": device.id, "timestamp": datetime.now(UTC).isoformat(), "source": "cloud_api"}
        topic = f"{self.settings.mqtt_topic_prefix}/{self.settings.mqtt_site_id}/{device.gateway_id}/command"
        result = self.client.publish(topic, json.dumps(payload), qos=1)
        return result.rc == mqtt.MQTT_ERR_SUCCESS
