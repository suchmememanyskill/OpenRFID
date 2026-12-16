from dataclasses import replace

from openrfid.core import ParseResult, ScanResult
from openrfid.parsers import InvalidTagData, TagProcessor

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
        try:
            result = self.parser.parse(scan, data)
        except InvalidTagData as error:
            # Keep the scan and let other configured parsers try this dump.
            self.logger.warning("Invalid %s data: %s", self.name, error)
            return None
        except Exception:
            self.logger.exception("Unexpected error decoding with %s", self.name)
            return None
        return (
            replace(result, source_processor=self.name) if result is not None else None
        )
