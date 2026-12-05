"""Collect Modbus telemetry and execute MQTT commands on one RS485 master."""
from __future__ import annotations

import json
import logging
import os
import queue
import signal
import sqlite3
import statistics
import threading
import time
import uuid
from collections import defaultdict
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

import RPi.GPIO as GPIO
import paho.mqtt.client as mqtt
from pymodbus.client import ModbusSerialClient
from pymodbus.exceptions import ModbusException

LOG = logging.getLogger("serial_to_mqtt")

SERIAL_PORT = os.getenv("RS485_PORT", "/dev/ttyAMA0")
BAUDRATE = int(os.getenv("RS485_BAUDRATE", "9600"))
SLAVE_ID = int(os.getenv("MODBUS_SLAVE_ID", "1"))
POLL_SECONDS = float(os.getenv("POLL_SECONDS", "2"))
SAMPLES_PER_AGGREGATE = 10
RS485_DIRECTION_DELAY_SECONDS = float(os.getenv("RS485_DIRECTION_DELAY_SECONDS", "0.001"))
DE_RE_PIN = int(os.getenv("RS485_DE_RE_PIN", "17"))  # GPIO điều khiển DE/RE của MAX485 (bên Pi)
MQTT_HOST = os.getenv("LOCAL_MQTT_HOST", "127.0.0.1")
MQTT_PORT = int(os.getenv("LOCAL_MQTT_PORT", "1883"))
USER_ID = os.getenv("USER_ID", "")
ROOM_ID = os.getenv("ROOM_ID", "")
MQTT_USERNAME = USER_ID
MQTT_PASSWORD = os.getenv("LOCAL_MQTT_PASSWORD", "")
SITE_ID = os.getenv("SITE_ID", "home-01")
GATEWAY_ID = os.getenv("GATEWAY_ID", "pi-gateway-01")
DEVICE_ID = os.getenv("DEVICE_ID", "")
HOME_DEVICE_TOPIC = f"home/v1/{USER_ID}/{ROOM_ID}/{DEVICE_ID}"
TELEMETRY_TOPIC = f"{HOME_DEVICE_TOPIC}/telemetry"
STATE_TOPIC = f"{HOME_DEVICE_TOPIC}/state"
COMMAND_TOPIC = f"{HOME_DEVICE_TOPIC}/command/#"
CLOUD_TELEMETRY_TOPIC = f"smarthome/{SITE_ID}/{GATEWAY_ID}/telemetry"
OUTBOX_PATH = Path(os.getenv(
    "GATEWAY_OUTBOX_PATH",
    str(Path(__file__).resolve().parent / "data" / "telemetry-outbox.sqlite3"),
))

REGISTER_MAP: dict[str, tuple[int, float]] = {
    "temperature": (0, 0.1),
    "humidity": (1, 0.1),
    "illuminance": (2, 1.0),
    "motion": (3, 1.0),
}
SENSOR_STATUS_REGISTER = 6
SENSOR_STATUS_DHT22_OK = 1 << 0
SENSOR_STATUS_BH1750_OK = 1 << 1
SENSOR_STATUS_MOTION_READY = 1 << 4
ACTUATOR_REGISTER_MAP = {"fan": 5, "light": 4}
SENSOR_TOPIC_MAP = {
    "temperature": (
        os.getenv("TEMPERATURE_SENSOR_ID", "temperature-01"),
        "temperature",
        "Cel",
    ),
    "humidity": (
        os.getenv("HUMIDITY_SENSOR_ID", "humidity-01"),
        "humidity",
        "%",
    ),
    "illuminance": (
        os.getenv("ILLUMINANCE_SENSOR_ID", "illuminance-01"),
        "illuminance",
        "lx",
    ),
    "motion": (
        os.getenv("MOTION_SENSOR_ID", "motion-01"),
        "occupancy",
        "bool",
    ),
}


class DirectionControlledModbusSerialClient(ModbusSerialClient):
    """Toggle an external RS485 DE/RE pin around each UART write.

    ``ModbusSerialClient`` sends a request and then blocks while waiting for the
    slave response. Toggling the pin around the higher-level read/write calls
    would keep the receiver disabled during that response. Overriding ``send``
    switches to receive mode before PyModbus calls ``recv``.
    """

    def __init__(
        self,
        *args: Any,
        set_tx_mode: Callable[[], None],
        set_rx_mode: Callable[[], None],
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._set_tx_mode = set_tx_mode
        self._set_rx_mode = set_rx_mode

    def send(self, request: bytes, addr: tuple | None = None) -> int:
        self._set_tx_mode()
        try:
            sent = super().send(request, addr)
            # write() can return before the UART shift register is empty.
            # Flush before releasing DE so the final frame byte is not cut off.
            if self.socket is not None:
                self.socket.flush()
            return sent
        finally:
            self._set_rx_mode()


class TelemetryOutbox:
    """Small durable FIFO so telemetry survives gateway/broker interruptions."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with closing(self._connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS telemetry_outbox (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    topic TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS pending_samples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    sample_json TEXT NOT NULL
                )
                """
            )
            db.commit()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("PRAGMA synchronous=FULL")       # Ensure full durability of transactions
        return db

    def load_samples(self) -> list[dict[str, float]]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT sample_json FROM pending_samples ORDER BY id"
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def save_sample(self, sample: dict[str, float]) -> None:
        with closing(self._connect()) as db:
            with db:
                db.execute(
                    "INSERT INTO pending_samples (sample_json) VALUES (?)",
                    (json.dumps(sample, separators=(",", ":")),),
                )

    def enqueue_batch(
        self,
        topic: str,
        payload: str,
        extra_messages: list[tuple[str, str]] | None = None,
    ) -> None:
        with closing(self._connect()) as db:
            with db:
                db.execute(
                    "INSERT INTO telemetry_outbox (topic, payload, created_at) VALUES (?, ?, ?)",
                    (topic, payload, datetime.now(UTC).isoformat()),
                )
                if extra_messages:
                    db.executemany(
                        "INSERT INTO telemetry_outbox (topic, payload, created_at) VALUES (?, ?, ?)",
                        [
                            (extra_topic, extra_payload, datetime.now(UTC).isoformat())
                            for extra_topic, extra_payload in extra_messages
                        ],
                    )
                db.execute("DELETE FROM pending_samples")

    def enqueue_event(self, topic: str, payload: str) -> None:
        with closing(self._connect()) as db:
            with db:
                db.execute(
                    "INSERT INTO telemetry_outbox (topic, payload, created_at) VALUES (?, ?, ?)",
                    (topic, payload, datetime.now(UTC).isoformat()),
                )

    def enqueue_events(self, messages: list[tuple[str, str]]) -> None:
        with closing(self._connect()) as db:
            with db:
                db.executemany(
                    "INSERT INTO telemetry_outbox (topic, payload, created_at) VALUES (?, ?, ?)",
                    [
                        (topic, payload, datetime.now(UTC).isoformat())
                        for topic, payload in messages
                    ],
                )

    def oldest(self) -> tuple[int, str, str] | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT id, topic, payload FROM telemetry_outbox ORDER BY id LIMIT 1"
            ).fetchone()
        return row

    def delete(self, message_id: int) -> None:
        with closing(self._connect()) as db:
            with db:
                db.execute("DELETE FROM telemetry_outbox WHERE id = ?", (message_id,))


class GatewayCollector:
    def __init__(self) -> None:
        if not MQTT_USERNAME or not MQTT_PASSWORD:
            raise ValueError("USER_ID and LOCAL_MQTT_PASSWORD must be configured")
        if (
            not USER_ID.isascii()
            or not USER_ID.isdecimal()
            or int(USER_ID) <= 0
            or str(int(USER_ID)) != USER_ID
        ):
            raise ValueError("USER_ID must be the positive numeric backend user ID")
        topic_ids = {
            "USER_ID": USER_ID,
            "ROOM_ID": ROOM_ID,
            "DEVICE_ID": DEVICE_ID,
            "SITE_ID": SITE_ID,
            "GATEWAY_ID": GATEWAY_ID,
            **{
                f"{sensor_type.upper()}_SENSOR_ID": sensor_config[0]
                for sensor_type, sensor_config in SENSOR_TOPIC_MAP.items()
            },
        }
        for name, topic_id in topic_ids.items():
            if not topic_id or any(
                not ("a" <= character <= "z" or "0" <= character <= "9" or character == "-")
                for character in topic_id
            ):
                raise ValueError(f"{name} must contain only lowercase letters, digits, and hyphens")

        self.running = True
        self.stop_event = threading.Event()
        self.commands: queue.Queue[dict[str, str]] = queue.Queue(maxsize=100)
        self.outbox = TelemetryOutbox(OUTBOX_PATH)
        self.samples = self.outbox.load_samples()
        self.actuator_states: dict[str, bool] = {}

        # Khởi tạo GPIO cho MAX485 DE/RE (chân 11 / GPIO17 mặc định)
        GPIO.setwarnings(False)
        GPIO.setmode(GPIO.BCM)
        GPIO.setup(DE_RE_PIN, GPIO.OUT, initial=GPIO.LOW)  # Mặc định ở chế độ NHẬN
        self.de_re_pin = DE_RE_PIN

        self.modbus = DirectionControlledModbusSerialClient(
            port=SERIAL_PORT,
            baudrate=BAUDRATE,
            parity="E",
            stopbits=1,
            bytesize=8,
            timeout=1,
            set_tx_mode=self._set_tx_mode,
            set_rx_mode=self._set_rx_mode,
        )
        self.mqtt = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"{GATEWAY_ID}-collector",
            clean_session=False,
        )
        self.mqtt.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)
        self.mqtt.reconnect_delay_set(min_delay=1, max_delay=60)
        self.mqtt.on_connect = self._on_mqtt_connect
        self.mqtt.on_disconnect = self._on_mqtt_disconnect
        self.mqtt.on_message = self._on_mqtt_message

    def _set_tx_mode(self) -> None:
        """Chuyển MAX485 sang chế độ GỬI (Transmit): DE=CAO, /RE=CAO (nối chung)."""
        GPIO.output(self.de_re_pin, GPIO.HIGH)
        time.sleep(RS485_DIRECTION_DELAY_SECONDS)

    def _set_rx_mode(self) -> None:
        """Chuyển MAX485 về chế độ NHẬN (Receive): DE=THẤP, /RE=THẤP."""
        GPIO.output(self.de_re_pin, GPIO.LOW)
        time.sleep(RS485_DIRECTION_DELAY_SECONDS)

    def _on_mqtt_connect(
        self,
        client: mqtt.Client,
        _userdata: Any,
        _flags: Any,
        reason_code: Any,
        _properties: Any,
    ) -> None:
        if reason_code != 0:
            LOG.error("Local Mosquitto connection refused: %s", reason_code)
            return
        result, _message_id = client.subscribe(COMMAND_TOPIC, qos=1)
        if result != mqtt.MQTT_ERR_SUCCESS:
            LOG.error("Could not subscribe to command topic %s, rc=%s", COMMAND_TOPIC, result)
            return
        LOG.info("Connected to local Mosquitto; subscribed to %s", COMMAND_TOPIC)

    def _on_mqtt_disconnect(
        self,
        _client: mqtt.Client,
        _userdata: Any,
        _disconnect_flags: Any,
        reason_code: Any,
        _properties: Any,
    ) -> None:
        LOG.warning("Disconnected from local Mosquitto: %s", reason_code)

    def _on_mqtt_message(
        self,
        _client: mqtt.Client,
        _userdata: Any,
        message: mqtt.MQTTMessage,
    ) -> None:
        try:
            topic_prefix = f"{HOME_DEVICE_TOPIC}/command/"
            if not message.topic.startswith(topic_prefix):
                LOG.warning("Ignoring command on unexpected topic %s", message.topic)
                return
            command_path = message.topic[len(topic_prefix):]
            if command_path == "led/control":
                topic_target = "light"
            elif command_path in ACTUATOR_REGISTER_MAP:
                topic_target = command_path
            else:
                LOG.warning("Ignoring command for unsupported target on %s", message.topic)
                return
            payload = json.loads(message.payload.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Command payload must be a JSON object")
            if command_path == "led/control":
                state = payload.get("state")
                if type(state) is not bool:
                    raise ValueError("LED control state must be a boolean")
                action = "turn_on" if state else "turn_off"
            else:
                action = payload.get("action")
            target = payload.get("target", topic_target)
            if (
                not isinstance(action, str)
                or action not in {"turn_on", "turn_off"}
                or not isinstance(target, str)
                or target not in ACTUATOR_REGISTER_MAP
                or target != topic_target
            ):
                raise ValueError("Unsupported command action or target")
            device_id = payload.get("device_id")
            if device_id is not None and device_id != DEVICE_ID:
                LOG.warning("Ignoring command for another device: %s", device_id)
                return
            command_id = payload.get("command_id")
            if command_id is not None and not (
                isinstance(command_id, str)
                and len(command_id) == 32
                and all(character in "0123456789abcdef" for character in command_id)
            ):
                raise ValueError("Command ID must be a 32-character lowercase hex value")
            self.commands.put_nowait(
                {"action": action, "target": target, "command_id": command_id or ""}
            )
        except queue.Full:
            LOG.error("Command queue is full; command on %s was rejected", message.topic)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            LOG.warning("Ignoring invalid command on %s: %s", message.topic, exc)

    def read_sample(self) -> dict[str, float] | None:
        response = self.modbus.read_holding_registers(
            address=0, count=SENSOR_STATUS_REGISTER + 1, device_id=SLAVE_ID
        )
        if response.isError():
            LOG.warning("Modbus read failed: %s", response)
            return None
        if len(response.registers) != SENSOR_STATUS_REGISTER + 1:
            LOG.warning(
                "Modbus returned %s registers; expected %s",
                len(response.registers),
                SENSOR_STATUS_REGISTER + 1,
            )
            return None

        status = response.registers[SENSOR_STATUS_REGISTER]
        sample: dict[str, float] = {}
        for sensor_type, (register, scale) in REGISTER_MAP.items():
            if sensor_type in ("temperature", "humidity") and not (
                status & SENSOR_STATUS_DHT22_OK
            ):
                continue
            if sensor_type == "illuminance" and not (
                status & SENSOR_STATUS_BH1750_OK
            ):
                continue
            if sensor_type == "motion" and not (
                status & SENSOR_STATUS_MOTION_READY
            ):
                continue
            raw = response.registers[register]
            if sensor_type == "temperature" and raw >= 0x8000:
                raw -= 0x10000
            sample[sensor_type] = raw * scale

        invalid_sensors = []
        if not (status & SENSOR_STATUS_DHT22_OK):
            invalid_sensors.extend(("temperature", "humidity"))
        if not (status & SENSOR_STATUS_BH1750_OK):
            invalid_sensors.append("illuminance")
        if not (status & SENSOR_STATUS_MOTION_READY):
            invalid_sensors.append("motion (startup)")
        if invalid_sensors:
            LOG.warning(
                "Skipping invalid STM32 sensor readings: %s",
                ", ".join(invalid_sensors),
            )
        return sample or None

    def read_actuator_states(self) -> dict[str, bool] | None:
        register_start = min(ACTUATOR_REGISTER_MAP.values())
        response = self.modbus.read_holding_registers(
            address=register_start,
            count=len(ACTUATOR_REGISTER_MAP),
            device_id=SLAVE_ID,
        )
        if response.isError():
            LOG.warning("Modbus actuator register read failed: %s", response)
            return None
        if len(response.registers) < len(ACTUATOR_REGISTER_MAP):
            LOG.warning(
                "Modbus returned %s actuator registers; expected %s",
                len(response.registers),
                len(ACTUATOR_REGISTER_MAP),
            )
            return None
        if any(value not in (0, 1) for value in response.registers):
            LOG.warning("Modbus actuator registers must contain only 0 or 1")
            return None
        return {
            target: bool(response.registers[address - register_start])
            for target, address in ACTUATOR_REGISTER_MAP.items()
        }

    def publish_actuator_states(
        self,
        states: dict[str, bool],
        *,
        command_id: str | None = None,
        command_status: str | None = None,
        command_error: str | None = None,
    ) -> bool:
        payload = {
            "message_id": str(uuid.uuid4()),
            "site_id": SITE_ID,
            "gateway_id": GATEWAY_ID,
            "device_id": DEVICE_ID,
            "timestamp": datetime.now(UTC).isoformat(),
            "values": {},
            "actuators": states,
        }
        if command_id is not None:
            payload["command_id"] = command_id
        if command_status is not None:
            payload["command_status"] = command_status
        if command_error is not None:
            payload["command_error"] = command_error
        timestamp = payload["timestamp"]
        local_messages = [
            (
                f"{STATE_TOPIC}/{actuator_id}",
                json.dumps(
                    {
                        "value": state,
                        "unit": "bool",
                        "timestamp": timestamp,
                        "quality": "good",
                    },
                    separators=(",", ":"),
                ),
            )
            for actuator_id, state in states.items()
        ]
        try:
            self.outbox.enqueue_events(
                [(CLOUD_TELEMETRY_TOPIC, json.dumps(payload, separators=(",", ":")))]
                + local_messages
            )
        except sqlite3.Error:
            LOG.exception("Could not persist actuator state; it will be retried on the next poll")
            return False
        LOG.info(
            "Queued actuator states for %s (command=%s, status=%s): %s",
            DEVICE_ID,
            command_id,
            command_status,
            states,
        )
        return True

    def publish_average(self) -> None:
        buckets: dict[str, list[float]] = defaultdict(list)
        for sample in self.samples:
            for sensor_type, value in sample.items():
                buckets[sensor_type].append(value)
        averages = {
            key: (
                round(values[-1])
                if key == "motion"
                else round(statistics.fmean(values), 2)
            )
            for key, values in buckets.items()
        }
        payload = {
            "message_id": str(uuid.uuid4()),
            "site_id": SITE_ID,
            "gateway_id": GATEWAY_ID,
            "device_id": DEVICE_ID,
            "timestamp": datetime.now(UTC).isoformat(),
            "sample_count": len(self.samples),
            "values": averages,
            "actuators": self.actuator_states,
        }
        local_messages = []
        for sensor_type, value in averages.items():
            sensor_id, measurement, unit = SENSOR_TOPIC_MAP[sensor_type]
            local_topic = f"{TELEMETRY_TOPIC}/{sensor_id}/{measurement}"
            reading_value: float | bool = bool(value) if sensor_type == "motion" else value
            local_payload = {
                "value": reading_value,
                "unit": unit,
                "timestamp": payload["timestamp"],
                "quality": "good",
                "sample_count": len(buckets[sensor_type]),
            }
            local_messages.append(
                (local_topic, json.dumps(local_payload, separators=(",", ":")))
            )
        sample_count = len(self.samples)
        try:
            self.outbox.enqueue_batch(
                CLOUD_TELEMETRY_TOPIC,
                json.dumps(payload, separators=(",", ":")),
                extra_messages=local_messages,
            )
        except sqlite3.Error:
            LOG.exception("Could not persist telemetry; keeping the batch in memory")
            return
        self.samples.clear()
        LOG.info(
            "Persisted %s-sample average for cloud and local telemetry",
            sample_count,
        )

    def flush_outbox(self) -> None:
        if not self.mqtt.is_connected():
            return
        while self.mqtt.is_connected():
            entry = self.outbox.oldest()
            if entry is None:
                return
            message_id, topic, payload = entry
            result = self.mqtt.publish(topic, payload, qos=1)
            if result.rc != mqtt.MQTT_ERR_SUCCESS:
                LOG.warning("Telemetry publish could not be queued, rc=%s", result.rc)
                return
            try:
                result.wait_for_publish(timeout=2)
            except (RuntimeError, ValueError):
                LOG.exception("Waiting for telemetry PUBACK failed")
                return
            if not result.is_published():
                LOG.warning("No PUBACK for telemetry outbox item %s; will retry", message_id)
                return
            try:
                self.outbox.delete(message_id)
            except sqlite3.Error:
                LOG.exception("PUBACK received but could not remove outbox item %s", message_id)
                return
            LOG.info("Broker acknowledged telemetry outbox item %s", message_id)

    def handle_command(self, command: dict[str, str]) -> None:
        address = ACTUATOR_REGISTER_MAP[command["target"]]
        value = command["action"] == "turn_on"
        command_id = command["command_id"] or None
        try:
            response = self.modbus.write_register(
                address=address,
                value=int(value),
                device_id=SLAVE_ID,
            )
        except (OSError, RuntimeError, ModbusException) as exc:
            self.publish_actuator_states(
                self.actuator_states,
                command_id=command_id,
                command_status="failed",
                command_error=str(exc)[:500],
            )
            raise
        if response.isError():
            LOG.error("Modbus command failed for %s: %s", command["target"], response)
            self.publish_actuator_states(
                self.actuator_states,
                command_id=command_id,
                command_status="failed",
                command_error=str(response)[:500],
            )
            return
        LOG.info(
            "Executed %s for %s on Modbus holding register %s",
            command["action"],
            command["target"],
            address,
        )
        states = self.read_actuator_states()
        if states is None:
            LOG.error("Could not confirm actuator state after command for %s", command["target"])
            self.publish_actuator_states(
                self.actuator_states,
                command_id=command_id,
                command_status="failed",
                command_error="Could not read back actuator state",
            )
            return
        if states.get(command["target"]) is not value:
            LOG.error(
                "Actuator state did not match requested value for %s",
                command["target"],
            )
            self.publish_actuator_states(
                states,
                command_id=command_id,
                command_status="failed",
                command_error="Read-back state did not match the requested value",
            )
            return
        if self.publish_actuator_states(
            states,
            command_id=command_id,
            command_status="confirmed",
        ):
            self.actuator_states = states

    def run(self) -> None:
        self.mqtt.connect_async(MQTT_HOST, MQTT_PORT, keepalive=60)
        self.mqtt.loop_start()
        try:
            while self.running:
                try:
                    self.flush_outbox()
                except sqlite3.Error:
                    LOG.exception("Telemetry outbox database operation failed")
                try:
                    if not self.modbus.connected and not self.modbus.connect():
                        LOG.warning("Cannot connect to Modbus RTU at %s", SERIAL_PORT)
                        self.stop_event.wait(POLL_SECONDS)
                        continue
                    actual_states = self.read_actuator_states()
                    if actual_states is not None and actual_states != self.actuator_states:
                        if self.publish_actuator_states(actual_states):
                            self.actuator_states = actual_states
                    try:
                        command = self.commands.get_nowait()
                    except queue.Empty:
                        command = None
                    if command is not None:
                        self.handle_command(command)
                    elif len(self.samples) >= SAMPLES_PER_AGGREGATE:
                        self.publish_average()
                    else:
                        sample = self.read_sample()
                        if sample is not None:
                            self.outbox.save_sample(sample)
                            self.samples.append(sample)
                            if len(self.samples) >= SAMPLES_PER_AGGREGATE:
                                self.publish_average()
                except (OSError, RuntimeError, ModbusException) as exc:
                    LOG.exception("Gateway I/O operation failed: %s", exc)
                    self.modbus.close()
                except sqlite3.Error:
                    LOG.exception("Could not persist sampled telemetry")
                self.stop_event.wait(POLL_SECONDS)
        finally:
            self.modbus.close()
            self.mqtt.disconnect()
            self.mqtt.loop_stop()
            GPIO.cleanup()

    def stop(self) -> None:
        self.running = False
        self.stop_event.set()


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    collector = GatewayCollector()
    signal.signal(signal.SIGINT, lambda *_: collector.stop())
    signal.signal(signal.SIGTERM, lambda *_: collector.stop())
    collector.run()

#######################test
if __name__ == "__main__":
    main()
