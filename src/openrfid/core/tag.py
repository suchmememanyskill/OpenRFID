"""Data shared by tag readers and parsers."""

from dataclasses import dataclass

from .filament import Filament
from .scan_result import ScanResult


@dataclass
class TagAuthentication:
    hkdf_key_a: list[list[int]]
    hkdf_key_b: list[list[int]]


@dataclass(frozen=True)
class ParseResult:
    filament: Filament
    scan: ScanResult
    format_name: str
    source_processor: str


@dataclass(frozen=True)
class ProcessedResult(ParseResult):
    """The accepted filament and its decoded, pre-middleware value."""

    raw: Filament
