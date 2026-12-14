"""Known base materials and explicitly supported printer labels."""

from openrfid.core import MaterialType

VALID_BASE_MATERIALS = frozenset(
    {
        *(material.value for material in MaterialType),
        "ABS-CF",
        "ABS-GF",
        "ASA-CF",
        "ASA-GF",
        "PA-CF",
        "PA-GF",
        "PA6-CF",
        "PA6-GF",
        "PA11-CF",
        "PA11-GF",
        "PA12-CF",
        "PA12-GF",
        "PAHT-CF",
        "PAHT-GF",
        "PC-CF",
        "PE-CF",
        "PE-GF",
        "PEI-1010-CF",
        "PEI-1010-GF",
        "PEI-9085-CF",
        "PEI-9085-GF",
        "PEEK-CF",
        "PEEK-GF",
        "PEKK-CF",
        "PET-CF",
        "PET-GF",
        "PETG-CF",
        "PETG-GF",
        "PLA-CF",
        "PLA-GF",
        "PP-CF",
        "PP-GF",
        "PPA-CF",
        "PPA-GF",
        "PPS-CF",
    }
)
