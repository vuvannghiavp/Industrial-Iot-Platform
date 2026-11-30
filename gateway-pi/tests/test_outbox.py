import importlib.util
import json
import queue
import sys
import types
from pathlib import Path


def load_gateway_module():
    gpio = types.ModuleType("RPi.GPIO")
    gpio.BCM = 1
    gpio.OUT = 1
    gpio.LOW = 0
    gpio.HIGH = 1
    gpio.setwarnings = lambda *_: None
    gpio.setmode = lambda *_: None
    gpio.setup = lambda *_args, **_kwargs: None
    gpio.output = lambda *_: None
    gpio.cleanup = lambda: None
    rpi = types.ModuleType("RPi")
    rpi.GPIO = gpio
    sys.modules.setdefault("RPi", rpi)
    sys.modules.setdefault("RPi.GPIO", gpio)

    try:
        import pymodbus.client  # noqa: F401
    except ImportError:
        pymodbus = types.ModuleType("pymodbus")
        pymodbus_client = types.ModuleType("pymodbus.client")
        pymodbus_exceptions = types.ModuleType("pymodbus.exceptions")
        pymodbus_client.ModbusSerialClient = type("ModbusSerialClient", (), {})
        pymodbus_exceptions.ModbusException = type("ModbusException", (Exception,), {})
        sys.modules["pymodbus"] = pymodbus
        sys.modules["pymodbus.client"] = pymodbus_client
        sys.modules["pymodbus.exceptions"] = pymodbus_exceptions

    module_path = Path(__file__).resolve().parents[1] / "serial_to_mqtt.py"
    spec = importlib.util.spec_from_file_location("gateway_serial_to_mqtt", module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_outbox_atomically_moves_samples_to_fifo(tmp_path: Path) -> None:
    gateway = load_gateway_module()
    outbox = gateway.TelemetryOutbox(tmp_path / "outbox.sqlite3")
    outbox.save_sample({"temperature": 25.0})
    outbox.save_sample({"temperature": 27.0})
    assert len(outbox.load_samples()) == 2

    outbox.enqueue_batch(
        "smarthome/home/gateway/telemetry",
        '{"temperature":26}',
        extra_messages=[("home/v1/user/room/device/telemetry/temp/temperature", "{}")],
    )
    assert outbox.load_samples() == []
    first = outbox.oldest()
    assert first is not None
    assert first[1] == "smarthome/home/gateway/telemetry"
    outbox.delete(first[0])
    second = outbox.oldest()
    assert second is not None
    assert second[1].startswith("home/v1/")


class FakeModbusResponse:
    def __init__(self, registers: list[int]) -> None:
        self.registers = registers

    def isError(self) -> bool:
        return False


class FakeModbus:
    def __init__(self, *, ignore_writes: bool = False) -> None:
        self.writes: list[tuple[int, int]] = []
        self.actuators = {4: 1, 5: 0}
        self.ignore_writes = ignore_writes

    def read_holding_registers(
        self,
        *,
        address: int,
        count: int,
        device_id: int,
    ) -> FakeModbusResponse:
        assert device_id == 1
        if address == 0 and count == 4:
            return FakeModbusResponse([0xFFF6, 650, 123, 1])
        if address == 4 and count == 2:
            return FakeModbusResponse([self.actuators[4], self.actuators[5]])
        raise AssertionError(f"Unexpected register read: {address=}, {count=}")

    def write_register(
        self,
        *,
        address: int,
        value: int,
        device_id: int,
    ) -> FakeModbusResponse:
        assert device_id == 1
        self.writes.append((address, value))
        if not self.ignore_writes:
            self.actuators[address] = value
        return FakeModbusResponse([])


def test_gateway_reads_stm32_holding_registers() -> None:
    gateway_module = load_gateway_module()
    collector = object.__new__(gateway_module.GatewayCollector)
    collector.modbus = FakeModbus()

    assert collector.read_sample() == {
        "temperature": -1.0,
        "humidity": 65.0,
        "illuminance": 123.0,
        "motion": 1.0,
    }
    assert collector.read_actuator_states() == {"fan": False, "light": True}


def test_gateway_accepts_esp_light_control_topic_as_modbus_register_command(
    monkeypatch,
) -> None:
    gateway_module = load_gateway_module()
    monkeypatch.setattr(
        gateway_module,
        "HOME_DEVICE_TOPIC",
        "home/v1/7/bedroom/stm32-bedroom-01",
    )
    collector = object.__new__(gateway_module.GatewayCollector)
    collector.commands = queue.Queue()
    message = types.SimpleNamespace(
        topic="home/v1/7/bedroom/stm32-bedroom-01/command/led/control",
        payload=json.dumps(
            {"state": True, "command_id": "a" * 32}
        ).encode(),
    )

    collector._on_mqtt_message(None, None, message)

    assert collector.commands.get_nowait() == {
        "action": "turn_on",
        "target": "light",
        "command_id": "a" * 32,
    }


def test_gateway_writes_stm32_actuator_holding_register() -> None:
    gateway_module = load_gateway_module()
    collector = object.__new__(gateway_module.GatewayCollector)
    collector.modbus = FakeModbus()
    collector.actuator_states = {}
    published: list[tuple[dict[str, bool], dict[str, str | None]]] = []

    def publish(states, **kwargs):
        published.append((states, kwargs))
        return True

    collector.publish_actuator_states = publish
    collector.handle_command(
        {"action": "turn_on", "target": "fan", "command_id": "a" * 32}
    )

    assert collector.modbus.writes == [(5, 1)]
    assert published == [
        (
            {"fan": True, "light": True},
            {"command_id": "a" * 32, "command_status": "confirmed"},
        )
    ]


def test_gateway_does_not_confirm_command_when_register_readback_disagrees() -> None:
    gateway_module = load_gateway_module()
    collector = object.__new__(gateway_module.GatewayCollector)
    collector.modbus = FakeModbus(ignore_writes=True)
    collector.actuator_states = {}
    published: list[tuple[dict[str, bool], dict[str, str | None]]] = []

    def publish(states, **kwargs):
        published.append((states, kwargs))
        return True

    collector.publish_actuator_states = publish
    collector.handle_command(
        {"action": "turn_on", "target": "fan", "command_id": "a" * 32}
    )

    assert published[-1][1]["command_status"] == "failed"
    assert published[-1][1]["command_error"] == (
        "Read-back state did not match the requested value"
    )
