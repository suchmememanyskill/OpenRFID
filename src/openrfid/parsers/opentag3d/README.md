# OpenTag3D

Enable offline reading with `[opentag3d_tag_processor]` in the configuration.
The processor supports the 2.x layout through specification 2.004. Newer 2.x
versions are attempted with a warning; other major versions are rejected.
No network access or extra dependencies are needed at runtime.

`schemas/v2.json` is an unmodified copy of the official
[spec.json](https://opentag3d.info/spec.json), version 2.004, downloaded on
2026-12-14. See the [specification](https://opentag3d.info/spec.html) and its
GPL-3.0 license. The schemas are loaded once on module import. Offsets, lengths,
types, and scaling come from JSON. The mapping to `Filament` is explicit.

## Updating support

1. Review the upstream schema changes and replace `schemas/v2.json` for compatible
   2.x updates. For an incompatible major release, add a separate schema file and
   register it in `schema.py`. Retain existing layouts for older tags.
2. Add decoding for any new field types. Newly declared fields of existing types
   are automatically decoded internally. Exporting them requires an explicit
   mapping to a `Filament` field or a metadata key.
3. Update the adapter only when new fields need common `Filament` mappings
   or their meaning changes. A schema update cannot implement semantic changes.
4. Add independent binary fixtures and expected YAML results, then run `pytest`.
   Do not regenerate expected values from the decoder or generate fixture offsets
   from the schema being tested. Verify physical NTAG215 reads before release.

## Mapping choices

- Shared filament properties populate typed groups. Additional fields such as
  SKU, barcode, and chamber temperature populate the metadata dictionary.
- The memory-map decoder zero-fills missing payload bytes. The filament mapping
  omits missing dates and temperatures. Invalid dates and malformed UTF-8 reject
  the record.
- Targets and bounds are separate fields. Missing bounds stay absent.
- Primary color is retained even when transparent. Transparent-black secondary
  colors mark unused slots. Exported colors use ARGB.
- Target weight is nominal filament weight. Through
  [2.003](https://github.com/GooborgStudios/OpenTag3D/blob/v2.003/_data/spec.json)
  measured weight is filament alone (`spool.measured_filament_weight_g`).
  From 2.004 it includes the spool (`spool.measured_gross_weight_g`).
  Measured weight and `spool.filament_length_m` describe production measurements.
  They do not track remaining inventory.
- From 2.004, the brand field populates `metadata.brand`. Earlier versions
  identify the manufacturer. From 2.002 an explicit zero chamber target
  indicates no heating.
- `metadata.mfi_load_g` stays in grams. Version 2.004 prefers the new
  two-byte field and falls back to the deprecated one-byte field when absent
  or zero. Older versions ignore the reserved bytes.
- The physical tag UID is available on the scan. The tag's serial or batch ID
  is available in filament metadata.
- The material type must be nonempty. Consumers can validate its name with
  middleware after decoding. If all matching records are unusable, the parser
  raises `InvalidTagData`. It returns `None` if no OpenTag3D record was found.
- This adds reading, not tag writing or OpenTag3D 1.x support. The physical reader's
  existing NTAG215-sized read limit is unchanged.

The existing shared NDEF parser limitations also apply to this processor,
including NULL TLV padding and incomplete validation of malformed or chunked
messages. Parser hardening should be a separate change with shared-format tests.
