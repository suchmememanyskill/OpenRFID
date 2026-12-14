from openrfid.core import (
    Appearance,
    Drying,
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

from .schema import MIME_TYPE, SCHEMAS, decode_payload, version_number

# Based on: https://opentag3d.info/spec.html, using spec.json as a backbone to make future updates easier
# See "Reader Implementation Guidelines" for record selection and version handling.

class OpenTag3DTagProcessor(NdefTagProcessor):
    format_name = "opentag3d"

    def parse_record(self, scan: ScanResult, record: NdefRecord) -> ParseResult | None:
        if record.tnf != 0x02 or record.mime_type != MIME_TYPE:
            return None
        payload = record.payload
        try:
            if len(payload) < 2:
                raise ValueError("Missing tag version")

            # Tag Version is an unsigned big-endian integer with three implied
            # decimal places: 2001 means 2.001. Read it before schema decoding;
            # a different major version may use completely different offsets.
            # Unlike missing trailing fields, a missing version cannot safely
            # be zero-filled because we do not yet know which layout to use.
            version = int.from_bytes(payload[:2], "big")
            schema = SCHEMAS.get(version // 1000)
            if schema is None:
                raise ValueError(f"Unsupported OpenTag3D major version: {version // 1000}")

            if version > version_number(schema["version"]):
                # Reader guidelines require attempting newer minor versions with
                # a warning. Unsupported majors are rejected above, including v1
                # until its separate memory map has been implemented.
                self.logger.warning(
                    "OpenTag3D version %d.%03d is newer than supported %s; attempting compatible decoding",
                    version // 1000, version % 1000, schema["version"]
                )

            data = decode_payload(payload, schema)
            return self.__to_filament(scan, data, len(payload), schema, version)
        except ValueError as error:
            raise InvalidTagData(f"OpenTag3D: {error}") from error

    def __to_filament(
        self, scan: ScanResult, data: dict, payload_length: int, schema: dict, version: int
    ) -> ParseResult:
        present = {
            field["id"]
            for field in schema["core"]["fields"]
            if int(field["start"], 16) < payload_length
        }
        colors = []
        for index in range(1, 5):
            key = f"color_{index}"
            r, g, b, a = data[key]
            if key in present and (index == 1 or any((r, g, b, a))):
                colors.append((a << 24) | (r << 16) | (g << 8) | b)

        hotend = Temperature(
            target_c=data["print_temp"] or None,
            min_c=data["min_print_temp"] or None,
            max_c=data["max_print_temp"] or None,
        )
        bed = Temperature(
            target_c=data["bed_temp"] or None,
            min_c=data["min_bed_temp"] or None,
            max_c=data["max_bed_temp"] or None,
        )
        for temperature in (hotend, bed):
            if (temperature.min_c is not None and temperature.max_c is not None
                    and temperature.min_c > temperature.max_c):
                raise ValueError("Invalid temperature range")

        metadata_keys = {
            "barcode": MetadataKey.BARCODE,
            "color_name": MetadataKey.COLOR_NAME,
            "mfg_date": MetadataKey.MANUFACTURING_DATE,
            "mfg_time": "manufacturing_time",
            "serial": MetadataKey.SERIAL,
            "sku": MetadataKey.SKU,
            "data_url": "data_url",
            "tolerance": "diameter_tolerance_mm",
            "nozzle_diameter": "minimum_nozzle_diameter_mm",
            "target_vso": "target_volumetric_speed_mm3_s",
            "min_vso": "min_volumetric_speed_mm3_s",
            "max_vso": "max_volumetric_speed_mm3_s",
            "density": "density_g_cm3",
            "empty_spool_weight": "empty_spool_weight_g",
            "spool_core_diameter": "spool_core_diameter_mm",
            "mfi_temp": "mfi_temperature_c",
            "mfi_value": "mfi_value_g_min",
        }
        metadata = {key: str(data[field]) for field, key in metadata_keys.items() if data[field]}
        # Both load fields decode to kg. Before 2.004 the new bytes were reserved.
        load_kg = data["mfi_load"] if version >= 2004 else 0
        load_kg = load_kg or data["deprecated_mfi_load"]
        if load_kg:
            metadata["mfi_load_g"] = str(round(load_kg * 1000))

        if data["chamber_temp"] or (version >= 2002 and "chamber_temp" in present):
            # Zero explicitly means no chamber heating.
            metadata["chamber_target_c"] = str(data["chamber_temp"])

        manufacturer = data["manufacturer"] or None
        measured_weight = data["measured_weight"] or None
        # The current schema identifies a brand, which can be a product family.
        if version >= 2004 and manufacturer:
            metadata[MetadataKey.BRAND] = manufacturer
            manufacturer = None

        modifiers = (data["material_mod"],) if data["material_mod"] else None
        material = Material(data["material"], modifiers, data["diameter"] or None)

        return self.result(
            scan,
            Filament(
                manufacturer=manufacturer,
                material=material,
                appearance=Appearance(
                    colors_argb=tuple(colors) if colors else None,
                    transmission_distance_mm=data["td"] if "td" in present else None,
                ),
                spool=Spool(
                    nominal_filament_weight_g=data["weight"] or None,
                    measured_filament_weight_g=measured_weight if version < 2004 else None,
                    measured_gross_weight_g=measured_weight if version >= 2004 else None,
                    filament_length_m=data["measured_length"] or None,
                ),
                printing=Printing(hotend=hotend, bed=bed),
                drying=Drying(Temperature(max_c=data["max_dry_temp"] or None), data["dry_time"] or None),
                metadata=metadata,
            ),
        )
