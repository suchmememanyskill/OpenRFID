import logging
import time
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


class Runtime:
    def __init__(self):
        configs = cast(list[Configuration], get_entities_by_type(TYPE_CONFIGURATION))

        if len(configs) == 0:
            configs = [default_configuration()]
        elif len(configs) >= 2:
            logging.warning(f"Multiple configurations found, using the first one: {[config.name for config in configs]}")

        self.config = configs[0]

        self.rfid_readers : list[RfidReader] = [x for x in cast(list[RfidReader], get_entities_by_type(TYPE_RFID_READER)) if x.enabled]
        self.tag_processors : list[ConfiguredParser] = [x for x in cast(list[ConfiguredParser], get_entities_by_type(TYPE_TAG_PROCESSOR)) if x.enabled]
        self.exporters : list[Exporter] = [x for x in cast(list[Exporter], get_entities_by_type(TYPE_EXPORTER)) if x.enabled]
        self.controllers : list[Controller] = [x for x in cast(list[Controller], get_entities_by_type(TYPE_CONTROLLER)) if x.enabled]

        logging.debug(f"Tag processors: {','.join([processor.name for processor in self.tag_processors])}")
        logging.debug(f"Exporters: {','.join([exporter.name for exporter in self.exporters])}")

        for controller in self.controllers:
            controller.runtime = self # type: ignore

        self.mifare_classic_processors = [processor for processor in self.tag_processors if isinstance(processor.parser, MifareClassicTagProcessor)]
        self.mifare_ultralight_processors = [processor for processor in self.tag_processors if isinstance(processor.parser, MifareUltralightTagProcessor)]

        self.read_retries_left = [0] * len(self.rfid_readers)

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
        if slot < 0 or slot >= len(self.rfid_readers):
            logging.error(f"Invalid slot number: {slot}")
            return
        
        self.read_retries_left[slot] = self.config.read_retries
        logging.info(f"Received request to read tag on slot {slot} with {self.config.read_retries} retries")

    def loop(self):
        while True:
            for i, reader in enumerate(self.rfid_readers):
                if not self.config.auto_read_mode and self.read_retries_left[i] <= 0:
                    continue

                logging.debug(f"Processing reader {reader.name}, retries left: {self.read_retries_left[i]}")
                try:
                    scan_result, filament, retry = self.process_reader_single(reader)
                except Exception as e:
                    logging.exception(f"Error processing reader {reader.name}: {e}")
                    scan_result, filament, retry = None, None, False # Assume exceptions are not transient

                if retry and self.read_retries_left[i] <= 1:
                    retry = False # Don't allow retry if this is the last retry left

                if retry:
                    self.read_retries_left[i] -= 1
                    logging.info(f"No tag detected on reader {reader.name}, will retry, retries left: {self.read_retries_left[i]}")
                    continue
                
                if filament:
                    self._handle_tag_read(filament, reader)
                    self.read_retries_left[i] = 0
                elif scan_result:
                    logging.info(f"Detected tag with UID {scan_result.uid.hex().upper()} on reader {reader.name} but failed to read data")
                    self._notify_exporters(scan_result, None, reader, ExporterEvent.TAG_PARSE_ERROR)
                    self.read_retries_left[i] = 0
                elif self.config.auto_read_mode: # Auto-mode
                    # TODO: if tag was previously detected, it should at least once notify exporters about tag not present
                    logging.info(f"No tag detected on reader {reader.name}, but auto read mode is enabled, will retry")
                else: # Fatal non-retrable error
                    logging.info(f"No tag detected on reader {reader.name}")
                    self._notify_exporters(None, None, reader, ExporterEvent.TAG_NOT_PRESENT)
                    self.read_retries_left[i] = 0

            time.sleep(self.config.read_interval_seconds)

    def process_reader_single(self, reader: RfidReader) -> tuple[ScanResult|None, ParseResult|None, bool]:
        reader.start_session()
        scan_result = reader.scan()
        reader.end_session()
        if scan_result is None:
            logging.debug("No tag detected")
            return None, None, True
        
        uid = scan_result.uid.hex()
        
        if self.config.auto_read_mode and reader.is_same_tag(uid):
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
            reader.set_last_read_uid(uid)
        else:
            logging.warning("Failed to read data from tag.")

        return (scan_result, filament, retry)

    def process_mifare_classic(self, reader: MifareClassicReader, scan_result: ScanResult) -> tuple[ParseResult | None, bool]:
        any_retryable = False

        for processor in self.mifare_classic_processors:
            reader.start_session()

            if reader.scan() == None:
                logging.warning("Tag lost before reading")
                reader.end_session()
                return None, True

            logging.debug(f"Attempting to read with processor: {processor.name}")
            auth = processor.parser.authenticate_tag(scan_result)

            if auth is None:
                logging.warning("Authentication failed with processor, skipping processor")
                reader.end_session()
                continue

            card_data, retryable = reader.read_mifare_classic(scan_result, auth)
            reader.end_session()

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
        reader.start_session()

        if reader.scan() == None:
            logging.warning("Tag lost before reading")
            reader.end_session()
            return None, True

        card_data = reader.read_mifare_ultralight(scan_result)
        reader.end_session()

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
