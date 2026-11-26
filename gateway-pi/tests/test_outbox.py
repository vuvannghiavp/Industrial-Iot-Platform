import importlib.util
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
