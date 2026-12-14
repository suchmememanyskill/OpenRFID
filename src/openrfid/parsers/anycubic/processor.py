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
from openrfid.core.tag_types import TagType
from openrfid.parsers import InvalidTagData, binary
from openrfid.parsers.mifare_ultralight_tag_processor import (
    MifareUltralightTagProcessor,
)

# Adapted from https://github.com/DnG-Crafts/ACE-RFID


class AnycubicTagProcessor(MifareUltralightTagProcessor):
    format_name = "anycubic"

    def parse(self, scan_result: ScanResult, data: bytes) -> ParseResult | None:
        if scan_result.tag_type != TagType.MifareUltralight:
            return None

        if data[0x10:0x14] != b"\x7b\x00\x65\x00":
            return None

        if len(data) < 0x7C:
            raise InvalidTagData("Truncated Anycubic tag")
        try:
            sku = data[0x14:0x24].decode("ascii").rstrip("\x00")
            brand = data[0x28:0x38].decode("ascii").rstrip("\x00")
            filament_type = data[0x3C:0x4C].decode("ascii").rstrip("\x00")
        except UnicodeDecodeError as error:
            raise InvalidTagData("Invalid Anycubic text") from error
        filament_types = filament_type.split()
        if not filament_types:
            raise InvalidTagData("Missing Anycubic material")

        a = data[0x50]
        b = data[0x51]
        g = data[0x52]
        r = data[0x53]

        argb = (a << 24) | (r << 16) | (g << 8) | b

        extruder_min_temp_c = binary.extract_uint16_le(data, 0x60)
        extruder_max_temp_c = binary.extract_uint16_le(data, 0x62)

        heated_bed_min_temp_c = binary.extract_uint16_le(data, 0x74)
        heated_bed_max_temp_c = binary.extract_uint16_le(data, 0x76)

        filament_diameter_mm = float(binary.extract_uint16_le(data, 0x78)) / 100.0
        filament_length_m = binary.extract_uint16_le(data, 0x7A)

        return self.result(
            scan_result,
            Filament(
                material=Material(
                    filament_types[0],
                    tuple(filament_types[1:]),
                    filament_diameter_mm or None,
                ),
                appearance=Appearance(colors_argb=(argb,)),
                spool=Spool(filament_length_m=filament_length_m or None),
                printing=Printing(
                    Temperature(
                        min_c=extruder_min_temp_c or None,
                        max_c=extruder_max_temp_c or None,
                    ),
                    Temperature(
                        min_c=heated_bed_min_temp_c or None,
                        max_c=heated_bed_max_temp_c or None,
                    ),
                ),
                metadata={
                    key: value
                    for key, value in (
                        (MetadataKey.SKU, sku),
                        (MetadataKey.BRAND, brand if brand.strip() else "Anycubic"),
                    )
                    if value
                },
            ),
        )
