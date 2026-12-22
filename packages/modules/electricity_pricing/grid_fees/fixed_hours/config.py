from dataclasses import dataclass, field

from modules.electricity_pricing.timebased_tariffs.fixed_hours.config import (FixedHoursTariff,
                                                                              FixedHoursTariffConfiguration)


@dataclass
class FixedHoursGridFeeConfiguration(FixedHoursTariffConfiguration):
    # Der Preis des Stromtarifs enthält bereits ein Netzentgelt in Höhe des Standardpreises. Dann wird nur die
    # Abweichung der Netzentgelte davon aufgeschlagen, sonst die Netzentgelte komplett.
    included_in_tariff: bool = True
    # Netzentgelte werden netto eingegeben. Bei Anzeige brutto (net False) wird die Mehrwertsteuer aufgeschlagen.
    net: bool = True
    tax: float = 19


@dataclass
class FixedHoursGridFee(FixedHoursTariff):
    name: str = "Feste Netzentgelte (z.B. §14a EnWG Modul 3)"
    configuration: FixedHoursGridFeeConfiguration = field(default_factory=FixedHoursGridFeeConfiguration)
