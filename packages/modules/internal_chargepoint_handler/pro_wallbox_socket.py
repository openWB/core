from typing import Optional

from helpermodules.pub import Pub
from modules.common.component_context import SingleComponentUpdateContext
from modules.common.component_state import ConsumerState
from modules.common.fault_state_level import FaultStateLevel
from modules.common.pro_socket import ProSocketApi
from modules.internal_chargepoint_handler.wallbox_socket import WallboxSocketModule
from modules.internal_chargepoint_handler.wallbox_socket_config import WallboxSocket


class ProWallboxSocketModule(WallboxSocketModule):
    HOST = "192.168.192.50"

    def __init__(self, wallbox_socket: WallboxSocket) -> None:
        self._init_state(wallbox_socket)
        self.api = ProSocketApi()
        self.available: Optional[bool] = None
        self.current_state: Optional[bool] = None

    def request_state(self, last_tag: Optional[str]) -> ConsumerState:
        self.current_state = None
        status = self.api.get_status(self.HOST)
        self.available = status["socket_available"]
        Pub().pub("openWB/internal_socket/data/detected", self.available)
        if not self.available:
            return ConsumerState(
                power=0, currents=[0]*3, powers=[0]*3, state=False,
                imported=self.old_wallbox_socket_state.imported, exported=self.old_wallbox_socket_state.exported)
        state = self.api.parse_values(status)
        self.current_state = state.state
        state.rfid = last_tag
        return state

    def set_state(self, state: bool) -> None:
        if self.fault_state.fault_state == FaultStateLevel.ERROR:
            state = False
        if self.available is False:
            return
        if self.current_state == state:
            return
        with SingleComponentUpdateContext(self.fault_state, update_always=False):
            with self.client_error_context:
                self.api.set_state(self.HOST, state)
                self.current_state = state
