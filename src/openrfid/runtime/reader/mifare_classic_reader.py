from abc import abstractmethod
from openrfid.runtime.reader.rfid_reader import RfidReader
from openrfid.core.scan_result import ScanResult
from openrfid.core import TagAuthentication

class MifareClassicReader(RfidReader):
    def __init__(self, config: dict):
        super().__init__(config)

    @abstractmethod
    def read_mifare_classic(self, scan_result : ScanResult, keys: TagAuthentication) -> tuple[bytes|None, bool]:
        """Reads data; returns (data, retryable) where None data signals failure."""
        raise NotImplementedError("Subclasses must implement this method")