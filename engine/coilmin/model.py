"""Resolved planning instance in exact integers (see docs/CERTIFICATE.md for units and meaning)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import cached_property
from math import gcd
from typing import Any

FORMAT = "coilmin-certificate"
VERSION = 1
MAX_GRID_STATES = 20_000  # 0.1 mm stays exact on a coil of 2 m


@dataclass(frozen=True, slots=True)
class Rules:
    min_remnant_nm: int | None = None
    min_remnant_g: int = 0
    setup_cost: int = 0
    max_runs_per_coil: int = 1


@dataclass(frozen=True, slots=True)
class Coil:
    id: str
    tooling: str
    width_nm: int
    weight_g: int
    edge_nm: int
    max_strips: int
    cost_rate: int
    scrap_rate: int
    remnant_rate: int
    handling_cost: int = 0
    return_rate: int = 0
    max_edge_nm: int | None = None
    allow_partial: bool = True
    min_run_g: int = 0
    min_return_g: int = 0
    locked: bool = False

    @property
    def cap(self) -> int:
        return self.width_nm - 2 * self.edge_nm

    @property
    def rest_g(self) -> int:
        """The least that planning leaves of a coil. The rules may allow any rest, but nobody puts a few grams back."""
        return max(1000, self.min_return_g)

    @property
    def trim_loss(self) -> int:
        return self.cost_rate - self.scrap_rate

    @property
    def remnant_loss(self) -> int:
        return self.cost_rate - self.remnant_rate


@dataclass(frozen=True, slots=True)
class Order:
    id: str
    width_nm: int
    target_g: int
    min_g: int
    max_g: int
    curve: tuple[tuple[int, int], ...]
    fill_rate: int = 0
    min_strip_g: int | None = None
    max_strip_g: int | None = None


@dataclass(frozen=True, slots=True)
class Run:
    coil: int
    consumed_g: int
    strips: tuple[tuple[int, int], ...]
    remnant_nm: int = 0
    segments: int = 1


@dataclass(frozen=True)
class Instance:
    coils: tuple[Coil, ...]
    orders: tuple[Order, ...]
    eligible: tuple[tuple[int, ...], ...]
    rules: Rules
    currency: str = "USD"
    units_per_currency: int = 1_000_000
    title: str = ""
    display: dict[str, str] = field(default_factory=lambda: {"width": "mm", "weight": "kg"})

    @cached_property
    def grid(self) -> tuple[int, ...]:
        """Width grid per coil: exact gcd of the eligible widths, coarser only if that is too fine."""
        out = []
        exact = {idx: gcd(*(self.orders[o].width_nm for o in idx)) for idx in set(self.eligible)}
        for c, idx in zip(self.coils, self.eligible, strict=True):
            g = exact[idx]
            if g and c.cap // g > MAX_GRID_STATES:
                g = -(-c.cap // MAX_GRID_STATES)
            out.append(g)
        return tuple(out)

    @cached_property
    def unit(self) -> int:
        """Money units that count as 1 in the linear programs: about the price of a kilogram.

        Solvers work with fixed tolerances, so a price of 25,000 per kg must look the same to them as one of 1."""
        return max(1, sorted(c.cost_rate for c in self.coils)[len(self.coils) // 2]) if self.coils else 1

    def to_json(self) -> dict[str, Any]:
        def plain(o: Any) -> dict[str, Any]:
            return {k: _thaw(getattr(o, k)) for k in o.__dataclass_fields__}

        return {
            "title": self.title,
            "currency": self.currency,
            "units_per_currency": self.units_per_currency,
            "display": dict(self.display),
            "rules": plain(self.rules),
            "coils": [plain(c) for c in self.coils],
            "orders": [plain(o) for o in self.orders],
            "eligible": [list(e) for e in self.eligible],
        }

    @staticmethod
    def from_json(d: dict[str, Any]) -> Instance:
        def build(cls: type, row: dict[str, Any]) -> Any:
            return cls(**{k: v for k, v in row.items() if k in cls.__dataclass_fields__})

        return Instance(
            coils=tuple(build(Coil, c) for c in d["coils"]),
            orders=tuple(build(Order, {**o, "curve": tuple((int(g), int(c)) for g, c in o["curve"])}) for o in d["orders"]),
            eligible=tuple(tuple(e) for e in d["eligible"]),
            rules=build(Rules, d["rules"]),
            currency=d["currency"],
            units_per_currency=d["units_per_currency"],
            title=d.get("title", ""),
            display=dict(d.get("display", {})),
        )

    def with_locks(self, locked: set[int]) -> Instance:
        return replace(self, coils=tuple(replace(c, locked=i in locked) for i, c in enumerate(self.coils)))


def _thaw(v: Any) -> Any:
    if isinstance(v, tuple):
        return [_thaw(x) for x in v]
    return v


def run_to_json(r: Run) -> dict[str, Any]:
    return {
        "coil": r.coil,
        "consumed_g": r.consumed_g,
        "strips": [list(s) for s in r.strips],
        "remnant_nm": r.remnant_nm,
        "segments": r.segments,
    }


def run_from_json(d: dict[str, Any]) -> Run:
    return Run(
        coil=d["coil"],
        consumed_g=d["consumed_g"],
        strips=tuple((o, n) for o, n in d["strips"]),
        remnant_nm=d.get("remnant_nm", 0),
        segments=d.get("segments", 1),
    )
