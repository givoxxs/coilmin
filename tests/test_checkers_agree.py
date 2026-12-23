"""Planner, Python checker and JavaScript checker were written apart from each other. They must agree to the last unit."""

from __future__ import annotations

import copy
import json
import random
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "samples"), str(ROOT / "checker" / "python")]

from coilmin.certificate import build
from coilmin.compile import compile_instance
from coilmin.domain import Constraints, Settings
from coilmin.evaluate import evaluate
from coilmin.quick import check as quick_check
from coilmin.search import solve
from coilmin_check import check as python_check
from instances import plans, random_instance
from make import by_hand, rows
from make_fixtures import OUT, certificate
from test_checker_js import miniature, too_large

NODE = """
import { check, parse } from "/app/checker/js/coilmin-check.js";
import { readFileSync } from "node:fs";
const all = JSON.parse(readFileSync(0, "utf8")).map((text) => check(parse(text)));
process.stdout.write(JSON.stringify(all));
"""


def javascript_check(certs: list[dict]) -> list[dict]:
    code = NODE.replace("/app/", f"{ROOT}/")
    p = subprocess.run(
        ["node", "--input-type=module", "-e", code],
        input=json.dumps([json.dumps(c) for c in certs]),
        capture_output=True,
        text=True,
    )
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout)


def agree(certs: list[dict]) -> list[dict]:
    """Both verdicts and all recomputed amounts are the same; returns the Python verdicts."""
    ours = [python_check(c) for c in certs]
    for a, b in zip(ours, javascript_check(certs), strict=True):
        assert a["valid"] == b["valid"], (a["problems"][:3], b["problems"][:3])
        assert {p["code"] for p in a["problems"]} == {p["code"] for p in b["problems"]}
        for kind in ("total", "metal"):
            assert (a[kind] is None) == (b[kind] is None)
            if a[kind]:
                assert {k: str(v) for k, v in a[kind].items()} == {k: str(v) for k, v in b[kind].items()}
    return ours


def random_certificate(seed: int) -> dict | None:
    rng = random.Random(90_000 + seed)
    inst = random_instance(rng, coils=5, orders=6, odd=seed % 5 == 0)
    held = []
    if seed % 3 == 2:
        one = [p for p in plans(inst, rng, limit=200) if len(p) == 1 and evaluate(inst, p).feasible]
        if one:
            held = rng.choice(one)
            inst = inst.with_locks({held[0].coil})
    res = solve(inst, 0.8, workers=2, seed=seed, locked_runs=held)
    return certificate(inst, res.runs, res.total_floor, res.metal_floor) if res.evaluation.feasible else None


@pytest.mark.parametrize("part", range(4))
def test_random_plans(part: int) -> None:
    certs = [c for c in (random_certificate(100 * part + i) for i in range(10)) if c]
    assert len(certs) > 6
    for cert, seen in zip(certs, agree(certs), strict=True):
        assert seen["valid"], seen["problems"][:3]
        for kind in ("total", "metal"):
            assert seen[kind]["cost"] == cert["claims"][kind]["cost"]
            assert seen[kind]["floor"] >= cert["claims"][kind]["floor"]


def test_tampered_plans() -> None:
    """Whatever number is changed, both checkers see the same thing."""
    rng = random.Random(5)
    base = [c for c in (random_certificate(700 + i) for i in range(6)) if c]
    certs = []
    for _ in range(150):
        cert = json.loads(json.dumps(rng.choice(base)))
        spots: list[tuple] = []

        def walk(node: object, spots: list[tuple] = spots) -> None:
            for k, v in node.items() if isinstance(node, dict) else enumerate(node):  # type: ignore[union-attr, arg-type]
                if isinstance(v, dict | list):
                    walk(v)
                elif isinstance(v, int) and not isinstance(v, bool):
                    spots.append((node, k))

        walk(cert)
        node, key = rng.choice(spots)
        node[key] = rng.choice([node[key] + 1, max(0, node[key] - 1), node[key] * 2, 0, -1])
        certs.append(cert)
    verdicts = agree(certs)
    assert sum(not v["valid"] for v in verdicts) > 20


def test_demo_data_best_plan_and_the_plan_by_hand() -> None:
    s = Settings(currency="EUR")
    coils, orders = rows(5)
    comp = compile_instance(s, coils, orders, title="Demo")
    res = solve(comp.instance, 8, workers=3)
    best = build(comp, res.runs, res.total_floor, res.metal_floor, "Demo", "2026-12-23T08:00:00Z")
    hand = quick_check(s, coils, orders, Constraints(), by_hand(s, coils, orders), best, "By hand")
    first, second = agree([best, hand["certificate"]])
    assert first["valid"] and second["valid"], (first["problems"][:3], second["problems"][:3])
    # When its time is up the planner may claim a little less than its prices prove, but never more.
    assert 0 < best["claims"]["metal"]["floor"] <= first["metal"]["floor"] <= 1.001 * best["claims"]["metal"]["floor"]
    assert first["total"]["cost"] < second["total"]["cost"]


# Section 1 and 7 of docs/CERTIFICATE.md: what the raw text may look like, and the exit code of a command line. Every entry replaces a piece of
# the text of a good certificate.
START = '{"format": "coilmin-certificate", '
TEXTS = {
    "as the planner writes it": (0, START, START),
    "byte order mark": (0, START, "\ufeff" + START),
    "spaces and line breaks": (0, START, "\r\n\t {  " + START[1:]),
    "minus zero": (0, '"min_remnant_g": 0', '"min_remnant_g": -0'),
    "half a character in a text": (0, '"title": "', '"title": "\\ud800'),
    "anything under unknown keys": (0, START, START + '"remark": [1.5, 1e400, null, {"__proto__": -0.0}], '),
    "whole number with a point": (1, '"width_nm": 1000000000', '"width_nm": 1000000000.0'),
    "whole number with an exponent": (1, '"width_nm": 1000000000', '"width_nm": 1e9'),
    "fraction that rounding would hide": (1, '"cost": 740000000', '"cost": 740000000.00000000000001'),
    "version 1.0": (1, '"version": 1', '"version": 1.0'),
    "more than 2^53": (1, '"cost": 740000000', '"cost": 9007199254740993'),
    "text instead of a number": (1, '"version": 1', '"version": "1"'),
    "key twice": (2, '"runs": [', '"runs": [], "runs": ['),
    "key twice with the same value": (2, '"version": 1', '"version": 1, "version": 1'),
    "key twice, once in other letters": (2, '"version": 1', '"version": 1, "\\u0076ersion": 1'),
    "key twice under an unknown key": (2, START, START + '"remark": {"a": 1, "a": 1}, '),
    "4,301 digits": (2, START, START + f'"remark": {"9" * 4301}, '),
    "4,300 digits": (0, START, START + f'"remark": {"9" * 4300}, '),
    "NaN": (2, '"version": 1', '"version": 1, "remark": NaN'),
    "number that starts with zero": (2, '"version": 1', '"version": 01'),
    "comma at the end": (2, START, START + '"remark": [1,], '),
    "comment": (2, START, "// certificate\n" + START),
    "two values": (2, START, "{} " + START),
    "line break in a text": (2, '"title": "', '"title": "\n'),
}


def exit_codes(path: Path) -> list[int]:
    commands = [[sys.executable, ROOT / "checker/python/coilmin_check.py"], ["node", ROOT / "checker/js/coilmin-check.js"]]
    return [subprocess.run([*command, path], capture_output=True).returncode for command in commands]


@pytest.mark.parametrize("name", TEXTS)
def test_both_read_the_raw_text_with_the_same_strictness(name: str, tmp_path: Path) -> None:
    expected, piece, replacement = TEXTS[name]
    text = json.dumps(miniature())
    assert piece in text
    path = tmp_path / "plan.json"
    path.write_text(text.replace(piece, replacement, 1), encoding="utf-8", newline="")
    assert exit_codes(path) == [expected, expected]


@pytest.mark.parametrize(
    "content", [b"", b'{"title": "\xff"}', json.dumps(miniature()).encode("utf-16")], ids=["empty", "no UTF-8", "UTF-16"]
)
def test_both_refuse_what_is_no_text(content: bytes, tmp_path: Path) -> None:
    path = tmp_path / "plan.json"
    path.write_bytes(content)
    assert exit_codes(path) == [2, 2]


def test_both_say_when_they_did_not_finish(tmp_path: Path) -> None:
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(too_large("total")))
    assert exit_codes(path) == [3, 3]
    path.write_text(json.dumps(too_large("total") | {"title": None}))
    assert exit_codes(path) == [1, 1]
    seen = agree([too_large("total"), too_large("total", "metal")])
    assert [[p["code"] for p in verdict["problems"]] for verdict in seen] == [["LIMIT"], ["LIMIT", "LIMIT"]]


def spots(node: Any) -> Iterator[tuple[Any, Any]]:
    """(container, key) of every value in a certificate."""
    for key in list(node) if isinstance(node, dict) else range(len(node)):
        yield node, key
        if isinstance(node[key], dict | list):
            yield from spots(node[key])


def test_both_need_every_key_and_whole_numbers() -> None:
    base = json.loads((OUT / "small-00.json").read_text())
    certs = []
    for i, (node, key) in enumerate(spots(base)):
        changes: list[Any] = [None] if isinstance(node, dict) else []  # None: without this key
        if type(node[key]) is int:
            changes.append(float(node[key]))
        for change in changes:
            cert = copy.deepcopy(base)
            twin, _ = next(spot for j, spot in enumerate(spots(cert)) if j == i)
            if change is None:
                del twin[key]
            else:
                twin[key] = change
            certs.append(cert)
    assert len(certs) > 200
    for verdict in agree(certs):
        assert {p["code"] for p in verdict["problems"]} == {"DATA"}
