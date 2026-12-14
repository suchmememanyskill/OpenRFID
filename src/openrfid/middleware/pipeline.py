"""Run an ordered chain of filament transformations and validators."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from openrfid.core import Filament, ParseResult, ProcessedResult


@dataclass(frozen=True)
class Rejection:
    code: str
    message: str


FilamentMiddleware = Callable[[Filament], Filament | Rejection]


def apply_middleware(
    filament: Filament, steps: Iterable[FilamentMiddleware]
) -> Filament | Rejection:
    for step in steps:
        result = step(filament)
        if isinstance(result, Rejection):
            return result
        if not isinstance(result, Filament):
            raise TypeError(f"{step!r} must return a Filament or Rejection")
        filament = result
    return filament


def process_result(
    result: ParseResult, steps: Iterable[FilamentMiddleware]
) -> ProcessedResult | Rejection:
    """Apply the pipeline once and retain the decoded filament for comparison."""
    outcome = apply_middleware(result.filament, steps)
    if isinstance(outcome, Rejection):
        return outcome
    return ProcessedResult(
        filament=outcome,
        raw=result.raw if isinstance(result, ProcessedResult) else result.filament,
        scan=result.scan,
        format_name=result.format_name,
        source_processor=result.source_processor,
    )
