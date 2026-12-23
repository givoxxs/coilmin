"""Writes certificates of every flavour to tests/fixtures/certificates, for checkers that must not look at planner code."""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "samples")]

from coilmin.certificate import build
from coilmin.compile import compile_instance
from coilmin.domain import Constraints, Settings
from coilmin.evaluate import evaluate
from coilmin.model import FORMAT, VERSION, run_to_json
from coilmin.quick import check
from coilmin.search import solve
from instances import plans, random_instance
from make import by_hand, rows

OUT = ROOT / "tests" / "fixtures" / "certificates"


def certificate(inst, runs, total, metal) -> dict:
    ev = evaluate(inst, runs)
    return {
        "format": FORMAT, "version": VERSION, "created_at": "2026-12-23T00:00:00Z", **inst.to_json(), "title": "fixture",
        "plan": {"runs": [run_to_json(r) for r in runs]},
        "claims": {
            k: {"cost": c, "floor": f.value, "prices": f.prices, "levels": f.cuts}
            for k, c, f in (("total", ev.total, total), ("metal", ev.metal, metal))
        },
    }  # fmt: skip


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    kept = 0
    for seed in range(200):
        rng = random.Random(70_000 + seed)
        inst = random_instance(rng, coils=5, orders=6, odd=seed % 6 == 0)
        locked = []
        if seed % 4 == 3:
            one = [p for p in plans(inst, rng, limit=200) if len(p) == 1 and evaluate(inst, p).feasible]
            if one:
                locked = rng.choice(one)
                inst = inst.with_locks({locked[0].coil})
        res = solve(inst, 1.0, workers=2, seed=seed, locked_runs=locked)
        if not res.runs or not res.evaluation.feasible:
            continue
        (OUT / f"small-{kept:02d}.json").write_text(json.dumps(certificate(inst, res.runs, res.total_floor, res.metal_floor)))
        kept += 1
        if kept == 40:
            break
    settings = Settings(currency="EUR")
    coils, orders = rows(5)
    comp = compile_instance(settings, coils, orders, title="Demo data")
    res = solve(comp.instance, 20, 6)
    big = build(comp, res.runs, res.total_floor, res.metal_floor, "Demo data", "2026-12-23T08:00:00Z")
    (OUT / "demo.json").write_text(json.dumps(big, ensure_ascii=False))
    hand = check(settings, coils, orders, Constraints(), by_hand(settings, coils, orders), big, "Demo data, plan by hand")
    (OUT / "demo-by-hand.json").write_text(json.dumps(hand["certificate"], ensure_ascii=False))
    print(kept, "small certificates;", "demo", hand["view"]["totals"]["metal_cost"], "->", res.evaluation.metal / 1e6)
