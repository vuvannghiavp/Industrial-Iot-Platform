import pytest
from fastapi import HTTPException

from app.api.v1.devices import set_light_mode
from app.schemas.device import DeviceLightModeCommand


class FakeDatabase:
    def get(self, _model, _device_id):
        return type("DeviceRecord", (), {"kind": "stm32"})()


def test_light_mode_is_rejected_for_stm32_devices() -> None:
    with pytest.raises(HTTPException) as error:
        set_light_mode(
            "stm32-bedroom-01",
            DeviceLightModeCommand(mode="auto"),
            request=None,
            current_user=None,
            db=FakeDatabase(),
        )

    assert error.value.status_code == 409
