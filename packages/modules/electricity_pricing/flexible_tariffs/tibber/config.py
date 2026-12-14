from dataclasses import dataclass, field
from typing import Optional


@dataclass
class TibberTariffConfiguration:
    token: Optional[str] = None
    home_id: Optional[str] = None


@dataclass
class TibberTariff:
    name: str = "Tibber"
    type: str = "tibber"
    official: bool = True
    configuration: TibberTariffConfiguration = field(default_factory=TibberTariffConfiguration)
