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
from openrfid.parsers import InvalidTagData
from openrfid.parsers.opentag3d import OpenTag3DTagProcessor

scan = ScanResult(TagType.MifareUltralight, uid, atqa, bcc, sak)
try:
    result = OpenTag3DTagProcessor().parse(scan, tag_memory)
except InvalidTagData as error:
    print(f"Invalid OpenTag3D data: {error}")
else:
    if result is not None:
        print(result.filament.to_dict())
```

A decoder returns `None` if it cannot identify its format. Once it recognizes
the format, unusable data such as a missing material type raises
`InvalidTagData`. A decoder can try later matching NDEF records before raising.
For formats without a unique marker, recognition uses the available structure
and can be ambiguous. Choose the decoder explicitly when you know the format.

Classic format decoders can derive sector keys with `authenticate_tag(scan)`.
Pass the format credentials explicitly when constructing a decoder for a live
reader. Bambu and Snapmaker can decode already-read data without a sector key.
Creality additionally needs its encryption key when the payload is encrypted.

Every `Filament` has a `Material` with a nonempty, uppercase `type`. This
also applies to unknown labels and the decoded `.raw` filament. Modifiers,
brands and manufacturers retain their original case. Appearance, spool,
printing and drying are optional. A weight whose meaning is unspecified
is stored in `spool.reported_weight_g`.
`metadata` is a read-only copy of a flat string mapping with common keys
defined by `MetadataKey`. Use `dataclasses.replace` to return an updated
filament from middleware. Serialization omits absent values. An explicit
zero or empty sequence is preserved. The `ParseResult` carries scan metadata
and the decoder name. The physical tag UID is available as `result.scan.uid`.
Serialized `appearance` includes `colors_rgb_hex`, `colors_rgba_hex`, and
`colors_alpha_hex` alongside `colors_argb`. The hex strings are uppercase,
zero-padded, and in the same order as the packed colors.

The Anycubic, Bambu, Creality, Elegoo, QIDI and Snapmaker parsers use the
format's brand as a fallback for `metadata.brand`. A brand on the tag takes
precedence. Third-party spools can use the same format, so this fallback
doesn't establish who made the filament. The `manufacturer` and
`metadata.vendor` fields stay separate.

## Interpret a decoded filament

Parsers decode format-specific fields and retain text labels such as `PLA-S`.
Choose the interpretation for your application by supplying an ordered list
of functions. Each step takes a `Filament` and returns a `Filament` or
`Rejection(code, message)`. The first rejection stops the pipeline.

```python
from openrfid.middleware import (
    FillMissingTemperatures, Rejection,
    ReplaceMaterial, RequireMaterial, process_result,
)

def prepare_for_printer(parsed):
    outcome = process_result(parsed, [
        FillMissingTemperatures(),
        ReplaceMaterial({"PLA-S": "PLA"}),
        RequireMaterial({"PLA", "PETG"}),
    ])
    if isinstance(outcome, Rejection):
        print(outcome.code, outcome.message)
        return
    print(outcome.raw.material.type, outcome.filament.material.type)
    return outcome.filament
```

`process_result` accepts a `ParseResult` and returns a `ProcessedResult` or
`Rejection`. On success, `.raw` is the decoded filament before middleware,
`.filament` is the processed filament, and the scan and parser identifiers are
preserved. If you already have a `Filament`, call `apply_middleware(filament, steps)`
to get just the transformed filament or rejection.

## Configure the application pipeline

The runtime applies the configured steps once per decoded tag. By default
the list is empty. Named steps can be defined before or after the configuration.

```ini
[configuration]
middleware =
    modifiers, split_fiber_modifiers,
    fill_missing_temperatures, midpoint_bed, labels,
    fold_fiber_modifiers, supported

[replace_material modifiers]
PLA+ = PLA, +

[replace_material labels]
PLA-S = PLA
TPU-AMS = TPU

[require_material supported]
allowed = PLA, PLA-CF, PETG, TPU

[webhook_exporter printer]
events = tag_read, tag_rejected
url = http://localhost/printer/filament
```

Order matters. Here `PLA-S` gets its own bed target of 45 °C before the
printer receives `PLA`. Mapping it first would pick the PLA profile of 60 °C.
An explicit bed target from the tag always takes precedence.

- `[replace_material name]` maps a case-insensitive label to a type followed
  by optional comma-separated modifiers. The step preserves the original
  diameter and adds any new modifiers before the existing ones.
- `split_modifiers` splits combined modifier strings on whitespace. A named
  `[split_modifiers name]` section can set a different literal `separator`.
- `split_fiber_modifiers` moves trailing CF and GF suffixes into modifiers.
  Run it before profile lookup to allow fallback to the base material.
- `fill_missing_temperatures` fills missing hotend, bed and drying settings
  from a material profile. Use `fill_missing_hotend`, `fill_missing_bed` or
  `fill_missing_drying` individually or together to select specific groups.
  Drying includes both temperature and duration.
- `midpoint_hotend` and `midpoint_bed` fill an absent target from both bounds.
- `fold_fiber_modifiers` moves CF and GF into the material label.
- `require_material` checks the current type against `allowed_materials` in
  `[configuration]` or OpenRFID's known materials if omitted. A named
  `[require_material name]` section uses its own `allowed` list.

For example, `middleware = fill_missing_hotend, fill_missing_drying` leaves
the bed settings untouched. In Python, use
`FillMissingTemperatures(groups=("hotend", "drying"))` or pass a single name
such as `groups="bed"`. You can also supply your own profiles as the first argument.

The first matching profile wins, starting with the full material and modifiers,
then just the fiber modifiers, then the base type. Built-in hotend ranges
come from the v1 Creality presets and apply across tag formats. Generic TPU
uses the overlap of the two presets (210–240 °C), while TPU-HP uses 190–240 °C.
Profiles without a hotend range leave it unset. To calculate a missing target
from the bounds, run `midpoint_hotend` after filling the range.

## Webhook events

A successful `tag_read` includes `event`, `reader`, `scan`, `parse` and
the processed `filament`. The physical UID is available as `scan.uid`.
URL and body templates can also access `raw` on success, for example
`{{ raw.material.type | tojson }}`. Default webhook bodies omit `raw`.

A `tag_rejected` webhook includes the scan, a null filament and a
`rejection` object with `code` and `message`. When no decoder can produce
a valid result for a detected tag, the runtime emits `tag_parse_error`.
