"""Request bodies. The rows inside them are the engine's own models."""

from __future__ import annotations

from typing import Annotated, Literal

from coilmin.domain import CoilRow, Constraints, OrderRow, RunRow, Settings
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .config import MAX_ROWS, MAX_SECONDS, MIN_SECONDS

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
PlanId = Annotated[str, Field(max_length=80)]
Coils = Annotated[list[CoilRow], Field(max_length=MAX_ROWS)]
Orders = Annotated[list[OrderRow], Field(max_length=MAX_ROWS)]
Runs = Annotated[list[RunRow], Field(max_length=MAX_ROWS)]

WidthUnit = Literal["mm", "in"]
WeightUnit = Literal["kg", "t", "lb"]
Kind = Literal["coils", "orders", "actual"]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Body):
    password: Annotated[str, Field(max_length=1000)]


class Line(Body):
    settings: Settings


class Search(Body):
    query: Name
    exclude: PlanId | None = None
    offset: int = Field(default=0, ge=0)


class NewBatch(Body):
    name: Name | None = None  # only the demo has a name of its own
    line_id: str | None = None
    settings: Settings | None = None  # instead of those of the line
    sample: Literal["metric", "inch"] | None = None
    lang: Annotated[str, Field(max_length=20)] = "en"  # of the names in the demo data


class BatchPatch(Body):
    """Absent and null both mean: leave it as it is."""

    rev: int
    name: Name | None = None
    settings: Settings | None = None
    coils: Coils | None = None
    orders: Orders | None = None
    constraints: Constraints | None = None
    actual: Runs | None = None


class Rename(Body):
    name: Name


class Solve(Body):
    seconds: Annotated[float, Field(ge=MIN_SECONDS, le=MAX_SECONDS, allow_inf_nan=False)]
    locked: Runs = []
    start_plan: PlanId | None = None
    name: Name = "Plan"  # the plan is called this and a number


class Check(Body):
    runs: Runs
    floor_from: PlanId | None = None


class EditedPlan(Check):
    name: Name


class Advice(Body):
    step_mm: Annotated[float, Field(ge=1, le=500, allow_inf_nan=False)] = 10
