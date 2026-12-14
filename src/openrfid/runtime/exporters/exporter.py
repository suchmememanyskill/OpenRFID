from abc import abstractmethod
from enum import Enum

from openrfid.core import ProcessedResult, ScanResult
from openrfid.middleware import Rejection
from openrfid.runtime.config import TYPE_EXPORTER, ConfigurableEntity
from openrfid.runtime.reader.rfid_reader import RfidReader


class ExporterEvent(Enum):
    TAG_READ = "tag_read"
    TAG_PARSE_ERROR = "tag_parse_error"
    TAG_REJECTED = "tag_rejected"
    TAG_NOT_PRESENT = "tag_not_present"


class Exporter(ConfigurableEntity):
    def __init__(self, config: dict):
        super().__init__(config, TYPE_EXPORTER)
        events = self.get_str_array_from_config("events", True)
        if event := config.get("event", "").lower():
            events = [event]
        self.events = [ExporterEvent(event) for event in events]

        if not self.events:
            self.logger.error(
                "Exporter '%s' must have at least one event specified", self.name
            )

    def has_event(self, event: ExporterEvent) -> bool:
        return event in self.events

    @abstractmethod
    def export_data(
        self,
        scan: ScanResult | None,
        result: ProcessedResult | Rejection | None,
        reader: RfidReader,
        *,
        event: ExporterEvent,
    ):
        """Export a decoded result or a scan event."""
        raise NotImplementedError
