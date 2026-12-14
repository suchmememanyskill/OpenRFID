"""Framing shared by Moonraker controllers and exporters."""

import json

MESSAGE_TERMINATOR = b"\x03"


def encode_message(message: dict) -> bytes:
    return json.dumps(message).encode("utf-8") + MESSAGE_TERMINATOR
