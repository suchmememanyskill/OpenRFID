"""Per-slot transmitter drive (cw_gsp / cw_gsn) on slots that share one FM175xx.

The SPI bus is replaced by a register file that logs every write; no GPIO/SPI
hardware is touched.
"""

import logging
import sys
from types import ModuleType

import pytest

GSN_ON, CW_GSP = 0x27, 0x28


class FakeSpi:
    """Register file behind the FM175xx SPI framing used by the driver."""

    def __init__(self):
        self.regs = {}
        self.writes = []

    def transfer(self, data):
        if data[0] & 0x80:
            return [0, self.regs.get((data[0] & 0x7E) >> 1, 0)]
        addr = data[0] >> 1
        self.regs[addr] = data[1]
        self.writes.append((addr, data[1]))
        return [0, 0]


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setitem(sys.modules, "gpiod", ModuleType("gpiod"))
    monkeypatch.setitem(sys.modules, "spidev", ModuleType("spidev"))
    import openrfid.runtime.config.config_manager as cm

    monkeypatch.setattr(cm, "LOADED_MODULES", [])

    from openrfid.runtime.config import (
        TYPE_OUTPUT_PIN,
        TYPE_SOFTWARE_SPI,
        ConfigurableEntity,
        register_configurable_entity,
    )
    from openrfid.runtime.reader.fm175xx.rfid import Fm175xx
    from openrfid.runtime.reader.gpio_enabled_rfid_reader import GpioEnabledRfidReader

    monkeypatch.setattr(
        "openrfid.runtime.reader.gpio_enabled_rfid_reader.sleep", lambda _: None
    )
    monkeypatch.setattr("time.sleep", lambda _: None)

    class Pin(ConfigurableEntity):
        def __init__(self, name):
            super().__init__({"__name": name}, TYPE_OUTPUT_PIN)
            self.level = None

        def set_high(self):
            self.level = True

        def set_low(self):
            self.level = False

    class Spi(ConfigurableEntity):
        def __init__(self, fake):
            super().__init__({"__name": "spi"}, TYPE_SOFTWARE_SPI)
            self.transfer = fake.transfer

    fake = FakeSpi()
    for entity in (Spi(fake), Pin("reset"), Pin("upper"), Pin("lower")):
        register_configurable_entity(entity)
    register_configurable_entity(
        Fm175xx({"__name": "chip", "spi": "spi", "reset_pin": "reset"})
    )

    def make_slot(slot, **extra):
        upper = slot % 2 == 0
        cfg = {
            "__name": f"slot_{slot}_reader",
            "slot": slot,
            "rfid_reader": "chip",
            "gpio_pins_high": "upper" if upper else "lower",
            "gpio_pins_low": "lower" if upper else "upper",
            **extra,
        }
        return GpioEnabledRfidReader(cfg)

    return fake, make_slot


def session(fake, slot_reader):
    fake.writes.clear()
    slot_reader.start_session()
    writes = list(fake.writes)
    slot_reader.end_session()
    return writes


def drive(writes):
    return dict(w for w in writes if w[0] in (GSN_ON, CW_GSP))


def test_default_writes_are_unchanged(env):
    fake, make_slot = env
    # Same register writes as before the option existed, in the same order.
    expected = [
        (0x12, 0x00),
        (0x13, 0x08),
        (0x15, 0x40),
        (0x24, 0x26),
        (0x0C, 0x10),
        (0x27, 0xF0),
        (0x28, 0x3F),
        (0x26, 0x60),
        (0x18, 0x84),
        (0x08, 0x00),
        (0x14, 0x03),
    ]
    assert session(fake, make_slot(2)) == expected
    assert session(fake, make_slot(3)) == expected


def test_selected_slot_gets_its_own_drive(env):
    fake, make_slot = env
    slot3 = make_slot(2, cw_gsp="0x10", cw_gsn="0x4")
    assert drive(session(fake, slot3)) == {GSN_ON: 0x40, CW_GSP: 0x10}


def test_each_value_is_independent(env):
    fake, make_slot = env
    assert drive(session(fake, make_slot(2, cw_gsp="16"))) == {
        GSN_ON: 0xF0,
        CW_GSP: 0x10,
    }
    assert drive(session(fake, make_slot(2, cw_gsn="4"))) == {
        GSN_ON: 0x40,
        CW_GSP: 0x3F,
    }


def test_switching_slots_does_not_leak(env):
    fake, make_slot = env
    slot3 = make_slot(2, cw_gsp="0x10", cw_gsn="0x4")
    slot4 = make_slot(3)
    full = {GSN_ON: 0xF0, CW_GSP: 0x3F}
    low = {GSN_ON: 0x40, CW_GSP: 0x10}
    seen = [drive(session(fake, r)) for r in (slot3, slot4, slot3, slot4, slot4, slot3)]
    assert seen == [low, full, low, full, full, low]
    # Registers hold the last session's value, but the next session rewrites both.
    assert (fake.regs[GSN_ON], fake.regs[CW_GSP]) == (0x40, 0x10)


def test_gpio_selection_is_unaffected(env):
    fake, make_slot = env
    slot3 = make_slot(2, cw_gsp="0x10")
    session(fake, slot3)
    from openrfid.runtime.config import get_required_configurable_entity_by_name

    assert get_required_configurable_entity_by_name("upper", "output_pin").level is True
    assert (
        get_required_configurable_entity_by_name("lower", "output_pin").level is False
    )


@pytest.mark.parametrize(
    "key,value",
    [
        ("cw_gsp", "0"),
        ("cw_gsp", "0x40"),
        ("cw_gsp", "-1"),
        ("cw_gsp", "abc"),
        ("cw_gsp", ""),
        ("cw_gsn", "0"),
        ("cw_gsn", "0x10"),
        ("cw_gsn", "abc"),
    ],
)
def test_invalid_values_fall_back_to_default(env, caplog, key, value):
    fake, make_slot = env
    with caplog.at_level(logging.WARNING):
        slot = make_slot(2, **{key: value})
    assert any(key in r.getMessage() for r in caplog.records)
    assert drive(session(fake, slot)) == {GSN_ON: 0xF0, CW_GSP: 0x3F}


def test_limits_are_accepted(env):
    fake, make_slot = env
    assert drive(session(fake, make_slot(2, cw_gsp="0x3F", cw_gsn="0xF"))) == {
        GSN_ON: 0xF0,
        CW_GSP: 0x3F,
    }
    assert drive(session(fake, make_slot(2, cw_gsp="1", cw_gsn="1"))) == {
        GSN_ON: 0x10,
        CW_GSP: 0x01,
    }
