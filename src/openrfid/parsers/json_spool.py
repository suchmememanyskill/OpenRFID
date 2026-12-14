import json
import re

from openrfid.core import (
    Appearance,
    ColorMode,
    Filament,
    Material,
    MetadataKey,
    ParseResult,
    Printing,
    ScanResult,
    Spool,
    Temperature,
)
from openrfid.parsers import InvalidTagData
from openrfid.parsers.ndef_tag_processor import NdefRecord, NdefTagProcessor

# Adapted from https://github.com/paxx12/SnapmakerU1-Extended-Firmware/blob/3c97d1d80309d817ad37f2daac8e436712cc7865/overlays/firmware-extended/13-rfid-support/root/home/lava/klipper/klippy/extras/filament_protocol_ndef.py


class JsonSpoolTagProcessor(NdefTagProcessor):
    """Common NDEF JSON fields for OpenSpool and FilaMan."""

    def parse_record(self, scan: ScanResult, record: NdefRecord) -> ParseResult | None:
        if record.mime_type != "application/json":
            return None
        try:
            data = json.loads(record.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        if not isinstance(data, dict) or data.get("protocol") != self.format_name:
            return None

        try:
            brand = data.get("brand")
            main_type = data.get("type")
            subtype = data.get("subtype") or ""
            if not isinstance(subtype, str):
                raise TypeError("Invalid material subtype")
            colors = self._colors(data)
            mode = {"0": ColorMode.GRADIENT, "1": ColorMode.SEGMENTED}.get(
                str(data.get("color_type")).strip()
            )

            try:
                diameter_mm = float(data["diameter"])
            except (KeyError, ValueError, TypeError):
                diameter_mm = None

            try:
                weight_grams = int(data["weight"])
            except (KeyError, ValueError, TypeError):
                weight_grams = None

            hotend = self.__temperature_range(data, "min_temp", "max_temp")
            bed = self.__temperature_range(data, "bed_min_temp", "bed_max_temp")

            metadata = {}
            if isinstance(brand, str) and brand:
                metadata[MetadataKey.BRAND] = brand
            if data.get("sku"):
                metadata[MetadataKey.SKU] = str(data["sku"])
            material = Material(main_type, (subtype,) if subtype else None, diameter_mm)
        except (ValueError, TypeError, OverflowError) as error:
            raise InvalidTagData(f"{self.format_name}: {error}") from error

        return self.result(
            scan,
            Filament(
                material=material,
                appearance=Appearance(colors_argb=colors or None, color_mode=mode)
                if colors or mode is not None
                else None,
                spool=Spool(nominal_filament_weight_g=weight_grams)
                if weight_grams is not None
                else None,
                printing=Printing(hotend=hotend, bed=bed) if hotend or bed else None,
                metadata=metadata,
            ),
        )

    @staticmethod
    def __temperature_range(
        data: dict, min_key: str, max_key: str
    ) -> Temperature | None:
        low = int(data[min_key]) if data.get(min_key) is not None else None
        high = int(data[max_key]) if data.get(max_key) is not None else None
        if low is not None and high is not None and low > high:
            raise ValueError(f"Invalid temperature range for {min_key} and {max_key}")
        if low is None and high is None:
            return None
        return Temperature(min_c=low, max_c=high)

    @staticmethod
    def _parse_alpha(value: object) -> int:
        try:
            if isinstance(value, str):
                alpha = int(value.strip().removeprefix("#"), 16)
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                alpha = int(value)
            else:
                return 255
        except (ValueError, OverflowError):
            return 255
        return max(0, min(255, alpha))

    def _colors(self, data: dict) -> tuple[int, ...]:
        alpha = self._parse_alpha(data.get("alpha", 255))
        values = [data.get("color_hex")]
        extra = data.get("additional_color_hexes")
        if isinstance(extra, list):
            values.extend(extra)
        return tuple(
            (alpha << 24) | int(value.removeprefix("#"), 16)
            for value in values
            if isinstance(value, str) and re.fullmatch(r"#?[0-9a-fA-F]{6}", value)
        )
