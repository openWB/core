from typing import Any, Dict

from modules.common import req
from modules.common.component_state import ConsumerState


class ProSocketApi:
    def __init__(self) -> None:
        self.session = req.get_http_session()

    def get_status(self, host: str) -> Dict[str, Any]:
        return self.session.get(f"http://{host}/socket.php").json()

    def get_values(self, host: str) -> ConsumerState:
        status = self.get_status(host)
        return self.parse_values(status)

    @staticmethod
    def parse_values(status: Dict[str, Any]) -> ConsumerState:
        if not status["socket_available"]:
            raise ValueError("In der ausgewählten openWB Pro ist keine Steckdose verbaut.")
        return ConsumerState(
            power=status["power"],
            powers=[status["power"], 0, 0],
            currents=[status["current"], 0, 0],
            voltages=[status["voltage"], 0, 0],
            imported=status["energy"],
            exported=0,
            state=status["socket_is_on"],
        )

    def set_state(self, host: str, state: bool) -> None:
        self.session.post(f"http://{host}/socket.php", data={"socket_switch_on": int(state)})
