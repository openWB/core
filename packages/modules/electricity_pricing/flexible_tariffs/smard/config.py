from dataclasses import dataclass, field
from typing import Optional


@dataclass
class SmardTariffConfiguration:
    surcharge: float = 0
    net: bool = True
    tax: float = 19
    price_cap: Optional[float] = None


@dataclass
class SmardTariff:
    name: str = "SMARD (Bundesnetzagentur)"
    type: str = "smard"
    official: bool = False
    configuration: SmardTariffConfiguration = field(default_factory=SmardTariffConfiguration)
