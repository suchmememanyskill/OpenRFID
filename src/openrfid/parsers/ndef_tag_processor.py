import io
from abc import abstractmethod

from openrfid.core import ParseResult, ScanResult
from openrfid.core.tag_types import TagType
from openrfid.parsers.mifare_ultralight_tag_processor import (
    MifareUltralightTagProcessor,
)

from .tag_processor import InvalidTagData

# Adapted from https://github.com/paxx12/SnapmakerU1-Extended-Firmware/blob/3c97d1d80309d817ad37f2daac8e436712cc7865/overlays/firmware-extended/13-rfid-support/root/home/lava/klipper/klippy/extras/filament_protocol_ndef.py

NDEF_URI_PREFIX_MAP = {
    0x00: "",
    0x01: "http://www.",
    0x02: "https://www.",
    0x03: "http://",
    0x04: "https://",
    0x05: "tel:",
    0x06: "mailto:",
    0x07: "ftp://anonymous:anonymous@",
    0x08: "ftp://ftp.",
    0x09: "ftps://",
    0x0A: "sftp://",
    0x0B: "smb://",
    0x0C: "nfs://",
    0x0D: "ftp://",
    0x0E: "dav://",
    0x0F: "news:",
    0x10: "telnet://",
    0x11: "imap:",
    0x12: "rtsp://",
    0x13: "urn:",
    0x14: "pop:",
    0x15: "sip:",
    0x16: "sips:",
    0x17: "tftp:",
    0x18: "btspp://",
    0x19: "btl2cap://",
    0x1A: "btgoep://",
    0x1B: "tcpobex://",
    0x1C: "irdaobex://",
    0x1D: "file://",
    0x1E: "urn:epc:id:",
    0x1F: "urn:epc:tag:",
    0x20: "urn:epc:pat:",
    0x21: "urn:epc:raw:",
    0x22: "urn:epc:",
    0x23: "urn:nfc:",
}


class NdefRecord:
    def __init__(
        self, payload: bytes, tnf: int, record_type: str = "", mime_type: str = ""
    ):
        self.tnf = tnf
        self.type = record_type
        self.mime_type = mime_type
        self.payload = payload


class NdefTagProcessor(MifareUltralightTagProcessor):
    def parse(self, scan_result: ScanResult, data: bytes) -> ParseResult | None:
        if scan_result.tag_type != TagType.MifareUltralight:
            return None
        return self.process_ndef(scan_result, self.__ndef_parse(data))

    def process_ndef(
        self, scan: ScanResult, records: list[NdefRecord]
    ) -> ParseResult | None:
        # A bad record should not mask a later usable record of the same format.
        invalid = None
        for record in records:
            try:
                result = self.parse_record(scan, record)
            except InvalidTagData as error:
                invalid = error
                continue
            if result is not None:
                return result
        if invalid is not None:
            raise invalid
        return None

    @abstractmethod
    def parse_record(self, scan: ScanResult, record: NdefRecord) -> ParseResult | None:
        """Decode one complete record if its format matches."""
        raise NotImplementedError

    def __ndef_parse(self, data: bytes) -> list[NdefRecord]:
        data_io = io.BytesIO(data)

        start_offset = 0
        if len(data) > 12 and data[0] != 0xE1:
            for i in range(min(16, len(data) - 4)):
                if data[i] == 0xE1 and (
                    data[i + 1] == 0x10 or data[i + 1] == 0x11 or data[i + 1] == 0x40
                ):
                    start_offset = i
                    break

        if start_offset > 0:
            data_io.seek(start_offset)

        cc = data_io.read(4)
        if len(cc) < 4 or cc[0] != 0xE1:
            return []

        records = []

        while True:
            base_tlv = data_io.read(2)
            if len(base_tlv) < 2:
                break

            tag = base_tlv[0]
            if tag == 0xFE:
                break

            tlv_len = base_tlv[1]
            if tlv_len == 0xFF:
                ext_len = data_io.read(2)
                if len(ext_len) < 2:
                    break
                tlv_len = (ext_len[0] << 8) | ext_len[1]

            if tag == 0x03:
                ndef_data = data_io.read(tlv_len)
                ndef_offset = 0

                while ndef_offset < len(ndef_data) - 2:
                    header = ndef_data[ndef_offset]
                    ndef_offset += 1

                    tnf = header & 0x07
                    sr_flag = (header >> 4) & 0x01
                    il_flag = (header >> 3) & 0x01

                    type_len = ndef_data[ndef_offset]
                    ndef_offset += 1

                    if sr_flag:
                        payload_len = ndef_data[ndef_offset]
                        ndef_offset += 1
                    else:
                        if ndef_offset + 4 > len(ndef_data):
                            break
                        payload_len = (
                            (ndef_data[ndef_offset] << 24)
                            | (ndef_data[ndef_offset + 1] << 16)
                            | (ndef_data[ndef_offset + 2] << 8)
                            | ndef_data[ndef_offset + 3]
                        )
                        ndef_offset += 4

                    id_len = 0
                    if il_flag:
                        if ndef_offset >= len(ndef_data):
                            break
                        id_len = ndef_data[ndef_offset]
                        ndef_offset += 1

                    if ndef_offset + type_len + id_len + payload_len > len(ndef_data):
                        break

                    record_type = ndef_data[
                        ndef_offset : ndef_offset + type_len
                    ].decode("ascii", errors="ignore")
                    ndef_offset += type_len

                    if id_len > 0:
                        ndef_offset += id_len

                    payload = bytes(ndef_data[ndef_offset : ndef_offset + payload_len])
                    ndef_offset += payload_len

                    if tnf == 0x02:
                        records.append(
                            NdefRecord(
                                payload,
                                tnf,
                                record_type=record_type,
                                mime_type=record_type,
                            )
                        )
                        self.logger.debug(
                            f"NDEF MIME record found: mime_type='{record_type}', payload_len={len(payload)}"
                        )
                    elif tnf == 0x01 and record_type == "U":
                        records.append(
                            NdefRecord(payload, tnf, record_type=record_type)
                        )
                        self.logger.debug(
                            f"NDEF URI record found: payload_len={len(payload)}"
                        )
            else:
                data_io.seek(tlv_len, 1)

        return records
