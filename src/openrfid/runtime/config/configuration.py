from openrfid.core import Material
from openrfid.middleware import (
    FilamentMiddleware,
    FillMissingTemperatures,
    FillTemperatureMidpoints,
    ReplaceMaterial,
    RequireMaterial,
    SplitModifiers,
    fold_fiber_modifiers,
    normalize_material,
    split_fiber_modifiers,
)

from . import TYPE_CONFIGURATION
from .configurable_entity import ConfigurableEntity, string_list


def named_middleware(sections: dict) -> dict[str, FilamentMiddleware]:
    """Resolve named steps before constructing the application, in any section order."""
    steps: dict[str, FilamentMiddleware] = {}
    for section, settings in sections.items():
        kind, _, name = section.partition(" ")
        name = name.strip()
        if not name or name in steps:
            raise ValueError(f"Missing or duplicate middleware name in {section!r}")
        if kind == "replace_material":
            aliases = {}
            for label, target in settings.items():
                if not isinstance(target, str):
                    raise ValueError(
                        f"Invalid replacement for {label!r} in {section!r}"
                    )
                base, *modifiers = (part.strip() for part in target.split(","))
                if not base or not all(modifiers):
                    raise ValueError(
                        f"Empty replacement field for {label!r} in {section!r}"
                    )
                aliases[label] = Material(base, tuple(modifiers) or None)
            steps[name] = ReplaceMaterial(aliases)
        elif kind == "require_material":
            allowed = string_list(settings.get("allowed", []), "allowed")
            if not allowed:
                raise ValueError(f"Missing allowed materials in {section!r}")
            steps[name] = RequireMaterial(allowed)
        elif kind == "split_modifiers":
            steps[name] = SplitModifiers(settings.get("separator"))
        else:
            raise ValueError(f"Unknown middleware section {section!r}")
    return steps


class Configuration(ConfigurableEntity):
    def __init__(
        self, config: dict, named: dict[str, FilamentMiddleware] | None = None
    ):
        super().__init__(config, TYPE_CONFIGURATION)

        self.auto_read_mode = (
            str(config.get("auto_read_mode", "false")).lower() == "true"
        )
        self.read_interval_seconds = float(config.get("read_interval_seconds", 1))
        self.read_retries = int(config.get("retries", 3))

        allowed_materials = self.get_str_array_from_config("allowed_materials", True)
        steps: dict[str, FilamentMiddleware] = {
            "normalize_material": normalize_material,
            "split_modifiers": SplitModifiers(),
            "fill_missing_temperatures": FillMissingTemperatures(),
            "fill_missing_hotend": FillMissingTemperatures(groups="hotend"),
            "fill_missing_bed": FillMissingTemperatures(groups="bed"),
            "fill_missing_drying": FillMissingTemperatures(groups="drying"),
            "fold_fiber_modifiers": fold_fiber_modifiers,
            "midpoint_hotend": FillTemperatureMidpoints(hotend=True),
            "midpoint_bed": FillTemperatureMidpoints(bed=True),
            "require_material": RequireMaterial(allowed_materials)
            if allowed_materials
            else RequireMaterial(),
            "split_fiber_modifiers": split_fiber_modifiers,
        }
        for name, step in (named or {}).items():
            if name in steps:
                raise ValueError(f"Middleware name {name!r} shadows a built-in step")
            steps[name] = step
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
