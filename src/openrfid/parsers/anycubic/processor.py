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
from openrfid.parsers import binary
from openrfid.parsers.mifare_ultralight_tag_processor import (
    MifareUltralightTagProcessor,
)

# Adapted from https://github.com/DnG-Crafts/ACE-RFID

class AnycubicTagProcessor(MifareUltralightTagProcessor):
    format_name = "anycubic"

    def parse(self, scan_result: ScanResult, data: bytes) -> ParseResult | None:
        if scan_result.tag_type != TagType.MifareUltralight:
            raise ValueError("AnycubicTagProcessor can only process Mifare Ultralight tags")

        if data[0x10:0x14] != b'\x7B\x00\x65\x00':
            return None

        sku = data[0x14:0x24].decode('ASCII').rstrip('\x00')
        brand = data[0x28:0x38].decode('ASCII').rstrip('\x00')
        filament_type = data[0x3C:0x4C].decode('ASCII').rstrip('\x00')
        filament_types = filament_type.split(" ")

        if filament_types[0].endswith("+"):
            filament_types[0] = filament_types[0][:-1]
            filament_types.append("+")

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
                material=Material(filament_types[0], tuple(filter(None, filament_types[1:])), filament_diameter_mm or None)
                if filament_types[0] else None,
                appearance=Appearance(colors_argb=(argb,)),
                spool=Spool(filament_length_m=filament_length_m or None),
                printing=Printing(Temperature(min_c=extruder_min_temp_c or None, max_c=extruder_max_temp_c or None),
                                  Temperature(min_c=heated_bed_min_temp_c or None, max_c=heated_bed_max_temp_c or None)),
                metadata={key: value for key, value in ((MetadataKey.SKU, sku), (MetadataKey.BRAND, brand)) if value},
            ),
        )
