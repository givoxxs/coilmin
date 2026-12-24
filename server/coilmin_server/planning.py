"""Batches and plans as the API shows them, and the engine calls that need no search."""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from coilmin.certificate import carry_floor
from coilmin.compile import Compiled, compile_instance
from coilmin.domain import CoilRow, Constraints, OrderRow, RunRow, Settings
from coilmin.pricing import Floor
from coilmin.quick import floors_of, report

from .errors import ApiError
from .store import Store, dumps, now

log = logging.getLogger("coilmin.server")

DISPLAY_ONLY = {"name", "width_unit", "weight_unit"}  # changing these does not make a plan outdated
ISSUES_KEPT = 64  # batches whose data check is remembered
COMPILED_KEPT = 3  # batches kept ready for checking plans; 5,000 coils and orders of one grade take 200 MB
PARTS = ("settings", "constraints", "coils", "orders")


@dataclass(frozen=True)
class Data:
    """What a plan is made from."""

    settings: Settings
    coils: list[CoilRow]
    orders: list[OrderRow]
    constraints: Constraints

    @staticmethod
    def load(row: Mapping[str, Any] | sqlite3.Row) -> Data:
        """From the JSON texts of a stored batch or plan."""
        return Data(
            Settings.model_validate_json(row["settings"]),
            [CoilRow.model_validate(c) for c in json.loads(row["coils"])],
            [OrderRow.model_validate(o) for o in json.loads(row["orders"])],
            Constraints.model_validate_json(row["constraints"]),
        )

    def json(self) -> dict[str, Any]:
        return {
            "settings": self.settings.model_dump(mode="json"),
            "constraints": self.constraints.model_dump(mode="json"),
            "coils": [c.model_dump(mode="json") for c in self.coils],
            "orders": [o.model_dump(mode="json") for o in self.orders],
        }

    def columns(self) -> dict[str, str]:
        return {k: dumps(v) for k, v in self.json().items()} | {"data_key": self.key()}

    def key(self) -> str:
        """Equal for equal data and rules, in whatever order the rows are."""
        d = self.json()
        d["settings"] = {k: v for k, v in d["settings"].items() if k not in DISPLAY_ONLY}
        d["constraints"] = {k: sorted(v, key=dumps) for k, v in d["constraints"].items()}
        d |= {k: sorted(d[k], key=lambda row: row["id"]) for k in ("coils", "orders")}
        return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()


@dataclass
class Ready:
    """A batch in the planner's own numbers. Getting there is slow for thousands of rows of one grade."""

    source: tuple[str, ...]  # the texts it was made from: unlike `data_key` they differ when rows are only sorted or shown anew
    data: Data
    comp: Compiled
    floors: dict[str, tuple[Floor, Floor]] = field(default_factory=dict)  # total and metal, by the plan that proved them


def batch_columns(data: Data) -> dict[str, Any]:
    grades = sorted({c.grade for c in data.coils} | {o.grade for o in data.orders})
    return data.columns() | {"coil_count": len(data.coils), "order_count": len(data.orders), "grades": dumps(grades)}


class Planning:
    def __init__(self, store: Store):
        self._store = store
        self._issues: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
        self._ready: OrderedDict[str, Ready] = OrderedDict()  # by batch id
        self._lock = threading.Lock()

    # --- batches ----------------------------------------------------------------------------------------------

    def summaries(self) -> list[dict[str, Any]]:
        return [_batch_summary(row) for row in self._store.batches()]

    def batch(self, batch_id: str) -> dict[str, Any]:
        row = self._store.batch(batch_id)
        data = load_batch(row)
        plans = []
        for p in self._store.plans_of(batch_id):
            try:
                plans.append(_plan_summary(p, row["data_key"]))
            except (ValueError, TypeError):
                log.exception("plan %s is damaged and left out of batch %s", p["id"], batch_id)
        return {
            **{k: row[k] for k in ("id", "name", "rev", "created_at", "updated_at", "running_job")},
            "sample": bool(row["sample"]),
            **data.json(),
            "actual": json.loads(row["actual"]),
            "issues": self._data_check(row, data),
            "plans": plans,
        }

    def _data_check(self, row: sqlite3.Row, data: Data) -> list[dict[str, Any]]:
        """Kept as long as the data stays the same, for many more batches than `_compiled` can keep."""
        key = row["data_key"]
        with self._lock:
            if key in self._issues:
                self._issues.move_to_end(key)
                return self._issues[key]
        issues = [asdict(i) for i in self._compiled(row, data).comp.issues]
        with self._lock:
            _keep(self._issues, key, issues, ISSUES_KEPT)
        return issues

    def _compiled(self, row: sqlite3.Row, data: Data | None = None) -> Ready:
        source = tuple(row[p] for p in PARTS)
        with self._lock:
            ready = self._ready.get(row["id"])
        if ready is None or ready.source != source:
            data = data or load_batch(row)
            ready = Ready(source, data, compile_instance(data.settings, data.coils, data.orders, data.constraints))
        with self._lock:
            _keep(self._ready, row["id"], ready, COMPILED_KEPT)
        return ready

    # --- plans ------------------------------------------------------------------------------------------------

    def plan(self, plan_id: str) -> dict[str, Any]:
        row = self._store.plan(plan_id)
        settings = json.loads(row["settings"])
        return {
            **_plan_summary(row, row["batch_key"]),
            "batch_id": row["batch_id"],
            "runs": json.loads(row["runs"]),
            "view": stored_view(row),
            "issues": plan_issues(row),
            "groups": json.loads(row["groups"]) if row["groups"] else None,
            "width_unit": settings["width_unit"],
            "weight_unit": settings["weight_unit"],
        }

    def check(self, batch_id: str, runs: Sequence[RunRow], floor_from: str | None) -> dict[str, Any]:
        result = self._check(self._store.batch(batch_id), runs, floor_from)
        return {k: result[k] for k in ("feasible", "view", "run_problems", "issues")}

    def _check(self, row: sqlite3.Row, runs: Sequence[RunRow], floor_from: str | None = None) -> dict[str, Any]:
        """Price and rules of a plan that needs no search, against the floor that an earlier plan has proven."""
        ready = self._compiled(row)
        total, metal = self._floors(ready, floor_from) if floor_from else (None, None)
        return report(ready.comp, runs, total, metal, row["name"], now())

    def _floors(self, ready: Ready, plan_id: str) -> tuple[Floor, Floor] | tuple[None, None]:
        """The prices that plan has proven, worked out again for the data of today: so they hold even if that has changed."""
        if plan_id not in ready.floors:
            proven = json.loads(self._store.plan(plan_id)["certificate"])
            if not ready.comp.orders:
                return None, None
            old, total, metal = floors_of(proven)
            new = ready.comp.instance
            ready.floors[plan_id] = carry_floor(old, new, total, "total"), carry_floor(old, new, metal, "metal")
        return ready.floors[plan_id]

    def edited_plan(self, batch_id: str, runs: Sequence[RunRow], floor_from: str | None) -> dict[str, Any]:
        """Columns of a plan somebody made by hand. Runs the engine cannot express would silently be missing from the slit
        tickets, so they are refused."""
        row = self._store.batch(batch_id)
        result = self._check(row, runs, floor_from)
        if result["run_problems"]:
            fields = [{"path": f"runs.{p['run']}", "message": p["message"]} for p in result["run_problems"]]
            raise ApiError(422, "bad_runs", fields[0]["message"], fields=fields, run_problems=result["run_problems"])
        runs = [r for r in runs if r.strips]
        setups = [r["setup"] for r in result["view"]["runs"]]
        if setups != sorted(setups):  # the tickets follow this order: runs with the same knives come behind each other
            runs = [r for _, r in sorted(zip(setups, runs, strict=True), key=lambda x: x[0])]
            result = self._check(row, runs, floor_from)
        return plan_columns(self._compiled(row).data, row["name"], "edited", [r.model_dump(mode="json") for r in runs], result)

    def check_locks(self, row: sqlite3.Row, locked: Sequence[RunRow]) -> None:
        """A search keeps locked runs exactly as they are, so they have to be possible in the first place."""
        result = self._check(row, locked)
        problems = result["run_problems"] + result["view"]["problems"]
        if problems:
            text = f"The locked runs are not possible as they are: {problems[0]['message']}"
            raise ApiError(422, "bad_lock", text, problems=problems)


def _keep(kept: OrderedDict[str, Any], key: str, value: Any, most: int) -> None:
    kept[key] = value
    kept.move_to_end(key)
    while len(kept) > most:
        kept.popitem(last=False)


def load_batch(row: sqlite3.Row) -> Data:
    try:
        return Data.load(row)
    except ValueError as e:
        log.exception("batch %s cannot be read", row["id"])
        raise ApiError(500, "batch_damaged", "The stored data of this batch cannot be read. See the server log.") from e


def plan_columns(data: Data, title: str, kind: str, runs: list[dict[str, Any]], result: Mapping[str, Any]) -> dict[str, Any]:
    """What is stored for a plan: with the full data it was made from, so that it never changes afterwards.
    `result` is the worker's result event or the answer of `quick.report`."""
    view = result["view"]
    return {
        **data.columns(),
        "title": title,
        "kind": kind,
        "created_at": now(),
        "stopped": result.get("stopped"),
        "seconds": result.get("seconds"),
        "groups": dumps(result["groups"]) if result.get("groups") else None,
        "feasible": not view["problems"],
        "totals": dumps(view["totals"]),
        "issues": dumps(result["issues"]),
        "runs": dumps(runs),
        "view": dumps(view),
        "certificate": dumps(result["certificate"]),
    }


def stored_view(plan: sqlite3.Row) -> dict[str, Any]:
    view = json.loads(plan["view"])
    return view | {"totals": _without_empty_pct(view["totals"])}


def plan_issues(plan: sqlite3.Row) -> list[dict[str, Any]]:
    """An order without a usable coil is not in the view, so its issue carries the order as it was when the plan was made."""
    issues = json.loads(plan["issues"])
    left = {i["id"]: i for i in issues if i["scope"] == "order" and i["level"] == "error"}
    for order in json.loads(plan["orders"]) if left else ():
        if order["id"] in left:
            left[order["id"]]["order"] = order
    return issues


def _without_empty_pct(totals: dict[str, Any]) -> dict[str, Any]:
    """There is no percentage of no metal. Plans stored by earlier versions say 0, which looks like the best plan possible."""
    return totals if totals["metal_value"] else totals | {k: None for k in ("metal_pct", "metal_floor_pct") if k in totals}


def _batch_summary(row: sqlite3.Row) -> dict[str, Any]:
    """Never fails: a damaged batch has to stay in the list, or nobody could delete it."""
    grades: list[str] = []
    latest = None
    try:
        grades = json.loads(row["grades"])
        if row["latest_id"]:
            totals = _without_empty_pct(json.loads(row["latest_totals"]))
            latest = {
                "plan_id": row["latest_id"],
                "feasible": bool(row["latest_feasible"]),
                "metal_pct": totals["metal_pct"],
                "metal_floor_pct": totals.get("metal_floor_pct"),
                "orders_short": totals["orders_short"],
            }
    except (ValueError, KeyError, TypeError):
        log.exception("batch %s has damaged summary values", row["id"])
    return {
        **{k: row[k] for k in ("id", "name", "created_at", "updated_at", "running_job", "plans")},
        "sample": bool(row["sample"]),
        "coils": row["coil_count"],
        "orders": row["order_count"],
        "grades": grades,
        "latest": latest,
    }


def _plan_summary(row: sqlite3.Row, batch_key: str) -> dict[str, Any]:
    return {
        **{k: row[k] for k in ("id", "name", "kind", "created_at", "stopped", "seconds")},
        "stale": row["data_key"] != batch_key,
        "feasible": bool(row["feasible"]),
        "verified": None if row["verified"] is None else bool(row["verified"]),
        "totals": _without_empty_pct(json.loads(row["totals"])),
    }
