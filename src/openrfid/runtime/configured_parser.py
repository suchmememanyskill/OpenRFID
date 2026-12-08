from dataclasses import replace

from openrfid.core import ParseResult, ScanResult
from openrfid.parsers import TagProcessor

from .config import TYPE_TAG_PROCESSOR, ConfigurableEntity


class ConfiguredParser(ConfigurableEntity):
    """Bind a standalone parser to a named entry in the application config."""

    def __init__(
        self, config: dict, parser: TagProcessor, *, requires_key: bool = False
    ):
        super().__init__(config, TYPE_TAG_PROCESSOR)
        self.parser = parser
        if requires_key and self.enabled and not getattr(parser, "key", None):
            self.logger.warning(
                "Disabling parser because no valid RFID reading key was configured"
            )
            self.enabled = False

    def parse(self, scan: ScanResult, data: bytes) -> ParseResult | None:
        result = self.parser.parse(scan, data)
        return (
            replace(result, source_processor=self.name) if result is not None else None
        )
