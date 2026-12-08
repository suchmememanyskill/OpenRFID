# OpenRFID

OpenRFID decodes RFID filament tags. The standalone library is available with
`pip install .`. The printer service is available with
`pip install '.[runtime]'`. Linux GPIO readers use the system libgpiod 1.x
Python bindings. The service runs with `openrfid path/to/config.cfg` or
`python -m openrfid.runtime path/to/config.cfg`.

## Decode tags from another application

`openrfid.core` contains shared scan and filament models.
`openrfid.parsers` contains format-specific decoders. Pass the tag memory and
its scan metadata directly to the decoder.

```python
from openrfid.core import ScanResult, TagType
from openrfid.parsers.opentag3d import OpenTag3DTagProcessor

scan = ScanResult(TagType.MifareUltralight, uid, atqa, bcc, sak)
result = OpenTag3DTagProcessor().parse(scan, tag_memory)
if result is not None:
    print(result.filament.to_dict())
```

Classic format decoders can derive sector keys with `authenticate_tag(scan)`.
Pass the format credentials explicitly when constructing a decoder for a live
reader. Bambu and Snapmaker can decode already-read data without a sector key.
Creality additionally needs its encryption key when the payload is encrypted.

The parsed `Filament` contains optional material, appearance, spool, printing,
and drying groups. `metadata` is a flat string dictionary with common keys
defined by `MetadataKey`. Serialization omits absent values. An explicit
zero or empty sequence is preserved. The `ParseResult` carries scan metadata
and the decoder name. The physical tag UID is available as `result.scan.uid`.
Serialized `appearance` includes `colors_rgb_hex`, `colors_rgba_hex`, and
`colors_alpha_hex` alongside `colors_argb`. The hex strings are uppercase,
zero-padded, and in the same order as the packed colors.

## Configure the application pipeline

`openrfid.middleware` steps receive a `Filament` and return a filament or
`None` to reject it. `apply_middleware()` stops on the first rejection.
The runtime runs the pipeline in order once per decoded tag and sends the
processed filament to exporters subscribed to `tag_read`. A rejection emits
`tag_rejected` with the scan and an empty filament value.

```ini
[configuration]
middleware = split_fiber_modifiers, fill_missing_temperatures, midpoint_hotend, fold_fiber_modifiers, require_material
allowed_materials = PLA, PLA-CF, PETG

[webhook_exporter printer]
events = tag_read, tag_rejected
url = http://localhost/printer/filament
body_json_template = {{ filament | tojson }}
```

- `split_fiber_modifiers` extracts trailing CF and GF suffixes into material
  modifiers. Run it before profile lookup to allow fallback to the base material.
- `fill_missing_temperatures` fills gaps from a material profile. Python
  callers can supply profiles to `FillMissingTemperatures`.
- `midpoint_hotend` and `midpoint_bed` fill an absent target from both bounds.
  Place them after profile lookup when a profile target should take priority.
- `fold_fiber_modifiers` converts a base type and CF/GF modifiers into the
  corresponding printer label.
- `require_material` checks the application's `allowed_materials`.
  It uses OpenRFID's known materials when the configuration supplies no list.

Webhooks send the event, scan, parser, reader, and structured `filament` data
by default. Templates can use the same fields to build a destination-specific
request. The physical tag UID is available as `scan.uid` in the webhook.
