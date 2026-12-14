import json

from openrfid.core import (
    Appearance,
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


class OpenspoolTagProcessor(NdefTagProcessor):
    format_name = "openspool"

    def parse_record(self, scan: ScanResult, record: NdefRecord) -> ParseResult | None:
        if record.mime_type != "application/json":
            return None
        try:
            data = json.loads(record.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        if not isinstance(data, dict) or data.get("protocol") != "openspool":
            return None

        try:
            brand = data.get("brand")
            main_type = data.get("type")
            subtype = data.get("subtype") or ""
            if not isinstance(subtype, str):
                raise ValueError("Invalid material subtype")
            color_hex = self.__parse_color_hex(data.get("color_hex"))
            alpha = self._parse_alpha(data.get("alpha", 255))
            color_argb = (alpha << 24) | color_hex if color_hex is not None else None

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
            raise InvalidTagData(f"OpenSpool: {error}") from error

        return self.result(
            scan,
            Filament(
                material=material,
                appearance=Appearance(colors_argb=(color_argb,))
                if color_argb is not None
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

    def __parse_color_hex(self, value: str):
        try:
            hex_str = str(value)
            if hex_str.startswith("#"):
                hex_str = hex_str[1:]
            return int(hex_str, 16)
        except (ValueError, TypeError):
            return None
