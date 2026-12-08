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
from openrfid.parsers.ndef_tag_processor import NdefRecord, NdefTagProcessor

# Adapted from https://github.com/paxx12/SnapmakerU1-Extended-Firmware/blob/3c97d1d80309d817ad37f2daac8e436712cc7865/overlays/firmware-extended/13-rfid-support/root/home/lava/klipper/klippy/extras/filament_protocol_ndef.py

class OpenspoolTagProcessor(NdefTagProcessor):
    format_name = "openspool"

    def process_ndef(self, scan_result: ScanResult, ndef_records: list[NdefRecord]) -> ParseResult | None:
        for record in ndef_records:
            if record.mime_type == "application/json":
                parse = self.__openspool_parse_payload(scan_result, record.payload)

                if parse is not None:
                    return parse

        self.logger.error("OpenSpool processing failed: No valid OpenSpool NDEF record found")
        return None

    def __openspool_parse_payload(self, scan: ScanResult, payload: bytes) -> ParseResult | None:
        if None == payload or not isinstance(payload, (bytes, bytearray)):
            self.logger.error("OpenSpool payload parsing failed: Invalid payload parameter")
            return None

        try:
            payload_str = payload.decode('utf-8')
            self.logger.debug(f"OpenSpool JSON payload: {payload_str}")

            data = json.loads(payload_str)

            if not isinstance(data, dict):
                self.logger.error(f"OpenSpool payload parsing failed: JSON data is not a dict, got {type(data)}")
                return None

            if data.get('protocol') != 'openspool':
                self.logger.error(f"OpenSpool payload parsing failed: Invalid protocol '{data.get('protocol')}', expected 'openspool'")
                return None

            brand = data.get("brand")
            main_type = data.get("type")
            if main_type:
                main_type = main_type.upper()
            subtype = data.get("subtype") or ""
            color_hex = self.__parse_color_hex(data.get("color_hex"))
            alpha = max(0, min(255, int(data.get("alpha", "FF"), 16)))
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
            material = Material(main_type, (subtype,) if subtype else None, diameter_mm) if main_type else None
            if material is None and diameter_mm is not None:
                metadata["diameter_mm"] = str(diameter_mm)
            return self.result(
                scan,
                Filament(
                    material=material,
                    appearance=Appearance(colors_argb=(color_argb,)) if color_argb is not None else None,
                    spool=Spool(nominal_filament_weight_g=weight_grams) if weight_grams is not None else None,
                    printing=Printing(hotend=hotend, bed=bed) if hotend or bed else None,
                    metadata=metadata,
                ),
            )
        except json.JSONDecodeError as e:
            self.logger.exception("OpenSpool payload parsing failed: Invalid JSON: %s", str(e))
            return None
        except Exception as e:
            self.logger.exception("OpenSpool payload parsing failed: %s", str(e))
            return None

    @staticmethod
    def __temperature_range(data: dict, min_key: str, max_key: str) -> Temperature | None:
        low = int(data[min_key]) if data.get(min_key) is not None else None
        high = int(data[max_key]) if data.get(max_key) is not None else None
        if low is not None and high is not None and low > high:
            raise ValueError(f"Invalid temperature range for {min_key} and {max_key}")
        if low is None and high is None:
            return None
        return Temperature(min_c=low, max_c=high)

    def __parse_color_hex(self, value : str):
        try:
            hex_str = str(value)
            if hex_str.startswith('#'):
                hex_str = hex_str[1:]
            return int(hex_str, 16)
        except (ValueError, TypeError):
            return None
