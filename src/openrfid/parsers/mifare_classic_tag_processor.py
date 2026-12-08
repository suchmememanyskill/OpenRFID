import hashlib
from abc import abstractmethod

from openrfid.core import ScanResult, TagAuthentication

from .tag_processor import TagProcessor


class MifareClassicTagProcessor(TagProcessor):
    @abstractmethod
    def authenticate_tag(self, scan: ScanResult) -> TagAuthentication | None:
        """Derive the format's sector keys using caller-supplied credentials."""
        raise NotImplementedError

    @staticmethod
    def validated_text_key(key: str | None, expected_hash: str) -> str | None:
        if key and hashlib.sha256(key.encode("utf-8")).hexdigest() == expected_hash.lower():
            return key
        return None

    @staticmethod
    def validated_hex_key(key: str | None, expected_hash: str) -> bytes | None:
        if not key:
            return None
        try:
            key_bytes = bytes.fromhex(key)
        except ValueError:
            return None
        if hashlib.sha256(key_bytes).hexdigest() == expected_hash.lower():
            return key_bytes
        return None
