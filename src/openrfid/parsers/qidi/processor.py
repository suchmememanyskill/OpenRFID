import logging

from openrfid.core import (
    Appearance,
    Filament,
    Material,
    ParseResult,
    ScanResult,
    TagAuthentication,
    TagType,
)
from openrfid.parsers.mifare_classic_tag_processor import MifareClassicTagProcessor

from .constants import COLORS, MATERIALS


class QidiTagProcessor(MifareClassicTagProcessor):
    format_name = "qidi"

    def __init__(self):
        self.default_key = [[0xFF] * 6 for _ in range(16)]

    def authenticate_tag(self, scan_result: ScanResult) -> TagAuthentication | None:
        return TagAuthentication(
            self.default_key,
            self.default_key
        )

    def parse(self, scan_result: ScanResult, data: bytes) -> ParseResult | None:
        if scan_result.tag_type != TagType.MifareClassic1k:
            raise ValueError("QidiTagProcessor can only process Mifare Classic 1K tags")

        if len(data) < 112:
            return None
        sector_one = data[64:112]
        material_code = sector_one[0]
        color_code = sector_one[1]
        manufacturer_code = sector_one[2]
        remaining = sector_one[3:]

        if remaining != bytes([0x00] * len(remaining)) or material_code == 0x00 or color_code == 0x00 or manufacturer_code == 0x00:
            logging.warning("Data format does not match expected QIDI format")
            return None # Not a qidi tag

        if material_code not in MATERIALS:
            self.logger.error(f"Unknown material code {material_code} in QIDI tag")
            return None

        if color_code not in COLORS:
            self.logger.error(f"Unknown color code {color_code} in QIDI tag")
            return None

        material = MATERIALS[material_code]
        color = COLORS[color_code]
        type = material["type"]
        modifiers = material["modifiers"]

        return self.result(
            scan_result,
            Filament(
                material=Material(type, tuple(modifiers)),
                appearance=Appearance(colors_argb=(color,)),
                metadata={"manufacturer_code": str(manufacturer_code)},
            ),
        )
