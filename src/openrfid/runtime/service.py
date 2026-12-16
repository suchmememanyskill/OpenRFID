import logging
import time
from dataclasses import dataclass
from threading import Lock
from typing import cast

from openrfid.core import ParseResult, ProcessedResult, ScanResult
from openrfid.core.tag_types import TagType
from openrfid.middleware import Rejection, process_result
from openrfid.parsers.mifare_classic_tag_processor import MifareClassicTagProcessor
from openrfid.parsers.mifare_ultralight_tag_processor import (
    MifareUltralightTagProcessor,
)
from openrfid.runtime.config import (
    TYPE_CONFIGURATION,
    TYPE_CONTROLLER,
    TYPE_EXPORTER,
    TYPE_RFID_READER,
    TYPE_TAG_PROCESSOR,
    get_entities_by_type,
)
from openrfid.runtime.config.configuration import Configuration, default_configuration
from openrfid.runtime.controllers.controller import Controller
from openrfid.runtime.exporters.exporter import Exporter, ExporterEvent
from openrfid.runtime.reader.mifare_classic_reader import MifareClassicReader
from openrfid.runtime.reader.mifare_ultralight_reader import MifareUltralightReader
from openrfid.runtime.reader.rfid_reader import RfidReader

from .configured_parser import ConfiguredParser


REMOVAL_MISSES = 2


@dataclass
class ReaderState:
    reader: RfidReader
    retries_left: int = 0
    last_uid: bytes | None = None
    consecutive_misses: int = 0


class Runtime:
    def __init__(self):
        configs = cast(list[Configuration], get_entities_by_type(TYPE_CONFIGURATION))

        if len(configs) == 0:
            configs = [default_configuration()]
        elif len(configs) >= 2:
            logging.warning(f"Multiple configurations found, using the first one: {[config.name for config in configs]}")

        self.config = configs[0]

        # Controllers can request scans from other threads. Only tick owns retries.
        self._request_lock = Lock()
        self._pending: set[int] = set()
        self.readers: dict[int, ReaderState] = {}
        for reader in cast(list[RfidReader], get_entities_by_type(TYPE_RFID_READER)):
            if not reader.enabled:
                continue
            if reader.slot < 0 or reader.slot in self.readers:
                raise ValueError(f"Invalid or duplicate reader slot {reader.slot} for {reader.name}")
            self.readers[reader.slot] = ReaderState(reader)

        self.tag_processors : list[ConfiguredParser] = [x for x in cast(list[ConfiguredParser], get_entities_by_type(TYPE_TAG_PROCESSOR)) if x.enabled]
        self.exporters : list[Exporter] = [x for x in cast(list[Exporter], get_entities_by_type(TYPE_EXPORTER)) if x.enabled]
        self.controllers : list[Controller] = [x for x in cast(list[Controller], get_entities_by_type(TYPE_CONTROLLER)) if x.enabled]

        logging.debug(f"Tag processors: {','.join([processor.name for processor in self.tag_processors])}")
        logging.debug(f"Exporters: {','.join([exporter.name for exporter in self.exporters])}")

        for controller in self.controllers:
            controller.runtime = self # type: ignore

        self.mifare_classic_processors = [processor for processor in self.tag_processors if isinstance(processor.parser, MifareClassicTagProcessor)]
        self.mifare_ultralight_processors = [processor for processor in self.tag_processors if isinstance(processor.parser, MifareUltralightTagProcessor)]

    def _notify_exporters(
        self,
        scan: ScanResult | None,
        result: ProcessedResult | Rejection | None,
        reader: RfidReader,
        event: ExporterEvent,
    ):
        for exporter in self.exporters:
            if exporter.has_event(event):
                exporter.export_data(scan, result, reader, event=event)

    def _handle_tag_read(self, result: ParseResult, reader: RfidReader):
        scan = result.scan
        uid = scan.uid.hex().upper()
        outcome = process_result(result, self.config.middleware)
        if isinstance(outcome, Rejection):
            logging.info(
                "Rejected tag %s on %s (%s): %s", uid, reader.name, outcome.code, outcome.message
            )
            self._notify_exporters(scan, outcome, reader, ExporterEvent.TAG_REJECTED)
            return

        logging.info("Successfully read tag with UID %s on reader %s", uid, reader.name)
        self._notify_exporters(scan, outcome, reader, ExporterEvent.TAG_READ)

    def start_reading_tag(self, slot: int):
        if slot not in self.readers:
            logging.error("Invalid slot number: %s", slot)
            return
        with self._request_lock:
            self._pending.add(slot)

    def loop(self):
        while True:
            self.tick()
            time.sleep(self.config.read_interval_seconds)

    def tick(self):
        # Coalesce repeated requests per slot without holding a lock during I/O.
        with self._request_lock:
            pending, self._pending = self._pending, set()
        for slot, state in self.readers.items():
            if slot in pending:
                state.retries_left = self.config.read_retries
            if not self.config.auto_read_mode and state.retries_left <= 0:
                continue

            reader = state.reader
            try:
                scan, result, retry = self.process_reader_single(reader, state.last_uid)
            except Exception:
                logging.exception("Error processing reader %s", reader.name)
                scan, result, retry = None, None, False

            if self.config.auto_read_mode:
                if scan is not None:
                    state.consecutive_misses = 0
                    state.last_uid = scan.uid if result else None
                elif not retry:
                    # A duplicate scan or a reader exception is not a miss.
                    state.consecutive_misses = 0
                elif state.last_uid is not None:
                    state.consecutive_misses += 1
                    if state.consecutive_misses >= REMOVAL_MISSES:
                        state.last_uid = None
                        state.consecutive_misses = 0
                        self._notify_exporters(None, None, reader, ExporterEvent.TAG_NOT_PRESENT)

            if retry and state.retries_left > 1:
                state.retries_left -= 1
                continue

            state.retries_left = 0
            if result:
                self._handle_tag_read(result, reader)
            elif scan:
                self._notify_exporters(scan, None, reader, ExporterEvent.TAG_PARSE_ERROR)
            elif not self.config.auto_read_mode:
                self._notify_exporters(None, None, reader, ExporterEvent.TAG_NOT_PRESENT)

    def process_reader_single(
        self, reader: RfidReader, last_uid: bytes | None = None
    ) -> tuple[ScanResult | None, ParseResult | None, bool]:
        with reader.session():
            scan_result = reader.scan()
        if scan_result is None:
            logging.debug("No tag detected")
            return None, None, True
        
        if scan_result.uid == last_uid:
            logging.debug("Same tag detected as last read, skipping processing")
            return None, None, False

        logging.info(scan_result.pretty_text())

        filament = None
        retry = False
        if scan_result.tag_type == TagType.MifareClassic1k and isinstance(reader, MifareClassicReader):
            filament, retry = self.process_mifare_classic(reader, scan_result)
        elif scan_result.tag_type == TagType.MifareUltralight and isinstance(reader, MifareUltralightReader):
            filament, retry = self.process_mifare_ultralight(reader, scan_result)

        if filament:
            logging.info("Decoded by %s: %s", filament.source_processor, filament.filament.to_dict())
        else:
            logging.warning("Failed to read data from tag.")

        return (scan_result, filament, retry)

    @staticmethod
    def _same_tag(reader: RfidReader, original: ScanResult) -> bool:
        current = reader.scan()
        return (current is not None and current.uid == original.uid
                and current.tag_type == original.tag_type)

    def process_mifare_classic(self, reader: MifareClassicReader, scan_result: ScanResult) -> tuple[ParseResult | None, bool]:
        any_retryable = False

        for processor in self.mifare_classic_processors:
            with reader.session():
                if not self._same_tag(reader, scan_result):
                    logging.warning("Tag lost or changed before reading")
                    return None, True

                try:
                    auth = processor.parser.authenticate_tag(scan_result)
                except Exception:
                    logging.exception("Authentication error with %s", processor.name)
                    continue
                if auth is None:
                    continue

                card_data, retryable = reader.read_mifare_classic(scan_result, auth)

            if card_data is not None:
                logging.debug(f"Read MIFARE Classic card data: {card_data.hex().upper()}")
                result = processor.parse(scan_result, card_data)
                if result is not None:
                    return result, False
                continue

            logging.warning("Failed to read MIFARE Classic card data")
            if retryable:
                any_retryable = True

        return None, any_retryable
    
    def process_mifare_ultralight(self, reader: MifareUltralightReader, scan_result: ScanResult) -> tuple[ParseResult | None, bool]:
        with reader.session():
            if not self._same_tag(reader, scan_result):
                logging.warning("Tag lost or changed before reading")
                return None, True

            card_data = reader.read_mifare_ultralight(scan_result)

        if card_data is not None:
            logging.debug(f"Read MIFARE Ultralight card data: {card_data.hex().upper()}")

            for processor in self.mifare_ultralight_processors:
                logging.debug(f"Attempting to read with processor: {processor.name}")
                filament = processor.parse(scan_result, card_data)
                if filament is not None:
                    return filament, False

            return None, False
        else:
            logging.warning("Failed to read MIFARE Ultralight card data")
            return None, True
