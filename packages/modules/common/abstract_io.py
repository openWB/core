from abc import abstractmethod
from typing import Dict, Optional


class AbstractIoDevice:
    @abstractmethod
    def __init__(self, io_config: dict) -> None:
        pass

    @abstractmethod
    def read(self) -> None:
        pass

    @abstractmethod
    def write(self, analog_output: Optional[Dict[str, float]], digital_output: Optional[Dict[str, bool]]) -> None:
        """Setzt die übergebenen Ausgänge. Nicht übergebene Ausgänge bleiben unverändert.

        Analoge Ausgänge werden in Prozent (0-100) des für den Ausgang eingestellten Wertebereichs vorgegeben. Das
        Gerät rechnet den Wert selbst in die Einheit des Ausgangs um, zum Beispiel in Spannung oder Strom."""
        pass


class AbstractIoAction:
    def __init__(self):
        self.timestamp = None

    @abstractmethod
    def setup(self) -> None:
        pass
