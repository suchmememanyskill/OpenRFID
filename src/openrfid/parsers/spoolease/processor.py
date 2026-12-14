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
from openrfid.parsers import InvalidTagData
from openrfid.parsers.ndef_tag_processor import (
    NDEF_URI_PREFIX_MAP,
    NdefRecord,
    NdefTagProcessor,
)


class SpooleaseTagProcessor(NdefTagProcessor):
    format_name = "spoolease"

    def parse_record(self, scan: ScanResult, record: NdefRecord) -> ParseResult | None:
        if record.tnf != 0x01 or record.type != "U":
            return None
        try:
            parsed = urllib.parse.urlparse(self.__decode_uri_payload(record.payload))
        except ValueError:
            return None
        if parsed.netloc.lower() != "tag.spoolease.io" or not parsed.path.startswith(
            "/S1"
        ):
            return None

        try:
            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
            material = query.get("M", [""])[0]
            subtype = query.get("MS", [""])[0]
            brand = query.get("B", [""])[0]
            color_field = query.get("CC", [""])[0]

            hotend_min_temp_c = self.__parse_optional_int(query, "NN")
            hotend_max_temp_c = self.__parse_optional_int(query, "NX")
            weight_grams = self.__parse_optional_int(query, "WL")

            if (
                hotend_max_temp_c is not None
                and hotend_min_temp_c is not None
                and hotend_max_temp_c < hotend_min_temp_c
            ):
                raise ValueError("Invalid temperature range")

            colors = tuple(self.__parse_colors(color_field)) if color_field else None
            decoded_material = Material(material, (subtype,) if subtype else None)
            printing = None
            if hotend_min_temp_c is not None or hotend_max_temp_c is not None:
                printing = Printing(
                    hotend=Temperature(min_c=hotend_min_temp_c, max_c=hotend_max_temp_c)
                )
            metadata = {MetadataKey.BRAND: brand} if brand else {}
        except ValueError as error:
            raise InvalidTagData(f"SpoolEase: {error}") from error

        return self.result(
            scan,
            Filament(
                material=decoded_material,
                appearance=Appearance(colors_argb=colors)
                if colors is not None
                else None,
                spool=Spool(nominal_filament_weight_g=weight_grams)
                if weight_grams is not None
                else None,
                printing=printing,
                metadata=metadata,
            ),
        )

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

        for color_code in color_field.split(";"):
            if len(colors) >= 5:
                break

            color_code = color_code.strip()
            if not color_code:
                continue

            rgb, parsed_alpha = self.__parse_rgba_hex(color_code)
            colors.append((parsed_alpha << 24) | rgb)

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
