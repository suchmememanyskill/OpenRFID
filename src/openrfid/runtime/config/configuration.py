from openrfid.middleware import (
    FillMissingTemperatures,
    FillTemperatureMidpoints,
    RequireMaterial,
    fold_fiber_modifiers,
    split_fiber_modifiers,
)

from . import TYPE_CONFIGURATION
from .configurable_entity import ConfigurableEntity


class Configuration(ConfigurableEntity):
    def __init__(self, config: dict):
        super().__init__(config, TYPE_CONFIGURATION)

        self.auto_read_mode = (
            str(config.get("auto_read_mode", "false")).lower() == "true"
        )
        self.read_interval_seconds = float(config.get("read_interval_seconds", 1))
        self.read_retries = int(config.get("retries", 3))

        allowed_materials = self.get_str_array_from_config("allowed_materials", True)
        steps = {
            "fill_missing_temperatures": FillMissingTemperatures(),
            "fold_fiber_modifiers": fold_fiber_modifiers,
            "midpoint_hotend": FillTemperatureMidpoints(hotend=True),
            "midpoint_bed": FillTemperatureMidpoints(bed=True),
            "require_material": RequireMaterial(allowed_materials)
            if allowed_materials
            else RequireMaterial(),
            "split_fiber_modifiers": split_fiber_modifiers,
        }
        try:
            self.middleware = tuple(
                steps[name]
                for name in self.get_str_array_from_config("middleware", True)
            )
        except KeyError as error:
            raise ValueError(
                f"Unknown middleware {error.args[0]!r} in configuration {self.name!r}"
            ) from error


def default_configuration() -> Configuration:
    return Configuration(
        {
            "__name": TYPE_CONFIGURATION,
        }
    )
