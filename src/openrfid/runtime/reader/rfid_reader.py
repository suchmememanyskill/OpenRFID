from abc import abstractmethod
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from openrfid.core.scan_result import ScanResult
from openrfid.runtime.config import TYPE_RFID_READER, ConfigurableEntity


class RfidReader(ConfigurableEntity):
    def __init__(self, config : dict):
        super().__init__(config, TYPE_RFID_READER)
        self.name = config["__name"]
        self.slot = int(config.get("slot", 0))

    def session_for_slot(self, config: dict) -> Callable[[], None]:
        """Bind any driver-specific slot settings once when loading configuration."""
        return self.start_session

    @contextmanager
    def session(self) -> Iterator[None]:
        self.start_session()
        try:
            yield
        finally:
            self.end_session()

    @abstractmethod
    def start_session(self):
        raise NotImplementedError("Subclasses must implement this method")
    
    @abstractmethod
    def end_session(self):
        raise NotImplementedError("Subclasses must implement this method")

    @abstractmethod
    def scan(self) -> ScanResult | None:
        raise NotImplementedError("Subclasses must implement this method")
