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

from . import constants as Constants


class ElegooTagProcessor(MifareUltralightTagProcessor):
    format_name = "elegoo"

    def parse(self, scan_result: ScanResult, data: bytes) -> ParseResult | None:
        if scan_result.tag_type != TagType.MifareUltralight:
            return None
        
        filament_data = data[0x40:0x69]
        if filament_data[0x1:0x5] != b'\xEE\xEE\xEE\xEE':
            return None
        
        if len(filament_data) < 0x20:
            raise InvalidTagData("Truncated Elegoo tag")

        material_subtype = binary.extract_uint16_be(filament_data, 0x0C)
        material = Constants.get_elegoo_material(material_subtype >> 8, material_subtype & 0xFF)

        if material is None:
            raise InvalidTagData(f"Unknown Elegoo material subtype {material_subtype:04X}")
        
        r = filament_data[0x10]
        g = filament_data[0x11]
        b = filament_data[0x12]
        a = filament_data[0x13]

        argb = (a << 24) | (r << 16) | (g << 8) | b

        min_temp = binary.extract_uint16_be(filament_data, 0x14)
        max_temp = binary.extract_uint16_be(filament_data, 0x16)

        diameter = binary.extract_uint16_be(filament_data, 0x1C) / 100.0
        weight_grams = binary.extract_uint16_be(filament_data, 0x1E)

        # Supposedly there's a date in there somewhere too, but that's still a mystery how to decode.

        return self.result(
            scan_result,
            Filament(
                metadata={MetadataKey.BRAND: "Elegoo"},
                material=Material(material.material_type, tuple(material.material_modifier), diameter or None),
                appearance=Appearance(colors_argb=(argb,)),
                spool=Spool(nominal_filament_weight_g=weight_grams or None),
                printing=Printing(hotend=Temperature(min_c=min_temp or None, max_c=max_temp or None)),
            ),
        )
