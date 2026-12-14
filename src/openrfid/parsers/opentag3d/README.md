# OpenTag3D

Enable offline reading with `[opentag3d_tag_processor]` in the configuration.
The processor supports the 2.x layout through specification 2.001. Newer 2.x
versions are attempted with a warning; other major versions are rejected.
No network access or extra dependencies are needed at runtime.

`schemas/v2.json` is an unmodified copy of the official
[spec.json](https://opentag3d.info/spec.json), version 2.001, downloaded on
2026-09-09. See the [specification](https://opentag3d.info/spec.html) and its
GPL-3.0 license. The schemas are loaded once on module import. Offsets, lengths,
types, and scaling come from JSON; the mapping to `Filament` is explicit.

## Updating support

1. Review the upstream schema changes and replace `schemas/v2.json` for compatible
   2.x updates. For an incompatible major release, add a separate schema file and
   register it in `schema.py`; retain existing layouts for older tags.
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
- The tag can provide both nominal and measured filament weight.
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
