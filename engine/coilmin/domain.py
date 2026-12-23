"""What a planner types in or imports: line settings, coils, orders, a plan that was run, and one-off constraints.

Widths are millimetres, weights kilograms, money in the settings' currency. Inches and pounds are converted at the edges
(import, export, screen) and never reach this layer.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Id = Annotated[str, Field(min_length=1, max_length=80)]
Text = Annotated[str, Field(max_length=200)]
Width = Annotated[float, Field(gt=0, le=5000, allow_inf_nan=False)]
Gauge = Annotated[float, Field(gt=0, le=100, allow_inf_nan=False)]
Weight = Annotated[float, Field(gt=0, le=1_000_000, allow_inf_nan=False)]
Money = Annotated[float, Field(ge=0, le=1e12, allow_inf_nan=False)]
Percent = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Band(Model):
    """Line limits for coils up to a thickness. `None` in the last band means "and everything thicker"."""

    max_thickness_mm: Gauge | None = None
    edge_trim_mm: Annotated[float, Field(ge=0, le=200, allow_inf_nan=False)]
    max_cuts: Annotated[int, Field(ge=2, le=200)]
    min_strip_mm: Annotated[float, Field(ge=0, le=2000, allow_inf_nan=False)]


class Substitution(Model):
    """Coils of `coil_grade` may also serve orders for `order_grade`."""

    order_grade: Id
    coil_grade: Id


def default_bands() -> list[Band]:
    # medium line: cuts = min(30, 30 / thickness), trim = max(6.5 mm, 2 x thickness), taken at the thick end of each band
    rows = [(0.8, 6.5, 30, 35), (1.5, 6.5, 20, 30), (2.0, 6.5, 15, 30), (3.0, 6.5, 10, 30), (4.0, 8, 7, 50), (6.0, 12, 5, 50)]
    bands = [Band(max_thickness_mm=t, edge_trim_mm=e, max_cuts=c, min_strip_mm=m) for t, e, c, m in rows]
    return [*bands, Band(max_thickness_mm=None, edge_trim_mm=16, max_cuts=4, min_strip_mm=100)]


class Settings(Model):
    name: Text = "Slitting line"
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] = "USD"
    width_unit: Literal["mm", "in"] = "mm"
    weight_unit: Literal["kg", "t", "lb"] = "kg"

    bands: Annotated[list[Band], Field(min_length=1, max_length=30)] = Field(default_factory=default_bands)
    max_coil_width_mm: Width = 1600
    max_edge_mm: Annotated[float, Field(gt=0, le=1000, allow_inf_nan=False)] | None = 65
    max_runs_per_coil: Annotated[int, Field(ge=1, le=4)] = 1

    thickness_tolerance_mm: Annotated[float, Field(ge=0, le=5, allow_inf_nan=False)] = 0.02
    substitutions: Annotated[list[Substitution], Field(max_length=500)] = Field(default_factory=list)

    density_g_cm3: Annotated[float, Field(gt=0, le=25, allow_inf_nan=False)] = 7.85
    head_tail_m: Annotated[float, Field(ge=0, le=200, allow_inf_nan=False)] = 12

    price_per_kg: Annotated[float, Field(gt=0, le=1e9, allow_inf_nan=False)] = 1.1
    scrap_value_pct: Percent = 21
    keep_remnants: bool = True
    remnant_min_mm: Width = 100
    remnant_min_kg: Annotated[float, Field(ge=0, le=1_000_000, allow_inf_nan=False)] = 500
    remnant_value_pct: Percent = 75

    allow_partial: bool = True
    partial_min_run_kg: Annotated[float, Field(ge=0, le=1_000_000, allow_inf_nan=False)] = 1000
    partial_min_return_kg: Annotated[float, Field(ge=0, le=1_000_000, allow_inf_nan=False)] = 2000
    return_cost_pct: Percent = 1

    setup_minutes: Annotated[float, Field(ge=0, le=1440, allow_inf_nan=False)] = 45
    handling_minutes: Annotated[float, Field(ge=0, le=1440, allow_inf_nan=False)] = 15
    line_cost_per_hour: Money = 420

    under_pct: Percent = 10
    over_pct: Percent = 10
    small_order_kg: Annotated[float, Field(ge=0, le=1_000_000, allow_inf_nan=False)] = 450
    small_under_pct: Percent = 20
    small_over_pct: Percent = 20
    shortage_factor: Annotated[float, Field(ge=0, le=1000, allow_inf_nan=False)] = 5
    stock_strip_cost_pct: Percent = 5

    @classmethod
    def in_inches(cls, **changes: object) -> Settings:
        """The same medium line with limits that are round numbers in inches and pounds."""
        inch, lb = 25.4, 0.45359237
        rows = [(0.03, 0.25, 30, 1.375), (0.06, 0.25, 20, 1.25), (0.08, 0.25, 15, 1.25), (0.12, 0.25, 10, 1.25),
                (0.16, 0.3125, 7, 2), (0.24, 0.5, 5, 2), (None, 0.625, 4, 4)]  # fmt: skip
        bands = [
            Band(max_thickness_mm=t and round(t * inch, 6), edge_trim_mm=e * inch, max_cuts=c, min_strip_mm=m * inch)
            for t, e, c, m in rows
        ]
        values: dict[str, object] = {
            "width_unit": "in", "weight_unit": "lb", "currency": "USD", "bands": bands, "max_coil_width_mm": 62 * inch,
            "max_edge_mm": 2.5 * inch, "thickness_tolerance_mm": 0.001 * inch, "head_tail_m": 40 * 0.3048,
            "price_per_kg": round(0.5 / lb, 6), "remnant_min_mm": 4 * inch, "remnant_min_kg": 1000 * lb,
            "partial_min_run_kg": 2000 * lb, "partial_min_return_kg": 4000 * lb, "small_order_kg": 1000 * lb,
        }  # fmt: skip
        return cls(**(values | changes))  # type: ignore[arg-type]

    @model_validator(mode="after")
    def _bands_ascend(self) -> Settings:
        tops = [b.max_thickness_mm for b in self.bands]
        if any(t is None for t in tops[:-1]):
            raise ValueError("only the last thickness band may be open-ended")
        closed = [t for t in tops if t is not None]
        if closed != sorted(set(closed)):
            raise ValueError("thickness bands must be in ascending order without repeats")
        if self.max_edge_mm is not None and any(b.edge_trim_mm > self.max_edge_mm for b in self.bands):
            raise ValueError("the widest scrap edge must not be smaller than the edge trim of any band")
        return self


class CoilRow(Model):
    id: Id
    grade: Id
    thickness_mm: Gauge
    width_mm: Width
    weight_kg: Weight
    price_per_kg: Annotated[float, Field(gt=0, le=1e9, allow_inf_nan=False)] | None = None
    edge_trim_mm: Annotated[float, Field(ge=0, le=200, allow_inf_nan=False)] | None = None
    finish: Text = ""
    location: Text = ""


class OrderRow(Model):
    id: Id
    customer: Text = ""
    grade: Id
    thickness_mm: Gauge
    width_mm: Width
    weight_kg: Weight
    under_pct: Percent | None = None
    over_pct: Percent | None = None
    min_strip_kg: Weight | None = None
    max_strip_kg: Weight | None = None
    finish: Text = ""
    due: date | None = None
    kind: Literal["order", "stock"] = "order"  # "stock": a common width that may be cut to use up leftover width
    priority: Literal["must", "normal", "low"] = "normal"

    @model_validator(mode="after")
    def _strip_limits(self) -> OrderRow:
        if self.min_strip_kg and self.max_strip_kg and self.min_strip_kg > self.max_strip_kg:
            raise ValueError("the lightest strip coil allowed is heavier than the heaviest")
        return self


class StripCount(Model):
    order: Id
    count: Annotated[int, Field(ge=1, le=500)]


class RunRow(Model):
    """One pass of one coil through the slitter, as people describe it."""

    coil: Id
    strips: Annotated[list[StripCount], Field(max_length=200)]
    consumed_kg: Weight | None = None  # None: the whole coil
    keep_remnant: bool = False  # the leftover width goes back to stock instead of into the scrap


class Forbidden(Model):
    coil: Id
    order: Id


class Constraints(Model):
    forbidden: Annotated[list[Forbidden], Field(max_length=5000)] = Field(default_factory=list)
    skip_coils: Annotated[list[Id], Field(max_length=20000)] = Field(default_factory=list)
    skip_orders: Annotated[list[Id], Field(max_length=20000)] = Field(default_factory=list)
