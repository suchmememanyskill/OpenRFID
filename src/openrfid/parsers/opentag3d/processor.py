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
from openrfid.parsers.ndef_tag_processor import NdefRecord, NdefTagProcessor

from .schema import MIME_TYPE, SCHEMAS, decode_payload, version_number

# Based on: https://opentag3d.info/spec.html, using spec.json as a backbone to make future updates easier
# See "Reader Implementation Guidelines" for record selection and version handling.

class OpenTag3DTagProcessor(NdefTagProcessor):
    format_name = "opentag3d"

    def process_ndef(self, scan_result: ScanResult, ndef_records: list[NdefRecord]) -> ParseResult | None:
        """Find the OpenTag3D MIME record without claiming records belonging to other formats."""
        # The spec identifies tags by application/opentag3d, not by a fixed
        # position in the NDEF message. TNF 0x02 identifies a MIME record.
        # Return None on no match so the runtime can try another processor.
        for record in ndef_records:
            if record.tnf == 0x02 and record.mime_type == MIME_TYPE:
                filament = self.__parse_opentag3d_payload(scan_result, record.payload)
                if filament is not None:
                    return filament
        return None

    def __parse_opentag3d_payload(self, scan_result: ScanResult, payload: bytes) -> ParseResult | None:
        """Select a compatible layout before decoding, and isolate failures to this record."""
        if payload is None or not isinstance(payload, (bytes, bytearray)):
            self.logger.error("OpenTag3D payload parsing failed: Invalid payload parameter")
            return None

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
            return self.__to_filament(scan_result, data, len(payload), schema)
        except ValueError as e:
            self.logger.error("OpenTag3D payload parsing failed: %s", e)
            return None
        except Exception as e:
            self.logger.exception("OpenTag3D payload parsing failed: %s", e)
            return None

    def __to_filament(
        self, scan: ScanResult, data: dict, payload_length: int, schema: dict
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
            "chamber_temp": "chamber_target_c",
            "target_vso": "target_volumetric_speed_mm3_s",
            "min_vso": "min_volumetric_speed_mm3_s",
            "max_vso": "max_volumetric_speed_mm3_s",
            "density": "density_g_cm3",
            "empty_spool_weight": "empty_spool_weight_g",
            "spool_core_diameter": "spool_core_diameter_mm",
            "mfi_temp": "mfi_temperature_c",
            "mfi_load": "mfi_load_g",
            "mfi_value": "mfi_value_g_min",
        }
        metadata = {key: str(data[field]) for field, key in metadata_keys.items() if data[field]}
        material = None
        if data["material"]:
            modifiers = (data["material_mod"],) if data["material_mod"] else None
            material = Material(data["material"], modifiers, data["diameter"] or None)
        elif data["diameter"]:
            metadata["diameter_mm"] = str(data["diameter"])

        return self.result(
            scan,
            Filament(
                manufacturer=data["manufacturer"] or None,
                material=material,
                appearance=Appearance(
                    colors_argb=tuple(colors) if colors else None,
                    transmission_distance_mm=data["td"] if "td" in present else None,
                ),
                spool=Spool(
                    nominal_filament_weight_g=data["weight"] or None,
                    measured_filament_weight_g=data["measured_weight"] or None,
                    filament_length_m=data["measured_length"] or None,
                ),
                printing=Printing(hotend=hotend, bed=bed),
                drying=Drying(Temperature(max_c=data["max_dry_temp"] or None), data["dry_time"] or None),
                metadata=metadata,
            ),
        )
