from typing import Optional

from modules.common.component_setup import ComponentSetup
from helpermodules.auto_str import auto_str
from ..vendor import vendor_descriptor


@auto_str
class E3dcConfiguration:
    def __init__(self, modbus_id: int = 1, address: str = None, port: int = 502):
        self.modbus_id = modbus_id
        self.address = address
        self.port = port


@auto_str
class E3dc:
    def __init__(self,
                 name: str = "E3DC",
                 type: str = "e3dc",
                 id: int = 0,
                 configuration: E3dcConfiguration = None) -> None:
        self.name = name
        self.type = type
        self.vendor = vendor_descriptor.configuration_factory().type
        self.id = id
        self.configuration = configuration or E3dcConfiguration()


@auto_str
class E3dcBatConfiguration:
    def __init__(self,
                 portal_username: Optional[str] = None,
                 portal_password: Optional[str] = None,
                 rscp_key: Optional[str] = None) -> None:
        # Nur für die aktive Speichersteuerung benötigt. Ohne sie wird der Speicher weiterhin per
        # Modbus ausgelesen, kann aber nicht aktiv gesteuert werden.
        # portal_username/portal_password: Zugangsdaten des E3DC-Portal-Accounts (auch für die lokale
        # RSCP-Verbindung zur Authentifizierung nötig).
        # rscp_key: lokaler RSCP-Verschlüsselungscode, in den E3DC-Einstellungen unter
        # "Hauptgerät -> Personalisieren -> RSCP-Passwort" vergeben.
        self.portal_username = portal_username
        self.portal_password = portal_password
        self.rscp_key = rscp_key


@auto_str
class E3dcBatSetup(ComponentSetup[E3dcBatConfiguration]):
    def __init__(self,
                 name: str = "E3DC Speicher",
                 type: str = "bat",
                 id: int = 0,
                 configuration: E3dcBatConfiguration = None,
                 **kwargs) -> None:
        super().__init__(name, type, id, configuration
                         or E3dcBatConfiguration(), **kwargs)


@auto_str
class E3dcCounterConfiguration:
    def __init__(self) -> None:
        pass


@auto_str
class E3dcCounterSetup(ComponentSetup[E3dcCounterConfiguration]):
    def __init__(self,
                 name: str = "E3DC Zähler",
                 type: str = "counter",
                 id: int = 0,
                 configuration: E3dcCounterConfiguration = None,
                 **kwargs) -> None:
        super().__init__(name, type, id, configuration or
                         E3dcCounterConfiguration(), **kwargs)


@auto_str
class E3dcInverterConfiguration:
    def __init__(self) -> None:
        self.inverter_reports_pv_power = True


@auto_str
class E3dcInverterSetup(ComponentSetup[E3dcInverterConfiguration]):
    def __init__(self,
                 name: str = "E3DC Wechselrichter",
                 type: str = "inverter",
                 id: int = 0,
                 configuration: E3dcInverterConfiguration = None,
                 **kwargs) -> None:
        super().__init__(name, type, id, configuration or E3dcInverterConfiguration(), **kwargs)


@auto_str
class E3dcExternalInverterConfiguration:
    def __init__(self) -> None:
        pass


@auto_str
class E3dcExternalInverterSetup(ComponentSetup[E3dcExternalInverterConfiguration]):
    def __init__(self,
                 name: str = "E3DC externer Wechselrichter",
                 type: str = "external_inverter",
                 id: int = 0,
                 configuration: E3dcExternalInverterConfiguration = None,
                 **kwargs) -> None:
        super().__init__(name, type, id, configuration or E3dcExternalInverterConfiguration(), **kwargs)
