"""Temperature profiles drawn from the existing OpenRFID preset tables."""

from dataclasses import dataclass

from openrfid.core import Drying, Printing, Temperature


@dataclass(frozen=True)
class TemperatureProfile:
    printing: Printing | None = None
    drying: Drying | None = None


def _bed_and_drying(bed: float, drying: float, hours: float) -> TemperatureProfile:
    return TemperatureProfile(
        Printing(bed=Temperature(target_c=bed)),
        Drying(Temperature(target_c=drying), hours),
    )


DEFAULT_TEMPERATURE_PROFILES = {
    "ABS": _bed_and_drying(95.0, 80.0, 8.0),
    "ABS-GF": _bed_and_drying(95.0, 80.0, 8.0),
    "ABS-S": _bed_and_drying(95.0, 80.0, 8.0),
    "ASA": _bed_and_drying(95.0, 80.0, 8.0),
    "ASA-AERO": _bed_and_drying(85.0, 80.0, 8.0),
    "ASA-CF": _bed_and_drying(95.0, 80.0, 8.0),
    "BVOH": _bed_and_drying(60.0, 60.0, 6.0),
    "EVA": _bed_and_drying(55.0, 50.0, 6.0),
    "HIPS": _bed_and_drying(100.0, 70.0, 6.0),
    "NYLON": _bed_and_drying(100.0, 80.0, 8.0),
    "PA": _bed_and_drying(110.0, 80.0, 10.0),
    "PA-CF": _bed_and_drying(110.0, 80.0, 10.0),
    "PA-GF": _bed_and_drying(110.0, 80.0, 10.0),
    "PA-S": _bed_and_drying(110.0, 80.0, 10.0),
    "PA6-CF": _bed_and_drying(110.0, 80.0, 10.0),
    "PC": _bed_and_drying(100.0, 80.0, 8.0),
    "PCTG": _bed_and_drying(80.0, 65.0, 6.0),
    "PE": _bed_and_drying(60.0, 60.0, 6.0),
    "PE-CF": _bed_and_drying(60.0, 60.0, 6.0),
    "PET-CF": _bed_and_drying(85.0, 80.0, 10.0),
    "PETG": _bed_and_drying(70.0, 65.0, 8.0),
    "PETG-CF": _bed_and_drying(70.0, 65.0, 8.0),
    "PHA": _bed_and_drying(60.0, 50.0, 6.0),
    "PLA": _bed_and_drying(60.0, 50.0, 8.0),
    "PLA-AERO": _bed_and_drying(45.0, 50.0, 8.0),
    "PLA-CF": _bed_and_drying(60.0, 55.0, 8.0),
    "PLA-S": _bed_and_drying(45.0, 50.0, 8.0),
    "PP": _bed_and_drying(90.0, 70.0, 12.0),
    "PP-CF": _bed_and_drying(90.0, 70.0, 12.0),
    "PP-GF": _bed_and_drying(90.0, 70.0, 12.0),
    "PPA-CF": _bed_and_drying(110.0, 120.0, 10.0),
    "PPA-GF": _bed_and_drying(110.0, 120.0, 10.0),
    "PPS": _bed_and_drying(110.0, 120.0, 10.0),
    "PPS-CF": _bed_and_drying(110.0, 120.0, 10.0),
    "PVA": _bed_and_drying(45.0, 60.0, 8.0),
    "TPU": _bed_and_drying(38.0, 70.0, 8.0),
    "TPU-AMS": _bed_and_drying(33.0, 70.0, 8.0),
}
