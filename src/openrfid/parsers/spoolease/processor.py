import urllib.parse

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
from openrfid.parsers.ndef_tag_processor import (
    NDEF_URI_PREFIX_MAP,
    NdefRecord,
    NdefTagProcessor,
)

from . import constants as Constants


class SpooleaseTagProcessor(NdefTagProcessor):
    format_name = "spoolease"

    def process_ndef(
        self, scan_result: ScanResult, ndef_records: list[NdefRecord]
    ) -> ParseResult | None:
        for record in ndef_records:
            if record.tnf == 0x01 and record.type == "U":
                filament = self.__parse_spoolease_payload(scan_result, record.payload)
                if filament is not None:
                    return filament
        return None

    def __parse_spoolease_payload(self, scan: ScanResult, payload: bytes) -> ParseResult | None:
        if payload is None or not isinstance(payload, (bytes, bytearray)):
            self.logger.error(
                "SpoolEase payload parsing failed: Invalid payload parameter"
            )
            return None

        try:
            url = self.__decode_uri_payload(payload)
            parsed = urllib.parse.urlparse(url)

            if (
                parsed.netloc.lower() != "tag.spoolease.io"
                or not parsed.path.startswith("/S1")
            ):
                self.logger.error(
                    "SpoolEase payload parsing failed: Unsupported URL '%s'", url
                )
                return None

            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)

            raw_material = query.get("M", [""])[0].upper()
            material = Constants.FILAMENT_TYPE_ALIASES.get(raw_material, raw_material)
            subtype = query.get("MS", [""])[0]
            brand = query.get("B", [""])[0]
            color_field = query.get("CC", [""])[0]

            hotend_min_temp_c = self.__parse_optional_int(query, "NN")
            hotend_max_temp_c = self.__parse_optional_int(query, "NX")
            weight_grams = self.__parse_optional_int(query, "WL")

            if (hotend_max_temp_c is not None and hotend_min_temp_c is not None
                    and hotend_max_temp_c < hotend_min_temp_c):
                self.logger.error("SpoolEase payload parsing failed: Invalid temperature values")
                return None

            colors = tuple(self.__parse_colors(color_field)) if color_field else None
            decoded_material = Material(material, (subtype,) if subtype else None) if material else None
            metadata = {MetadataKey.BRAND: brand} if brand else {}
            return self.result(
                scan,
                Filament(
                    material=decoded_material,
                    appearance=Appearance(colors_argb=colors) if colors is not None else None,
                    spool=Spool(nominal_filament_weight_g=weight_grams) if weight_grams is not None else None,
                    printing=Printing(hotend=Temperature(min_c=hotend_min_temp_c, max_c=hotend_max_temp_c)),
                    metadata=metadata,
                ),
            )
        except ValueError as e:
            self.logger.error("SpoolEase payload parsing failed: %s", e)
            return None
        except Exception as e:
            self.logger.exception("SpoolEase payload parsing failed: %s", e)
            return None

    def __decode_uri_payload(self, payload: bytes) -> str:
        if len(payload) < 1:
            raise ValueError("Invalid NDEF URI payload")

        prefix = NDEF_URI_PREFIX_MAP.get(payload[0], "")
        suffix = payload[1:].decode("utf-8", errors="ignore")
        return (prefix + suffix).strip()

    @staticmethod
    def __parse_optional_int(query: dict[str, list[str]], key: str) -> int | None:
        values = query.get(key)
        return int(values[0]) if values and values[0] else None

    def __parse_colors(self, color_field: str) -> list[int]:
        colors = []
        alpha = 0xFF

        for i, color_code in enumerate(color_field.split(";")):
            if len(colors) >= 5:
                break

            color_code = color_code.strip()
            if not color_code:
                continue

            rgb, parsed_alpha = self.__parse_rgba_hex(color_code)
            colors.append((parsed_alpha << 24) | rgb)

            if i == 0:
                alpha = parsed_alpha

        if not colors:
            colors = [(alpha << 24) | 0xFFFFFF]

        return colors

    def __parse_rgba_hex(self, value: str) -> tuple[int, int]:
        hex_str = str(value).strip()
        if hex_str.startswith("#"):
            hex_str = hex_str[1:]

        if len(hex_str) == 6:
            return int(hex_str, 16), 0xFF
        if len(hex_str) == 8:
            return int(hex_str[:6], 16), int(hex_str[6:], 16)

        raise ValueError(f"Unsupported RGBA hex length: {len(hex_str)}")
