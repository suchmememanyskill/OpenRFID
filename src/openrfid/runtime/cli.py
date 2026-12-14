import argparse
import configparser
import json
import logging
import threading
from pathlib import Path

from openrfid.parsers.anycubic import AnycubicTagProcessor
from openrfid.parsers.bambu import BambuTagProcessor
from openrfid.parsers.creality import CrealityTagProcessor
from openrfid.parsers.elegoo import ElegooTagProcessor
from openrfid.parsers.filaman import FilamanTagProcessor
from openrfid.parsers.openspool import OpenspoolTagProcessor
from openrfid.parsers.opentag3d import OpenTag3DTagProcessor
from openrfid.parsers.qidi import QidiTagProcessor
from openrfid.parsers.snapmaker import SnapmakerTagProcessor
from openrfid.parsers.spoolease import SpooleaseTagProcessor
from openrfid.parsers.tigertag import TigerTagProcessor

from .config import ConfigurableEntity, register_configurable_entity
from .config.configuration import Configuration, named_middleware
from .configured_parser import ConfiguredParser
from .controllers.moonraker_on_property_change import (
    MoonrakerOnPropertyChangeController,
)
from .controllers.moonraker_remote_method import MoonrakerRemoteMethodController
from .exporters.moonraker_socket import MoonrakerSocketExporter
from .exporters.webhook import WebhookExporter
from .service import Runtime

UNKEYED_PARSERS = {
    "anycubic_tag_processor": AnycubicTagProcessor,
    "elegoo_tag_processor": ElegooTagProcessor,
    "filaman_tag_processor": FilamanTagProcessor,
    "openspool_tag_processor": OpenspoolTagProcessor,
    "opentag3d_tag_processor": OpenTag3DTagProcessor,
    "qidi_tag_processor": QidiTagProcessor,
    "spoolease_tag_processor": SpooleaseTagProcessor,
    "tigertag_tag_processor": TigerTagProcessor,
}

KEYED_PARSERS = {
    "bambu_lab_tag_processor": BambuTagProcessor,
    "snapmaker_tag_processor": SnapmakerTagProcessor,
}


def consume_config(config: dict) -> Runtime:
    sections = {
        key: settings
        for key, settings in config.items()
        if key.partition(" ")[0]
        in {"replace_material", "require_material", "split_modifiers"}
    }
    named = named_middleware(sections)
    for key, settings in config.items():
        if key not in sections:
            register_configurable_entity(
                create_configurable_entity(key, settings, named)
            )
    return Runtime()


def create_configurable_entity(
    key: str, config: dict, named: dict | None = None
) -> ConfigurableEntity:
    key_split = key.split(" ", 2)
    kind = key_split[0]
    name = key_split[1] if len(key_split) > 1 else kind
    config = {**config, "__name": name}

    if kind in UNKEYED_PARSERS:
        return ConfiguredParser(config, UNKEYED_PARSERS[kind]())
    if kind in KEYED_PARSERS:
        return ConfiguredParser(
            config, KEYED_PARSERS[kind](key=config.get("key")), requires_key=True
        )

    match kind:
        case "configuration":
            return Configuration(config, named)
        case "output_pin":
            from .bus.output_pin import OutputPin

            return OutputPin(config)
        case "software_spi":
            from .bus.software_spi import SoftwareSPI

            return SoftwareSPI(config)
        case "fm175xx":
            from .reader.fm175xx.rfid import Fm175xx

            return Fm175xx(config)
        case "gpio_enabled_rfid_reader":
            from .reader.gpio_enabled_rfid_reader import GpioEnabledRfidReader

            return GpioEnabledRfidReader(config)
        case "creality_tag_processor":
            parser = CrealityTagProcessor(
                key=config.get("key"), encryption_key=config.get("encryption_key")
            )
            return ConfiguredParser(config, parser, requires_key=True)
        case "moonraker_socket_exporter":
            return MoonrakerSocketExporter(config)
        case "webhook_exporter":
            return WebhookExporter(config)
        case "moonraker_remote_method":
            return MoonrakerRemoteMethodController(config)
        case "moonraker_on_property_change":
            return MoonrakerOnPropertyChangeController(config)
        case _:
            raise ValueError(f"Unknown configurable entity type: {kind}")


def main():
    parser = argparse.ArgumentParser(description="Run the OpenRFID service")
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG)

    if not args.config.is_file():
        parser.error(f"Config file does not exist: {args.config}")
    if args.config.suffix == ".json":
        config = json.loads(args.config.read_text(encoding="utf-8"))
    elif args.config.suffix in (".ini", ".cfg"):
        cfg = configparser.ConfigParser(interpolation=None)
        cfg.read(args.config, encoding="utf-8")
        config = {section: dict(cfg.items(section)) for section in cfg.sections()}
        for section, settings in config.items():
            if section.partition(" ")[0] == "webhook_exporter" and "body_json" in settings:
                settings["body_json"] = json.loads(settings["body_json"])
    else:
        parser.error("Expected a .json, .ini, or .cfg configuration file")

    runtime = consume_config(config)
    for controller in runtime.controllers:
        threading.Thread(target=controller.loop, daemon=True).start()
    runtime.loop()
