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

Enable FilaMan and OpenSpool independently with `[filaman_tag_processor]`
and `[openspool_tag_processor]`. Each reads only its own JSON protocol.
Missing weights, temperatures and colors stay absent after decoding.

TigerTag exposes a nonempty UTF-8 custom message as `metadata.message`.
The field holds up to 28 bytes of free text and can include emoji.

## Interpret a decoded filament

Parsers decode format-specific fields. The Bambu parser resolves known
support descriptions, including Support W (`PLA-S`) and Support G (`PA-S`).
It preserves the original strings in `metadata.filament_type` and
`metadata.detailed_type` for those tags. PVA stays separate.

Choose the interpretation for your application by supplying an ordered list
of functions. Each step takes a `Filament` and returns a `Filament` or
`Rejection(code, message)`. The first rejection stops the pipeline.

```python
from openrfid.middleware import (
    FillMissingTemperatures, Rejection, RequireMaterial,
    normalize_material, process_result,
)

def prepare_for_printer(parsed):
    outcome = process_result(parsed, [
        normalize_material,
        FillMissingTemperatures(),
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
    normalize_material, split_modifiers, split_fiber_modifiers,
    fill_missing_hotend, fill_missing_bed, midpoint_bed,
    fold_fiber_modifiers, supported

[require_material supported]
allowed = ABS, PA, PLA, PLA-CF, PETG, TPU

[webhook_exporter printer]
events = tag_read, tag_rejected
url = http://localhost/printer/filament
```

### Built-in middleware

| Step | Effect |
| --- | --- |
| `normalize_material` | Expands known labels into a base type and modifier. Existing modifiers and diameter are preserved. |
| `split_modifiers` | Splits each modifier on whitespace, keeping the order. |
| `split_fiber_modifiers` | Moves trailing `-CF` and `-GF` suffixes from the type into modifiers. |
| `fold_fiber_modifiers` | Moves `CF` and `GF` modifiers back into the type for printers that expect suffixes. |
| `fill_missing_hotend` | Fills missing hotend settings from the matching profile. |
| `fill_missing_bed` | Fills missing bed settings from the matching profile. |
| `fill_missing_drying` | Fills missing drying temperature and duration. |
| `fill_missing_temperatures` | Fills all three groups in one step. |
| `midpoint_hotend` | Calculates a missing hotend target from two finite, ordered bounds. |
| `midpoint_bed` | Calculates a missing bed target from two finite, ordered bounds. |
| `require_material` | Rejects types outside `allowed_materials` in `[configuration]`, defaulting to OpenRFID's known materials. |

`normalize_material` matches complete labels. It turns `PLA+` into `PLA` with
`+`, `TPU-AMS` into `TPU` with `AMS`, and `PLA-S`, `ABS-S` and `PA-S` into their
base types with `Support`. It also recognizes `PLA-Silk`, `PLA-Matte` and
`PLA-Luminous`. Both `PLA-High Speed` and `PLA?High?Speed` become `PLA` with
the modifier `High Speed`. Unknown labels pass through unchanged.

### Named middleware

Use the section name in the pipeline, as with `supported` above.

- `[replace_material name]` maps a case-insensitive label to a type followed
  by optional comma-separated modifiers. The step preserves the original
  diameter and adds new modifiers before existing ones. If the type alone
  has no match, the step tries the type and first modifier together, as in
  `PLA-High Speed`. To override a built-in mapping, place your step before
  `normalize_material`.
- `[split_modifiers name]` accepts a literal `separator` instead of whitespace.
- `[require_material name]` checks the current type against its own `allowed` list.
  Place it after `fold_fiber_modifiers` to validate labels such as `PLA-CF`.

### Temperature profiles

For example, `middleware = fill_missing_hotend, fill_missing_drying` leaves
the bed settings untouched. In Python, use
`FillMissingTemperatures(groups=("hotend", "drying"))` or pass a single name
such as `groups="bed"`. You can also supply your own profiles as the first argument.

The first matching profile wins. Lookup tries the full type and modifiers,
then the original alias for a recognized modifier, then just the fiber
modifiers, then the base type. For example, `PLA` with `Support` uses the
`PLA-S` bed target of 45 °C, while ordinary `PLA` uses 60 °C. Values supplied by
the tag take precedence.

Built-in hotend ranges
come from the v1 Creality presets and apply across tag formats. Generic TPU
uses the overlap of the two presets (210–240 °C), while TPU-HP uses 190–240 °C.
Profiles without a hotend range leave it unset. To calculate a missing target
from the bounds, run `midpoint_hotend` after filling the range.

## Webhook events

In CFG and INI files, set `headers` to a JSON object of strings, for example
`headers = {"X-Source": "OpenRFID"}`. Use `body_json` for static JSON or
`body_json_template` for a Jinja template. In JSON configuration files,
use native JSON values.

A successful `tag_read` includes `event`, `reader`, `scan`, `parse` and
the processed `filament`. The physical UID is available as `scan.uid`.
URL and body templates can also access `raw` on success, for example
`{{ raw.material.type | tojson }}`. Default webhook bodies omit `raw`.

URL and body templates use Jinja's `ChainableUndefined`. For example,
`{{ filament.printing.hotend.min_c | default(0) }}` returns 0 even when
`printing` or `hotend` is absent. Use `is defined` to omit a missing field
while keeping an explicit zero. A misspelled field also triggers the fallback.

A `tag_rejected` webhook includes the scan, a null filament and a
`rejection` object with `code` and `message`. When no decoder can produce
a valid result for a detected tag, the runtime emits `tag_parse_error`.

## Multicolor tags

OpenSpool, Snapmaker and TigerTag expose `appearance.color_mode` as `gradient` or
`segmented` when known. OpenSpool uses 0 for gradients and 1 for segments.
Snapmaker uses 0 for segments and nonzero for gradients. Its original byte
is also available as `metadata.multi_color_mode`.

TigerTag uses the registry's color count for the second aspect, falling back
to the first if needed. Bicolor and Tricolor are segmented. Rainbow is a
gradient. Additional RGB colors share the first color's alpha.

OpenSpool colors include valid `additional_color_hexes` in order. Numeric
alpha is decimal, string alpha is hexadecimal, and missing or malformed
alpha defaults to opaque. The U1 webhook example sends only the first color.

## Moonraker Unix socket exporter

Use the same events and template variables as a webhook, including `raw`
on success and `rejection` on rejection. For example, to clear a U1 slot
when a tag is absent, replace the corresponding webhook with this section.

```ini
[moonraker_socket_exporter clear_slot]
event = tag_not_present
moonraker_socket_path = /oem/printer_data/comms/moonraker.sock
rpc_method = printer.filament_detect.set
params_json_template = {"channel": {{ reader.slot }}, "info": {}}
timeout = 5
```

Set `params_json` for static parameters (a JSON object or array). Omit both
parameter settings to send a request without parameters. The timeout covers
the connection and the wait for the matching response. Errors are logged.
