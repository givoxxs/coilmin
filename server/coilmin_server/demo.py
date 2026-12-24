"""The demo batches, read from the sample files through the same importer that reads the users' files."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from coilmin.domain import CoilRow, Constraints, OrderRow, RunRow, Settings

from . import importer
from .errors import ApiError
from .planning import Data, batch_columns
from .store import dumps

log = logging.getLogger("coilmin.server")

FILES = {"coils": "coils.csv", "orders": "orders.csv", "actual": "plan_that_was_run.csv"}
SETTINGS = {
    "metric": Settings(name="Demo slitting line", currency="EUR"),
    "inch": Settings.in_inches(name="Demo slitting line"),
}
# The words in the sample files that a person reads, for those who chose Vietnamese. Grades and American finishes stay.
VIETNAMESE = {
    "Auto Parts Ltd": "Linh kiện ô tô",
    "Cable Tray Inc": "Máng cáp điện",
    "Drywall Systems": "Khung thạch cao",
    "Furniture Plant": "Xưởng nội thất",
    "Profile Mill": "Xưởng cán xà gồ",
    "Shelving Co": "Xưởng kệ sắt",
    "Tube works A": "Ống thép A",
    "Tube works B": "Ống thép B",
    "pickled": "tẩy gỉ",
    "oiled": "phủ dầu",
    "galvanised": "mạ kẽm",
}
NAMES = {"metric": "Demo data (metric)", "inch": "Demo data (inch)"}


def demo_columns(samples: Path, kind: str, lang: str = "en") -> dict[str, Any]:
    """The demo plan was made under the default rules, so the demo brings its own line settings."""
    rows = {}
    for what, name in FILES.items():
        path = samples / kind / name
        try:
            data = path.read_bytes()
        except OSError as e:
            log.error("demo file %s cannot be read", path)
            raise ApiError(404, "sample_missing", "The demo data is not installed on this server.") from e
        guess = importer.inspect(data, name, what)
        result = importer.read(data, name, guess | {"kind": what})
        if result["errors"]:
            log.error("demo file %s has %d unreadable rows", path, len(result["errors"]))
        rows[what] = result["rows"]
    if lang == "vi":
        for row in [*rows["coils"], *rows["orders"]]:
            row |= {field: VIETNAMESE.get(row[field], row[field]) for field in ("customer", "finish") if field in row}
    data = Data(
        SETTINGS[kind],
        [CoilRow.model_validate(r) for r in rows["coils"]],
        [OrderRow.model_validate(r) for r in rows["orders"]],
        Constraints(),
    )
    actual = [RunRow.model_validate(r).model_dump(mode="json") for r in rows["actual"]]
    return batch_columns(data) | {"actual": dumps(actual), "sample": 1}
