import struct
from datetime import datetime, timezone

from openrfid.core import (
    Appearance,
    ColorMode,
    Drying,
    Filament,
    Material,
    MaterialModifier,
    MetadataKey,
    ParseResult,
    Printing,
    ScanResult,
    Spool,
    Temperature,
)
from openrfid.core.tag_types import TagType
from openrfid.parsers import InvalidTagData
from openrfid.parsers.mifare_ultralight_tag_processor import (
    MifareUltralightTagProcessor,
)

from . import constants as Constants
from .registry import get_tigertag_registry

_COLOR_MODES = {
    Constants.ASPECT_BICOLOR: ColorMode.SEGMENTED,
    Constants.ASPECT_TRICOLOR: ColorMode.SEGMENTED,
    Constants.ASPECT_RAINBOW: ColorMode.GRADIENT,
}


class TigerTagProcessor(MifareUltralightTagProcessor):
    format_name = "tigertag"

    def __init__(self):
        self.registry = get_tigertag_registry()

    def parse(self, scan_result: ScanResult, data: bytes) -> ParseResult | None:
        if scan_result.tag_type != TagType.MifareUltralight:
            return None

        if len(data) < Constants.USER_DATA_BYTE_OFFSET + 4:
            return None

        user_data = data[Constants.USER_DATA_BYTE_OFFSET :]

        tag_id = struct.unpack_from(">I", user_data, Constants.OFF_TAG_ID)[0]

        if tag_id not in Constants.TIGERTAG_VALID_DATA_IDS:
            return None

        if len(user_data) < Constants.OFF_TIMESTAMP + 4:
            raise InvalidTagData("Truncated TigerTag")

        self.logger.debug(
            "TigerTag: Detected format ID 0x%08X (%s)",
            tag_id,
            self.registry.version_ids.get(tag_id, "Unknown"),
        )

        return self.__parse_tigertag(scan_result, user_data, tag_id)

    def __parse_tigertag(
        self, scan_result: ScanResult, user_data: bytes, tag_id: int
    ) -> ParseResult | None:
        product_id = struct.unpack_from(">I", user_data, Constants.OFF_PRODUCT_ID)[0]
        material_id = struct.unpack_from(">H", user_data, Constants.OFF_MATERIAL_ID)[0]
        if material_id == Constants.MATERIAL_ID_NONE:
            raise InvalidTagData("TigerTag material code 65535 is reserved")
        aspect1_id = user_data[Constants.OFF_ASPECT1_ID]
        aspect2_id = user_data[Constants.OFF_ASPECT2_ID]
        type_id = user_data[Constants.OFF_TYPE_ID]
        diameter_id = user_data[Constants.OFF_DIAMETER_ID]
        brand_id = struct.unpack_from(">H", user_data, Constants.OFF_BRAND_ID)[0]

        r, g, b, alpha = struct.unpack_from("4B", user_data, Constants.OFF_COLOR_RGBA)
        colors = [(alpha << 24) | (r << 16) | (g << 8) | b]
        color_mode = None
        # The second aspect normally describes composition (TigerTag guide §2.5).
        for aspect_id in (aspect2_id, aspect1_id):
            count = self.registry.aspect_color_counts.get(aspect_id, 0)
            if count <= 1:
                continue
            color_mode = _COLOR_MODES.get(aspect_id)
            offsets = (Constants.OFF_COLOR2_RGB, Constants.OFF_COLOR3_RGB)
            for offset in offsets[: count - 1]:
                rgb = user_data[offset : offset + 3]
                if len(rgb) == 3:
                    colors.append((alpha << 24) | int.from_bytes(rgb, "big"))
            break

        weight_bytes = user_data[Constants.OFF_WEIGHT : Constants.OFF_WEIGHT + 3]
        measure_value = (
            (weight_bytes[0] << 16) | (weight_bytes[1] << 8) | weight_bytes[2]
        )
        unit_id = user_data[Constants.OFF_UNIT_ID]

        temp_min = struct.unpack_from(">H", user_data, Constants.OFF_TEMP_MIN)[0]
        temp_max = struct.unpack_from(">H", user_data, Constants.OFF_TEMP_MAX)[0]
        dry_temp = user_data[Constants.OFF_DRY_TEMP]
        dry_time = user_data[Constants.OFF_DRY_TIME]

        bed_temp_min = user_data[Constants.OFF_BED_TEMP_MIN]
        bed_temp_max = user_data[Constants.OFF_BED_TEMP_MAX]

        # TD (Transmission Distance) — 2-byte big-endian uint16, value/10 = mm
        td_raw = 0
        td_mm = None
        if len(user_data) > Constants.OFF_TD + 1:
            td_raw = struct.unpack_from(">H", user_data, Constants.OFF_TD)[0]
            td_mm = td_raw / 10.0

        timestamp_raw = struct.unpack_from(">I", user_data, Constants.OFF_TIMESTAMP)[0]

        material_label = self.registry.material_ids.get(material_id)
        material_type = self.registry.material_type_ids.get(material_id, material_label)
        if not material_type or not material_type.strip():
            raise InvalidTagData(f"Unknown TigerTag material code {material_id}")
        filled_type = self.registry.filled_type_ids.get(material_id, "")
        brand_name = self.registry.brand_ids.get(brand_id)
        diameter_mm = self.registry.diameter_ids.get(diameter_id)
        aspect1_label = self.registry.aspect_ids.get(aspect1_id, "")
        aspect2_label = self.registry.aspect_ids.get(aspect2_id, "")
        unit_label = self.registry.unit_ids.get(unit_id, "g")

        weight_grams = self.__convert_to_grams(measure_value, unit_id)
        manufacturing_date = self.__timestamp_to_date(timestamp_raw)

        modifiers = []
        for aspect_label in (aspect1_label, aspect2_label):
            if aspect_label and aspect_label not in ("None", "", "-"):
                modifiers.append(aspect_label)
        if filled_type in (MaterialModifier.CF, MaterialModifier.GF):
            modifiers = list(dict.fromkeys((filled_type, *modifiers)))
        elif filled_type:
            material_type = f"{material_type}-{filled_type}"

        self.logger.debug("Found TigerTag filament:")
        self.logger.debug(
            "  Tag ID: 0x%08X (%s)",
            tag_id,
            self.registry.version_ids.get(tag_id, "Unknown"),
        )
        self.logger.debug("  Product ID: 0x%08X", product_id)
        self.logger.debug(
            "  Material: %s / %s (ID: %d)", material_type, material_label, material_id
        )
        self.logger.debug("  Brand: %s (ID: %d)", brand_name, brand_id)
        self.logger.debug("  Diameter: %s mm (ID: %d)", diameter_mm, diameter_id)
        self.logger.debug("  Aspect1: %s, Aspect2: %s", aspect1_label, aspect2_label)
        self.logger.debug("  Colors (ARGB): %s", [f"{c:08X}" for c in colors])
        self.logger.debug(
            "  Measure: %d %s (%.1f g)", measure_value, unit_label, weight_grams
        )
        self.logger.debug("  Nozzle Temp: %d-%d °C", temp_min, temp_max)
        self.logger.debug("  Dry: %d °C for %d hours", dry_temp, dry_time)
        self.logger.debug("  Bed Temp: %d-%d °C", bed_temp_min, bed_temp_max)
        self.logger.debug("  TD: raw=%d → %s mm", td_raw, td_mm)
        self.logger.debug("  Timestamp: %d (%s)", timestamp_raw, manufacturing_date)

        metadata = {"product_id": str(product_id), "product_type_code": str(type_id)}
        # Only the first 28 bytes of the metadata block belong to the message.
        message_bytes = user_data[
            Constants.OFF_METADATA : Constants.OFF_METADATA + Constants.MESSAGE_LENGTH
        ]
        if len(message_bytes) == Constants.MESSAGE_LENGTH:
            message = (
                message_bytes.partition(b"\x00")[0]
                .decode("utf-8", errors="replace")
                .strip()
            )
            if message:
                metadata["message"] = message
        if brand_name:
            metadata[MetadataKey.BRAND] = brand_name
        else:
            metadata["brand_code"] = str(brand_id)
        if manufacturing_date is not None:
            metadata[MetadataKey.MANUFACTURING_DATE] = manufacturing_date
        if unit_id not in (1, 2, 10, 21, 35):
            metadata.update(measure_value=str(measure_value), measure_unit=unit_label)
        return self.result(
            scan_result,
            Filament(
                material=Material(material_type, tuple(modifiers), diameter_mm),
                appearance=Appearance(
                    colors_argb=tuple(colors),
                    transmission_distance_mm=td_mm,
                    color_mode=color_mode,
                ),
                spool=Spool(
                    nominal_filament_weight_g=weight_grams
                    if unit_id in (1, 2, 10, 21, 35)
                    else None
                ),
                printing=Printing(
                    Temperature(min_c=temp_min or None, max_c=temp_max or None),
                    Temperature(min_c=bed_temp_min or None, max_c=bed_temp_max or None),
                ),
                drying=Drying(Temperature(target_c=dry_temp or None), dry_time or None),
                metadata=metadata,
            ),
        )

    def __convert_to_grams(self, value: int, unit_id: int) -> float:
        match unit_id:
            case 1 | 21:
                return float(value)
            case 2 | 35:
                return value * 1000.0
            case 10:
                return value / 1000.0
            case _:
                return float(value)

    def __timestamp_to_date(self, timestamp: int) -> str | None:
        if timestamp == 0:
            return None
        try:
            unix_ts = timestamp + Constants.TIGERTAG_EPOCH_OFFSET
            dt = datetime.fromtimestamp(unix_ts, tz=timezone.utc)
            return dt.strftime("%Y-%m-%d")
        except (OSError, OverflowError, ValueError):
            return None
