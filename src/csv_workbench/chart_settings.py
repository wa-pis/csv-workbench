"""Validated immutable chart preferences, independent of data access and Qt."""

from collections.abc import Mapping
from dataclasses import dataclass, fields

CHART_KINDS = ("bar", "line", "histogram")
CHART_AGGREGATES = ("count", "sum", "average", "min", "max")
CHART_TYPES = ("text", "integer", "number", "date")
CHART_REDUCTIONS = ("error", "top")


@dataclass(frozen=True)
class ChartSettings:
    kind: str = "bar"
    x: str = ""
    y: str | None = None
    aggregate: str = "count"
    x_type: str = "text"
    reduction: str = "error"

    def __post_init__(self):
        if (
            not isinstance(self.kind, str) or self.kind not in CHART_KINDS
            or not isinstance(self.x, str)
            or (self.y is not None and (not isinstance(self.y, str) or not self.y))
            or not isinstance(self.aggregate, str) or self.aggregate not in CHART_AGGREGATES
            or not isinstance(self.x_type, str) or self.x_type not in CHART_TYPES
            or not isinstance(self.reduction, str) or self.reduction not in CHART_REDUCTIONS
        ):
            raise ValueError("Invalid chart settings.")
        if not self.x:
            if self.to_tuple() != ("bar", "", None, "count", "text", "error"):
                raise ValueError("Choose a chart grouping column.")
            return
        if self.aggregate == "count" and self.y is not None:
            raise ValueError("A count chart does not use a numeric value column.")
        if self.aggregate != "count" and self.y is None:
            raise ValueError("Choose a numeric value column for this chart aggregation.")
        if self.kind == "histogram" and (
            self.x_type not in {"integer", "number", "date"}
            or self.aggregate != "count" or self.y is not None
        ):
            raise ValueError("A histogram needs an integer, number or date column and row counts.")

    def to_tuple(self):
        return (self.kind, self.x, self.y, self.aggregate, self.x_type, self.reduction)


def parse_chart_settings(value):
    """Return six primitive immutable fields, or () for an unconfigured chart.

    Sessions use JSON arrays; a complete named mapping is accepted for callers
    without allowing misspelled/future options to be silently discarded.
    """
    if isinstance(value, ChartSettings):
        setting = value
    elif isinstance(value, (tuple, list)):
        if not value:
            return ()
        if len(value) != 6:
            raise ValueError("Invalid chart settings.")
        setting = ChartSettings(*value)
    elif isinstance(value, Mapping):
        if set(value) != {item.name for item in fields(ChartSettings)}:
            raise ValueError("Invalid chart settings fields.")
        setting = ChartSettings(**value)
    else:
        raise ValueError("Invalid chart settings.")  # noqa: TRY004
    return setting.to_tuple() if setting.x else ()


def chart_settings(value):
    """Return the configured settings, or None when the chart is disabled."""
    parsed = parse_chart_settings(value)
    return ChartSettings(*parsed) if parsed else None


def chart_columns(value):
    setting = chart_settings(value)
    return (frozenset(name for name in (setting.x, setting.y) if name is not None)
            if setting else frozenset())
