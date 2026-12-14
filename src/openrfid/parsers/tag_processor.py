import logging
from abc import ABC, abstractmethod

from openrfid.core import Filament, ParseResult, ScanResult


class InvalidTagData(ValueError):
    """The format was recognized, but the tag cannot supply a valid filament."""


class TagProcessor(ABC):
    format_name: str

    @property
    def logger(self) -> logging.Logger:
        return logging.getLogger(f"openrfid.parsers.{self.format_name}")

    @abstractmethod
    def parse(self, scan: ScanResult, data: bytes) -> ParseResult | None:
        """Return None for a non-match, raise InvalidTagData for an invalid match."""
        raise NotImplementedError

    def result(self, scan: ScanResult, filament: Filament) -> ParseResult:
        return ParseResult(filament, scan, self.format_name, self.format_name)
