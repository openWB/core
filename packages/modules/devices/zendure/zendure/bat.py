#!/usr/bin/env python3
import logging
from typing import Optional

from control.bat import Set as SetPoint
from modules.common import req
from modules.common.component_type import ComponentDescriptor
from modules.devices.generic.json.bat import JsonBat
from modules.devices.zendure.zendure.config import Zendure, ZendureBatSetup

log = logging.getLogger(__name__)


class ZendureBat(JsonBat):
    def initialize(self) -> None:
        super().initialize()
        device_config: Zendure = self.kwargs["device_config"]
        self.serial: Optional[str] = device_config.configuration.serial or None
        self.write_url = device_config.configuration.url.rsplit("/", 1)[0] + "/write"
        self.last_mode: Optional[str] = "Undefined"

    def _write(self, smart_mode: int, ac_mode: int, output_limit: int, input_limit: int) -> None:
        req.get_http_session().post(self.write_url, json={
            "sn": self.serial,
            "properties": {
                "smartMode": smart_mode,
                "acMode": ac_mode,
                "outputLimit": output_limit,
                "inputLimit": input_limit,
            }
        }, timeout=5)

    def set_power_limit(self, setpoint: SetPoint) -> None:
        if setpoint.power_limit is None:
            # smartMode 0 wird dauerhaft im Gerät gespeichert, daher nur beim Wechsel senden.
            if self.last_mode is not None:
                log.debug("Keine Batteriesteuerung, Selbstregelung durch den Speicher")
                self._write(smart_mode=0, ac_mode=2, output_limit=0, input_limit=0)
                self.last_mode = None
            return
        power_limit = int(setpoint.power_limit)
        if power_limit > 0:
            log.debug(f"Aktive Batteriesteuerung: Laden mit {power_limit} W")
            self._write(smart_mode=1, ac_mode=1, output_limit=0, input_limit=power_limit)
        elif power_limit < 0:
            log.debug(f"Aktive Batteriesteuerung: Entladen mit {-power_limit} W")
            self._write(smart_mode=1, ac_mode=2, output_limit=-power_limit, input_limit=0)
        else:
            log.debug("Aktive Batteriesteuerung: Entladung gesperrt")
            self._write(smart_mode=1, ac_mode=2, output_limit=0, input_limit=0)
        self.last_mode = "limited"

    def power_limit_controllable(self) -> bool:
        return bool(self.serial)


component_descriptor = ComponentDescriptor(configuration_factory=ZendureBatSetup)
