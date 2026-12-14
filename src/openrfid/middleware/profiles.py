"""Temperature profiles drawn from the existing OpenRFID preset tables."""

from dataclasses import dataclass

from openrfid.core import Drying, Printing, Temperature


@dataclass(frozen=True)
class TemperatureProfile:
    printing: Printing | None = None
    drying: Drying | None = None


def _profile(
    bed: float,
    drying: float,
    hours: float,
    *,
    hotend: tuple[float, float] | None = None,
) -> TemperatureProfile:
    return TemperatureProfile(
        Printing(
            bed=Temperature(target_c=bed),
            hotend=Temperature(min_c=hotend[0], max_c=hotend[1]) if hotend else None,
        ),
        Drying(Temperature(target_c=drying), hours),
    )


# Hotend ranges come from the v1 Creality presets. Leave bounds absent for
# materials without a corresponding preset. Midpoints are a separate step.
DEFAULT_TEMPERATURE_PROFILES = {
    "ABS": _profile(95.0, 80.0, 8.0, hotend=(240, 280)),
    "ABS-GF": _profile(95.0, 80.0, 8.0),
    "ABS-S": _profile(95.0, 80.0, 8.0),
    "ASA": _profile(95.0, 80.0, 8.0, hotend=(240, 280)),
    "ASA-AERO": _profile(85.0, 80.0, 8.0),
    "ASA-CF": _profile(95.0, 80.0, 8.0),
    "BVOH": _profile(60.0, 60.0, 6.0),
    "EVA": _profile(55.0, 50.0, 6.0),
    "HIPS": _profile(100.0, 70.0, 6.0),
    "NYLON": _profile(100.0, 80.0, 8.0),
    "PA": _profile(110.0, 80.0, 10.0, hotend=(250, 270)),
    "PA-CF": _profile(110.0, 80.0, 10.0, hotend=(280, 320)),
    "PA-GF": _profile(110.0, 80.0, 10.0),
    "PA-S": _profile(110.0, 80.0, 10.0),
    "PA6-CF": _profile(110.0, 80.0, 10.0),
    "PC": _profile(100.0, 80.0, 8.0, hotend=(250, 270)),
    "PCTG": _profile(80.0, 65.0, 6.0),
    "PE": _profile(60.0, 60.0, 6.0),
    "PE-CF": _profile(60.0, 60.0, 6.0),
    "PET-CF": _profile(85.0, 80.0, 10.0),
    "PETG": _profile(70.0, 65.0, 8.0, hotend=(220, 270)),
    "PETG-CF": _profile(70.0, 65.0, 8.0),
    "PHA": _profile(60.0, 50.0, 6.0),
    "PLA": _profile(60.0, 50.0, 8.0, hotend=(190, 240)),
    "PLA-AERO": _profile(45.0, 50.0, 8.0),
    "PLA-CF": _profile(60.0, 55.0, 8.0, hotend=(190, 240)),
    "PLA-S": _profile(45.0, 50.0, 8.0),
    "PP": _profile(90.0, 70.0, 12.0),
    "PP-CF": _profile(90.0, 70.0, 12.0),
    "PP-GF": _profile(90.0, 70.0, 12.0),
    "PPA-CF": _profile(110.0, 120.0, 10.0),
    "PPA-GF": _profile(110.0, 120.0, 10.0),
    "PPS": _profile(110.0, 120.0, 10.0),
    "PPS-CF": _profile(110.0, 120.0, 10.0),
    "PVA": _profile(45.0, 60.0, 8.0),
    # HP and CR overlap at 210–240 °C. Only HP specifies the lower minimum.
    "TPU-HP": _profile(38.0, 70.0, 8.0, hotend=(190, 240)),
    "TPU": _profile(38.0, 70.0, 8.0, hotend=(210, 240)),
    "TPU-AMS": _profile(33.0, 70.0, 8.0),
}
