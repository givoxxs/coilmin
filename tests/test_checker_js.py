"""Tests for the JavaScript checker and the certificate page.

The expected numbers come from three places that share no code with the checker: hand arithmetic, a slow word-for-word
transcription of docs/CERTIFICATE.md (class Reference below), and complete enumeration of all plans of tiny shops.
"""

import base64
import copy
import hashlib
import importlib.util
import itertools
import json
import random
import re
import subprocess
from fractions import Fraction
from html.parser import HTMLParser
from math import ceil, floor, gcd
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CHECKER = ROOT / "checker" / "js" / "coilmin-check.js"
FIXTURES = sorted((ROOT / "tests" / "fixtures" / "certificates").glob("*.json"))

DRIVER = f"""
import {{ check }} from {json.dumps(CHECKER.as_uri())};
import {{ readFileSync }} from "node:fs";
const results = JSON.parse(readFileSync(0, "utf8")).map((certificate) => {{
  const start = performance.now();
  const result = check(certificate);
  return {{ ...result, ms: performance.now() - start }};
}});
console.log(JSON.stringify(results));
"""


def check_all(certificates: list) -> list[dict]:
    """Run the checker on many certificates in one Node process."""
    done = subprocess.run(
        ["node", "--input-type=module", "-e", DRIVER], input=json.dumps(certificates), capture_output=True, text=True, timeout=300
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def check(certificate) -> dict:
    return check_all([certificate])[0]


def codes(result: dict) -> set[str]:
    return {problem["code"] for problem in result["problems"]}


# ----------------------------------------------------------------------------------------------------------------------
# Certificates made by the planner


@pytest.fixture(scope="module")
def fixture_results() -> dict[str, tuple[dict, dict]]:
    certificates = [json.loads(path.read_text()) for path in FIXTURES]
    return {
        path.stem: (certificate, result)
        for path, certificate, result in zip(FIXTURES, certificates, check_all(certificates), strict=True)
    }


@pytest.mark.parametrize("name", [path.stem for path in FIXTURES])
def test_fixture_gives_the_claimed_numbers(fixture_results, name):
    certificate, result = fixture_results[name]
    assert result["problems"] == []
    assert result["valid"] is True
    for part in ("total", "metal"):
        assert result[part] == {key: str(certificate["claims"][part][key]) for key in ("cost", "floor")}
    assert [order["id"] for order in result["orders"]] == [order["id"] for order in certificate["orders"]]


def test_demo_is_fast(fixture_results):
    assert fixture_results["demo"][1]["ms"] < 3000


# ----------------------------------------------------------------------------------------------------------------------
# Certificates small enough for pencil and paper


def miniature() -> dict:
    """One coil of 1000 mm and 10 t, one order of 300 mm. Three strips use 900 mm and deliver 9 t.

    Metal: 100 mm of trim is 1000 kg, bought for 1.00 and sold for 0.40 per kg: 600.00 lost.
    Total: 600.00 + 50.00 for handling + 90.00 for the setup = 740.00.

    Floor with a price of 1.00 per kg. Order part: min(9000 + 0, 0 + 9000, 0 + 9900) = 9000.00.
    Coil: the grid is 300 mm, one strip is one unit and gains 300e6 * (600000 + 1000000) / 300e6 = 1600000. Usable are 980 mm, so 3 units,
    and 9900 kg allow floor(9900 * 1000 / (10000 * 300)) = 3 strips: B = 4800000.
    10000 kg * (1000 mm * 0.60 - 300 mm * 4.80) / 1000 mm = -8400.00. Metal floor 9000 - 8400 = 600.00, exactly the cost.
    Total: -8400 + 50 + 90 = -8260, floor 740.00, exactly the cost.
    """
    return {
        "format": "coilmin-certificate",
        "version": 1,
        "title": "miniature",
        "created_at": "2026-12-23T10:00:00Z",
        "currency": "USD",
        "units_per_currency": 1_000_000,
        "display": {"width": "mm", "weight": "kg"},
        "rules": {"min_remnant_nm": None, "min_remnant_g": 0, "setup_cost": 90_000_000, "max_runs_per_coil": 1},
        "coils": [
            {
                "id": "C1",
                "tooling": "steel 3 mm",
                "width_nm": 1_000_000_000,
                "weight_g": 10_000_000,
                "edge_nm": 10_000_000,
                "max_edge_nm": None,
                "max_strips": 20,
                "cost_rate": 1_000_000,
                "scrap_rate": 400_000,
                "remnant_rate": 800_000,
                "handling_cost": 50_000_000,
                "return_rate": 0,
                "allow_partial": False,
                "min_run_g": 0,
                "min_return_g": 0,
                "locked": False,
            }
        ],
        "orders": [
            {
                "id": "A",
                "width_nm": 300_000_000,
                "target_g": 9_000_000,
                "min_g": 9_000_000,
                "max_g": 9_900_000,
                "curve": [[0, 9_000_000_000], [9_000_000, 0], [9_900_000, 0]],
                "fill_rate": 0,
                "min_strip_g": None,
                "max_strip_g": None,
            }
        ],
        "eligible": [[0]],
        "plan": {"runs": [{"coil": 0, "consumed_g": 10_000_000, "strips": [[0, 3]], "remnant_nm": 0, "segments": 1}]},
        "claims": {
            "total": {"cost": 740_000_000, "floor": 740_000_000, "prices": [1_000_000], "levels": [[]]},
            "metal": {"cost": 600_000_000, "floor": 600_000_000, "prices": [1_000_000], "levels": [[]]},
        },
    }


def numbers(result: dict) -> tuple[int, int, int, int]:
    return tuple(int(result[part][key]) for part in ("total", "metal") for key in ("cost", "floor"))


def test_miniature_is_proven_optimal():
    result = check(miniature())
    assert result["valid"] is True
    assert numbers(result) == (740_000_000, 740_000_000, 600_000_000, 600_000_000)
    assert result["setups"] == 1
    assert result["orders"] == [{"id": "A", "delivered_lo": "9000000", "delivered_hi": "9000000", "short": "0"}]


def test_miniature_with_a_side_remnant():
    """80 mm of the 100 mm go back to stock at 0.80: 10000 kg * (20 mm * 0.60 + 80 mm * 0.20) / 1000 mm = 280.00.

    The bonus for three strips is ceil(80 * 0.40 / 300) = 106667 units, so B = 4906667 and the coil earns
    10^7 * (6e14 - 3e8 * 4906667) / 1e12 = -8720001000: the metal floor is 279.999.
    """
    certificate = miniature()
    certificate["rules"]["min_remnant_nm"] = 50_000_000
    certificate["plan"]["runs"][0]["remnant_nm"] = 80_000_000
    certificate["claims"]["metal"] |= {"cost": 280_000_000, "floor": 279_999_000}
    certificate["claims"]["total"] |= {"cost": 420_000_000, "floor": 419_999_000}
    result = check(certificate)
    assert result["valid"] is True
    assert numbers(result) == (420_000_000, 419_999_000, 280_000_000, 279_999_000)


def test_levels_sharpen_the_floor_of_a_partial_run():
    """The order shrinks to 4.5 t; half the coil is run and the other half is rewound for 0.01 per kg.

    Metal: 5000 kg * 0.1 * 0.60 = 300.00 for trim + 5000 kg * 0.01 = 50.00 for the rest = 350.00.
    Floor, price 1.00 per kg: the order part is 4500.00. The whole coil allows floor(4500 * 1000 / (10000 * 300)) = 1 strip and
    earns nothing. Partial runs consume 1000 to 7000 kg:
      one range:  the limit for 1000 kg is 15, 3 strips fit, 7000 * (0.60 - 1.44) + 3000 * 0.01 = -5850.00, so the floor is 0;
      cut at 5000 kg:  up to there 3 strips, 5000 * (0.60 - 1.44) + 5000 * 0.01 = -4150.00; above it the limit is
      floor(4500000 / 1500000.3) = 2 strips, 7000 * (0.60 - 0.96) + 30 = -2490.00. The floor is 4500 - 4150 = 350.00.
    """
    certificate = miniature()
    certificate["coils"][0] |= {"allow_partial": True, "min_run_g": 1_000_000, "min_return_g": 3_000_000, "return_rate": 10_000}
    certificate["orders"][0] |= {"min_g": 4_500_000, "max_g": 4_500_000, "curve": [[0, 4_500_000_000], [4_500_000, 0]]}
    certificate["plan"]["runs"][0]["consumed_g"] = 5_000_000
    certificate["claims"]["metal"] |= {"cost": 350_000_000, "floor": 0}
    certificate["claims"]["total"] |= {"cost": 490_000_000, "floor": 0}
    assert numbers(check(certificate)) == (490_000_000, 0, 350_000_000, 0)

    for claim in certificate["claims"].values():
        claim["levels"] = [[5_000_000]]
    certificate["claims"]["metal"]["floor"] = 350_000_000
    certificate["claims"]["total"]["floor"] = 490_000_000
    result = check(certificate)
    assert result["valid"] is True
    assert numbers(result) == (490_000_000, 490_000_000, 350_000_000, 350_000_000)


def test_locked_coil_needs_no_prices():
    """The run on a locked coil is a rule, so its 600.00 (and 50.00 + 90.00) are certain even with a price of zero."""
    certificate = miniature()
    for claim in certificate["claims"].values():
        claim["prices"] = [0]
    assert numbers(check(certificate)) == (740_000_000, 0, 600_000_000, 0)
    certificate["coils"][0]["locked"] = True
    assert numbers(check(certificate)) == (740_000_000, 740_000_000, 600_000_000, 600_000_000)
    certificate["plan"]["runs"] = []
    assert codes(check(certificate)) == {"DATA"}


def test_two_runs_on_one_coil():
    """The coil is run in two halves: the handling is paid twice, the setup once. The floor only knows about one handling."""
    certificate = miniature()
    certificate["rules"]["max_runs_per_coil"] = 2
    certificate["plan"]["runs"] = [certificate["plan"]["runs"][0] | {"consumed_g": 5_000_000}] * 2
    certificate["claims"]["total"]["cost"] = 790_000_000
    result = check(certificate)
    assert result["valid"] is True
    assert numbers(result) == (790_000_000, 740_000_000, 600_000_000, 600_000_000)


def test_uncut_coil():
    """The order wants the full width: nothing is trimmed, only handling and setup are paid, and that is proven."""
    certificate = miniature()
    certificate["orders"][0] |= {"width_nm": 1_000_000_000, "min_g": 10_000_000, "max_g": 10_000_000}
    certificate["orders"][0]["curve"] = [[0, 10_000_000_000], [10_000_000, 0]]
    certificate["plan"]["runs"][0]["strips"] = [[0, 1]]
    certificate["claims"]["total"] |= {"cost": 140_000_000, "floor": 140_000_000}
    certificate["claims"]["metal"] |= {"cost": 0, "floor": 0}
    result = check(certificate)
    assert result["valid"] is True
    assert numbers(result) == (140_000_000, 140_000_000, 0, 0)


def test_wide_scrap_needs_a_strip_place():
    """At most 3 strips and scrap edges up to 30 mm: next to three strips the 100 mm of trim would be a fourth strip.

    So two strips are the best: 3 t too little costs 3000.00, 400 mm of trim cost 10000 * 0.4 * 0.60 = 2400.00.
    Floor: three strips are excluded because 900 < 1000 - 60, so 10000 * (0.60 - 0.96) = -3600.00 and 9000 - 3600 = 5400.00.
    """
    certificate = miniature()
    certificate["coils"][0] |= {"max_strips": 3, "max_edge_nm": 30_000_000}
    assert codes(check(certificate)) == {"R4"}
    certificate["plan"]["runs"][0]["strips"] = [[0, 2]]
    certificate["claims"]["total"] |= {"cost": 5_540_000_000, "floor": 5_540_000_000}
    certificate["claims"]["metal"] |= {"cost": 5_400_000_000, "floor": 5_400_000_000}
    result = check(certificate)
    assert result["valid"] is True
    assert result["orders"][0]["short"] == "3000000"
    assert numbers(result) == (5_540_000_000, 5_540_000_000, 5_400_000_000, 5_400_000_000)


def test_an_order_is_priced_at_the_worst_weight_it_may_receive():
    """Two runs deliver half a gram each: between 0 and 2 g on the scales, and the curve is dearest in between."""
    certificate = miniature()
    certificate["rules"]["setup_cost"] = 0
    coil = certificate["coils"][0] | {
        "width_nm": 2,
        "weight_g": 1,
        "edge_nm": 0,
        "cost_rate": 0,
        "scrap_rate": 0,
        "remnant_rate": 0,
    }
    certificate["coils"] = [coil | {"handling_cost": 0}, coil | {"id": "C2", "handling_cost": 0}]
    certificate["orders"][0] |= {"width_nm": 1, "min_g": 0, "max_g": 2, "curve": [[0, 0], [1, 500], [2, 0]]}
    certificate["eligible"] = [[0], [0]]
    certificate["plan"]["runs"] = [
        {"coil": c, "consumed_g": 1, "strips": [[0, 1]], "remnant_nm": 0, "segments": 1} for c in (0, 1)
    ]
    for claim in certificate["claims"].values():
        claim |= {"cost": 500, "floor": 0, "prices": [0], "levels": [[], []]}
    result = check(certificate)
    assert result["valid"] is True
    assert result["orders"][0] == {"id": "A", "delivered_lo": "0", "delivered_hi": "2", "short": "0"}


def test_coarse_grid_does_not_overlook_a_full_pattern():
    """Three strips of 313.333334 mm just fill the place between the widest allowed edges.

    On the coarse grid they look 14.5 um narrower each. Without the allowance for that ("spill") the checker would believe that
    three strips are impossible, and would accept a floor above the cost of this very plan.
    """
    certificate = miniature()
    certificate["coils"][0] |= {"max_strips": 3, "max_edge_nm": 30_000_000}
    certificate["orders"][0]["width_nm"] = 313_333_334
    certificate["orders"].append(certificate["orders"][0] | {"id": "B", "width_nm": 500_000_001})
    certificate["eligible"] = [[0, 1]]
    for claim in certificate["claims"].values():
        claim["prices"] = [500_000, 0]
    result = check(certificate)
    assert codes(result) <= {"COST", "FLOOR"}
    assert 0 < int(result["metal"]["floor"]) <= int(result["metal"]["cost"])
    assert int(result["metal"]["floor"]) == Reference(certificate).floor("metal")


# ----------------------------------------------------------------------------------------------------------------------
# Every rule, exactly at its limit and one step beyond


def edited(certificate: dict, changes: dict) -> dict:
    """A copy with some values replaced; keys are paths such as "coils.0.width_nm"."""
    result = copy.deepcopy(certificate)
    for path, value in changes.items():
        *parents, last = [int(part) if part.isdigit() else part for part in path.split(".")]
        node = result
        for part in parents:
            node = node[part]
        node[last] = value
    return result


RUN = {"coil": 0, "consumed_g": 10_000_000, "strips": [[0, 3]], "remnant_nm": 0, "segments": 1}
REMNANT = {"plan.runs.0.remnant_nm": 80_000_000, "rules.min_remnant_nm": 80_000_000}
PARTIAL = {"plan.runs.0.consumed_g": 9_999_999, "coils.0.allow_partial": True}


@pytest.mark.parametrize(
    ("changes", "broken"),
    [
        ({}, set()),
        ({"plan.runs.0.coil": 1}, {"R1"}),
        ({"plan.runs.0.coil": -1}, {"R1"}),
        ({"plan.runs.0.consumed_g": 0}, {"R1"}),
        ({"plan.runs.0.consumed_g": -5}, {"R1"}),
        ({"plan.runs.0.segments": 0}, {"R1"}),
        ({"plan.runs.0.strips": []}, {"R1"}),
        ({"plan.runs.0.strips": [[0, 0]]}, {"R1"}),
        ({"plan.runs.0.strips": [[0, 1], [0, 2]]}, {"R1"}),
        ({"plan.runs.0.strips": [[1, 3]]}, {"R2"}),
        ({"plan.runs.0.strips": [[-1, 3]]}, {"R2"}),
        ({"eligible": [[]]}, {"R2"}),
        ({"coils.0.edge_nm": 50_000_000}, set()),
        ({"coils.0.edge_nm": 50_000_001}, {"R3"}),
        ({"plan.runs.0.strips": [[0, 4]]}, {"R3", "R8"}),
        ({"coils.0.max_strips": 3}, set()),
        ({"coils.0.max_strips": 2}, {"R4"}),
        ({"coils.0.max_strips": 3, "coils.0.max_edge_nm": 50_000_000}, set()),
        ({"coils.0.max_strips": 3, "coils.0.max_edge_nm": 49_999_999}, {"R4"}),
        (REMNANT, set()),
        (REMNANT | {"coils.0.max_strips": 3}, {"R4"}),
        (REMNANT | {"rules.min_remnant_nm": 80_000_001}, {"R5"}),
        (REMNANT | {"rules.min_remnant_nm": None}, {"R5"}),
        (REMNANT | {"plan.runs.0.remnant_nm": -1}, {"R5"}),
        (REMNANT | {"rules.min_remnant_g": 800_000}, set()),
        (REMNANT | {"rules.min_remnant_g": 800_001}, {"R5"}),
        (REMNANT | {"rules.min_remnant_g": 800_000, "plan.runs.0.segments": 2}, {"R5"}),
        ({"coils.0.weight_g": 9_999_999}, {"R6"}),
        ({"plan.runs": [RUN | {"consumed_g": 5_000_000}] * 2}, {"R6"}),
        ({"plan.runs": [RUN | {"consumed_g": 5_000_000}] * 2, "rules.max_runs_per_coil": 2}, set()),
        ({"plan.runs.0.consumed_g": 9_999_999}, {"R7"}),
        (PARTIAL | {"coils.0.min_return_g": 1, "coils.0.min_run_g": 9_999_999}, set()),
        (PARTIAL | {"coils.0.min_return_g": 2}, {"R7"}),
        (PARTIAL | {"coils.0.min_run_g": 10_000_000}, {"R7"}),
        ({"orders.0.max_g": 9_000_000, "orders.0.curve": [[0, 5], [9_000_000, 0]]}, set()),
        ({"orders.0.max_g": 8_999_999, "orders.0.min_g": 0, "orders.0.curve": [[0, 5], [8_999_999, 0]]}, {"R8"}),
        ({"orders.0.max_strip_g": 3_000_000}, set()),
        ({"orders.0.max_strip_g": 2_999_999}, {"R9"}),
        ({"orders.0.min_strip_g": 1_500_000, "plan.runs.0.segments": 2}, set()),
        ({"orders.0.min_strip_g": 1_500_001, "plan.runs.0.segments": 2}, {"R9"}),
    ],
)
def test_rule_at_its_limit(changes, broken):
    result = check(edited(miniature(), changes))
    assert codes(result) - {"COST", "FLOOR"} == broken
    assert not (broken and result["valid"])
    assert result["total"] is not None


# ----------------------------------------------------------------------------------------------------------------------
# Tampering and hostile files


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"claims.total.cost": 739_999_999}, "COST"),
        ({"claims.metal.cost": 600_000_001}, "COST"),
        ({"claims.total.floor": 740_000_001}, "FLOOR"),
        ({"claims.metal.floor": 600_000_001}, "FLOOR"),
        ({"claims.total.prices": [1_100_000]}, "FLOOR"),
        ({"rules.setup_cost": 80_000_000}, "COST"),
        ({"orders.0.curve.0.1": 100_000_000}, "FLOOR"),
    ],
)
def test_changed_claims_are_caught(changes, code):
    result = check(edited(miniature(), changes))
    assert result["valid"] is False
    assert code in codes(result)


def test_a_modest_claim_is_fine():
    assert check(edited(miniature(), {"claims.total.floor": 1, "claims.metal.floor": -5}))["valid"] is True


@pytest.mark.parametrize(
    "changes",
    [
        {"format": "something else"},
        {"version": 2},
        {"version": "1"},
        {"display": {"width": "km", "weight": "kg"}},
        {"title": 5},
        {"units_per_currency": 0},
        {"coils.0.width_nm": 0},
        {"coils.0.weight_g": 0},
        {"coils.0.max_strips": 0},
        {"coils.0.edge_nm": -1},
        {"coils.0.edge_nm": 500_000_000},
        {"coils.0.max_edge_nm": 9_999_999},
        {"coils.0.scrap_rate": 1_000_001},
        {"coils.0.remnant_rate": 1_000_001},
        {"coils.0.handling_cost": -1},
        {"coils.0.return_rate": -1},
        {"coils.0.min_run_g": -1},
        {"coils.0.min_return_g": -1},
        {"rules.min_remnant_nm": 0},
        {"rules.min_remnant_g": -1},
        {"rules.setup_cost": -1},
        {"rules.max_runs_per_coil": 0},
        {"orders.0.width_nm": 0},
        {"orders.0.target_g": -1},
        {"orders.0.min_g": 9_900_001},
        {"orders.0.max_g": 0},
        {"orders.0.fill_rate": -1},
        {"orders.0.min_strip_g": 0},
        {"orders.0.min_strip_g": 6, "orders.0.max_strip_g": 5},
        {"orders.0.curve": [[0, 0]]},
        {"orders.0.curve": [[1, 0], [9_900_000, 0]]},
        {"orders.0.curve": [[0, 0], [9_900_001, 0]]},
        {"orders.0.curve": [[0, 0], [5, 0], [5, 0], [9_900_000, 0]]},
        {"orders.0.curve": [[0, -1], [9_900_000, 0]]},
        {"eligible": []},
        {"eligible": [[0], [0]]},
        {"eligible": [[1]]},
        {"eligible": [[-1]]},
        {"eligible": [[0, 0]]},
        {"claims.total.prices": []},
        {"claims.total.levels": []},
        {"claims.total.levels": [[0]]},
        {"claims.total.levels": [[10_000_000]]},
        {"claims.total.levels": [[7, 6]]},
        {
            "coils": [miniature()["coils"][0]] * 2,
            "eligible": [[0], [0]],
            "claims.total.levels": [[], []],
            "claims.metal.levels": [[], []],
        },
        {"orders": [miniature()["orders"][0]] * 2, "claims.total.prices": [1, 1], "claims.metal.prices": [1, 1]},
    ],
)
def test_broken_preconditions_stop_the_check(changes):
    result = check(edited(miniature(), changes))
    assert result["valid"] is False
    assert codes(result) == {"DATA"}
    assert [result[key] for key in ("total", "metal", "setups", "orders")] == [None] * 4


def leaves(node, path=()):
    """Paths of all values in a certificate."""
    if isinstance(node, dict | list) and node:
        for key, child in node.items() if isinstance(node, dict) else enumerate(node):
            yield from leaves(child, (*path, str(key)))
    elif path:
        yield ".".join(path), node


def test_wrong_types_and_missing_values_are_data_problems():
    complete = edited(
        miniature(),
        {
            "coils.0.max_edge_nm": 60_000_000,
            "rules.min_remnant_nm": 50_000_000,
            "orders.0.min_strip_g": 1,
            "orders.0.max_strip_g": 9_000_000,
            "claims.total.levels": [[5]],
        },
    )
    may_be_null = {"coils.0.max_edge_nm", "rules.min_remnant_nm", "orders.0.min_strip_g", "orders.0.max_strip_g"}
    cases = []
    for path, value in leaves(complete):
        wrong = ["5", 1.5, [], {}, [5], 2**53, -(2**53), 1e300]
        if isinstance(value, str):
            wrong = [5, None, [], {}, True]
        elif not isinstance(value, bool):
            wrong.append(True)
        if path not in may_be_null and not isinstance(value, list):
            wrong.append(None)
        if value == []:
            wrong = [5, "", {}, None]
        cases += [(path, junk) for junk in wrong]
    results = check_all([edited(complete, {path: junk}) for path, junk in cases])
    assert [case for case, result in zip(cases, results, strict=True) if codes(result) != {"DATA"}] == []

    removed = []
    for path, _ in leaves(complete):
        parent, _, last = path.rpartition(".")
        if last.isdigit() or (parent == "" and last in ("title", "created_at", "currency")):
            continue
        certificate = copy.deepcopy(complete)
        node = certificate
        for part in parent.split(".") if parent else []:
            node = node[int(part)] if part.isdigit() else node[part]
        del node[last]
        removed.append((path, certificate))
    results = check_all([certificate for _, certificate in removed])
    assert [path for (path, _), result in zip(removed, results, strict=True) if codes(result) != {"DATA"}] == []


@pytest.mark.parametrize("junk", [None, True, 5, "text", [], {}, [[]], {"format": "coilmin-certificate", "version": 1}])
def test_files_that_are_no_certificates(junk):
    assert codes(check(junk)) == {"DATA"}


def test_random_damage_never_crashes_and_never_passes_wrongly():
    rng = random.Random(99)
    small = [json.loads(path.read_text()) for path in FIXTURES if path.stem.startswith("small")]
    junk = [None, True, -1, 0, 1, 2**53 - 1, 2**53, 1.5, 1e308, "", "__proto__", [], {}, [[]], [0, 0], {"length": 5}, [None] * 3]
    damaged = []
    for _ in range(1500):
        certificate = copy.deepcopy(rng.choice(small))
        for _ in range(rng.randint(1, 3)):
            node = certificate
            while True:
                key = rng.choice(list(node)) if isinstance(node, dict) else rng.randrange(len(node))
                if not isinstance(node[key], dict | list) or not node[key] or rng.random() < 0.1:
                    break
                node = node[key]
            value = node[key]
            nudge = isinstance(value, int) and not isinstance(value, bool) and rng.random() < 0.6
            node[key] = value + rng.choice([-1, 1, -(value // 3), value]) if nudge else copy.deepcopy(rng.choice(junk))
        damaged.append(certificate)
    passed = 0
    for certificate, result in zip(damaged, check_all(damaged), strict=True):
        assert result["valid"] is (result["problems"] == [])
        if "DATA" in codes(result):
            assert codes(result) == {"DATA"}
        if not result["valid"]:
            continue
        passed += 1  # harmless damage, for instance a different target weight
        reference = Reference(certificate)
        plan = reference.plan()
        assert plan["codes"] == set()
        for name in ("total", "metal"):
            assert certificate["claims"][name]["cost"] == plan[name]
            assert certificate["claims"][name]["floor"] <= reference.floor(name)
    assert 50 < passed < 1000


def too_large(*claims: str) -> dict:
    """
    Honest, but 10,000 of the narrow strips fit, twice as many as the line cuts at once. So the strips have to be counted, and the
    table for that would have 5,000 x 20,000 cells. Only the floors of `claims` need it; at the prices of the other one no strip pays.
    """
    certificate = edited(miniature(), {"coils.0.max_strips": 5000})
    narrow = {"id": "narrow", "width_nm": 95_001, "min_g": 0, "max_g": 40_000_000, "curve": [[0, 0], [40_000_000, 0]]}
    certificate["orders"].append(certificate["orders"][0] | narrow)
    certificate["eligible"] = [[0, 1]]
    for name, claim in certificate["claims"].items():
        claim["prices"] = [100_000, 200_000] if name in claims else [-600_000, -600_000]
        claim["floor"] = 0
    return certificate


def test_a_file_that_is_too_large_is_not_called_wrong():
    result = check(too_large("total"))
    assert result["problems"] == [
        {
            "code": "LIMIT",
            "where": "claims.total.floor",
            "message": "cannot be checked here: the file needs more work than this checker allows",
        }
    ]
    assert not result["valid"]
    # Whatever could be recomputed is still there.
    assert result["total"] == {"cost": "740000000", "floor": None}
    assert result["metal"] == {"cost": "600000000", "floor": "0"}
    assert [order["short"] for order in result["orders"]] == ["0", "0"]

    both = check(too_large("total", "metal"))
    assert [problem["where"] for problem in both["problems"]] == ["claims.total.floor", "claims.metal.floor"]
    assert codes(check(edited(too_large("total"), {"claims.metal.cost": 5}))) == {"LIMIT", "COST"}


def test_a_stock_of_5000_similar_coils_passes():
    """Equal coils have equal knapsacks, and solving every one of them again would take too long."""
    rng = random.Random(5)
    certificate = miniature()
    coil, first = certificate["coils"][0], certificate["orders"][0]
    certificate["rules"]["min_remnant_nm"] = 150_000_000
    certificate["coils"] = [coil | {"id": f"C{i}", "weight_g": 10_000_000 + 1_000_000 * (i % 4)} for i in range(5000)]
    certificate["orders"] = [first | {"id": f"O{i}", "width_nm": 100_000 * rng.randint(300, 4000)} for i in range(150)]
    certificate["eligible"] = [list(range(150))] * 5000
    certificate["plan"]["runs"] = []
    for claim in certificate["claims"].values():
        prices = [rng.randint(900_000, 1_100_000) for _ in range(150)]
        claim |= {"cost": 150 * 9_000_000_000, "floor": 0, "prices": prices, "levels": [[]] * 5000}
    result = check(certificate)
    assert result["problems"] == []
    assert result["valid"]


def test_long_problem_lists_are_cut():
    certificate = miniature()
    certificate["plan"]["runs"] = [RUN | {"segments": 0}] * 50_000
    result = check(certificate)
    assert len(result["problems"]) == 201
    assert "more problems" in result["problems"][-1]["message"]


# ----------------------------------------------------------------------------------------------------------------------
# Command line


def run_command(*arguments: str, node: tuple[str, ...] = (), script: Path = CHECKER, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run(["node", *node, str(script), *arguments], capture_output=True, text=True, timeout=60, cwd=cwd)


def test_command(tmp_path):
    good, bad, broken, latin = (tmp_path / name for name in ("good.json", "bad.json", "broken.json", "latin.json"))
    good.write_text(json.dumps(miniature()))
    bad.write_text(json.dumps(edited(miniature(), {"claims.total.cost": 1, "coils.0.id": "\u001b[2Jhidden"})))
    broken.write_text('{"format": ')
    latin.write_bytes(b'{"title": "\xe9"}')

    done = run_command(str(good))
    assert done.returncode == 0
    assert done.stdout.startswith("VALID")
    assert "740 USD" in done.stdout

    done = run_command(str(bad))
    assert done.returncode == 1
    assert done.stdout.startswith("NOT VALID")
    assert "COST" in done.stdout
    assert "\x1b" not in done.stdout

    for path in (broken, latin, tmp_path / "missing.json"):
        assert run_command(str(path)).returncode == 2
    assert run_command().returncode == 2


def test_command_for_a_file_that_is_too_large(tmp_path):
    path = tmp_path / "large.json"
    path.write_text(json.dumps(too_large("total")))
    done = run_command(str(path))
    assert done.returncode == 3
    assert done.stdout.startswith("NOT FINISHED\nNothing wrong was found")
    assert "NOT VALID" not in done.stdout
    assert "coilmin_check.py" in done.stdout
    assert "total cost: this plan 740 USD, the floor was not recomputed" in done.stdout
    assert "metal loss: this plan 600 USD, no plan under the rules in this file can be below 0 USD" in done.stdout

    # Next to a real problem the file is wrong, however large it is.
    path.write_text(json.dumps(edited(too_large("total"), {"claims.metal.cost": 5})))
    done = run_command(str(path))
    assert done.returncode == 1
    assert done.stdout.startswith("NOT VALID")


def test_command_says_what_the_floor_covers(tmp_path):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(miniature()))
    free = run_command(str(path)).stdout
    assert "no plan under the rules in this file can be below 740 USD" in free
    assert "locked" not in free

    certificate = edited(miniature(), {"coils.0.locked": True})
    certificate["coils"].append(certificate["coils"][0] | {"id": "C2", "locked": False})
    certificate["eligible"].append([])
    for claim in certificate["claims"].values():
        claim["levels"].append([])
    path.write_text(json.dumps(certificate))
    done = run_command(str(path))
    assert done.returncode == 0
    assert "1 of 2 coils are locked: the floor only covers plans that contain exactly their runs" in done.stdout


@pytest.fixture
def good_file(tmp_path) -> str:
    path = tmp_path / "good.json"
    path.write_text(json.dumps(miniature()))
    return str(path)


def test_command_is_found_under_every_path(tmp_path, good_file):
    link = tmp_path / "check"
    link.symlink_to(CHECKER)
    folder = tmp_path / "js"
    folder.symlink_to(CHECKER.parent)
    calls = [
        run_command(good_file, script=link),
        run_command(good_file, script=folder / CHECKER.name),
        run_command(good_file, script=folder / CHECKER.name, node=("--preserve-symlinks-main",)),
        run_command(good_file, script=Path(CHECKER.name), cwd=CHECKER.parent),
        # package.json says that this is a module, for versions of Node that do not look into the file to find out.
        run_command(good_file, node=("--no-experimental-detect-module",)),
    ]
    for done in calls:
        assert (done.returncode, done.stdout[:6]) == (0, "VALID\n"), done.stderr


def test_command_does_not_need_a_new_node(tmp_path, good_file):
    """import.meta.main is undefined before Node 22.18 and 24.2. The checker must not end silently there, as if all were well."""
    old = tmp_path / "old"
    old.mkdir()
    (old / "package.json").write_text((CHECKER.parent / "package.json").read_text())
    (old / CHECKER.name).write_text(CHECKER.read_text().replace("import.meta.main", "undefined"))
    done = run_command(good_file, script=old / CHECKER.name)
    assert (done.returncode, done.stdout[:6]) == (0, "VALID\n")


def test_command_refuses_a_node_that_is_too_old(good_file):
    pretend = "Object.defineProperty(process, 'versions', { value: { ...process.versions, node: '18.20.4' } })"
    done = run_command(good_file, node=("--import", f"data:text/javascript,{pretend}"))
    assert done.returncode == 2
    assert done.stdout == ""
    assert done.stderr == "This checker needs Node 20 or newer, this is Node 18.20.4.\n"


def test_importing_the_checker_runs_nothing(tmp_path, good_file):
    script = tmp_path / "mine.mjs"
    script.write_text(f"import {{ check }} from {json.dumps(CHECKER.as_uri())};\nconsole.log(typeof check);")
    done = run_command(good_file, script=script)
    assert (done.returncode, done.stdout, done.stderr) == (0, "function\n", "")


# ----------------------------------------------------------------------------------------------------------------------
# A word-for-word transcription of the specification: slow, exact, and without any of the checker's shortcuts


class Reference:
    def __init__(self, certificate: dict):
        self.c = certificate
        self.coils, self.orders, self.rules = certificate["coils"], certificate["orders"], certificate["rules"]

    def plan(self) -> dict:
        """Sections 3 and 4 for a plan whose runs name existing coils and orders and have positive numbers."""
        broken, metal, handling, setups = set(), 0, 0, set()
        lo, hi = [0] * len(self.orders), [0] * len(self.orders)
        by_coil: dict[int, list[dict]] = {}
        for run in self.c["plan"]["runs"]:
            coil = self.coils[run["coil"]]
            by_coil.setdefault(run["coil"], []).append(run)
            width, consumed, x = coil["width_nm"], run["consumed_g"], run["remnant_nm"]
            used = sum(n * self.orders[o]["width_nm"] for o, n in run["strips"])
            strips = sum(n for _, n in run["strips"])
            trim = width - used - x
            if any(o not in self.c["eligible"][run["coil"]] for o, _ in run["strips"]):
                broken.add("R2")
            uncut = strips == 1 and x == 0 and used == width
            if trim < 2 * coil["edge_nm"] and not uncut:
                broken.add("R3")
            surplus = coil["max_edge_nm"] is not None and trim > 2 * coil["max_edge_nm"]
            if strips + (x > 0) + surplus > coil["max_strips"]:
                broken.add("R4")
            narrowest, lightest = self.rules["min_remnant_nm"], self.rules["min_remnant_g"]
            if x != 0 and (narrowest is None or x < narrowest or Fraction(consumed * x, width * run["segments"]) < lightest):
                broken.add("R5")
            for o, n in run["strips"]:
                order = self.orders[o]
                weight = Fraction(consumed * order["width_nm"], width * run["segments"])
                if order["max_strip_g"] is not None and weight > order["max_strip_g"]:
                    broken.add("R9")
                if order["min_strip_g"] is not None and weight < order["min_strip_g"]:
                    broken.add("R9")
                delivered = Fraction(consumed * n * order["width_nm"], width)
                lo[o] += floor(delivered)
                hi[o] += ceil(delivered)
            metal += ceil(Fraction(consumed * self.loss_num(run), 1000 * width))
            handling += coil["handling_cost"]
            setups.add(self.setup(run))
        for c, runs in by_coil.items():
            coil, rest = self.coils[c], self.rest(c)
            if len(runs) > self.rules["max_runs_per_coil"] or rest < 0:
                broken.add("R6")
            too_light = rest < coil["min_return_g"] or any(run["consumed_g"] < coil["min_run_g"] for run in runs)
            if rest > 0 and (not coil["allow_partial"] or too_light):
                broken.add("R7")
            metal += self.rest_cost(c)
        for o, order in enumerate(self.orders):
            if hi[o] > order["max_g"]:
                broken.add("R8")
            a, b = min(lo[o], order["max_g"]), min(hi[o], order["max_g"])
            metal += max([self.f(order, a), self.f(order, b)] + [cost for g, cost in order["curve"] if a < g < b])
        total = metal + handling + len(setups) * self.rules["setup_cost"]
        return {"codes": broken, "metal": metal, "total": total, "setups": len(setups), "lo": lo, "hi": hi}

    def loss_num(self, run: dict) -> int:
        coil = self.coils[run["coil"]]
        used = sum(n * self.orders[o]["width_nm"] for o, n in run["strips"])
        trim = coil["width_nm"] - used - run["remnant_nm"]
        fill = sum(n * self.orders[o]["width_nm"] * self.orders[o]["fill_rate"] for o, n in run["strips"])
        keep = coil["cost_rate"] - coil["remnant_rate"]
        return trim * (coil["cost_rate"] - coil["scrap_rate"]) + run["remnant_nm"] * keep + fill

    def rest(self, c: int) -> int:
        return self.coils[c]["weight_g"] - sum(run["consumed_g"] for run in self.c["plan"]["runs"] if run["coil"] == c)

    def rest_cost(self, c: int) -> int:
        return ceil(Fraction(max(0, self.rest(c)) * self.coils[c]["return_rate"], 1000))

    def setup(self, run: dict) -> tuple:
        widths = sorted(self.orders[o]["width_nm"] for o, n in run["strips"] for _ in range(n))
        return (self.coils[run["coil"]]["tooling"], tuple(widths), run["remnant_nm"])

    @staticmethod
    def f(order: dict, grams: int) -> int:
        for (g0, c0), (g1, c1) in itertools.pairwise(order["curve"]):
            if g0 <= grams <= g1:
                return c0 + ceil(Fraction((c1 - c0) * (grams - g0), g1 - g0))
        raise AssertionError("outside the curve")

    def floor(self, name: str) -> int:
        """Section 5 and 6."""
        claim, total = self.c["claims"][name], name == "total"
        result = sum(
            min(c + floor(Fraction(p * g, 1000)) for g, c in o["curve"])
            for p, o in zip(claim["prices"], self.orders, strict=True)
        )
        for tooling in {coil["tooling"] for coil in self.coils}:
            members = [c for c, coil in enumerate(self.coils) if coil["tooling"] == tooling]
            terms = sum(self.term(c, claim, total) for c in members)
            locked_runs = [run for run in self.c["plan"]["runs"] if run["coil"] in members and self.coils[run["coil"]]["locked"]]
            if not total:
                result += terms
            elif any(self.coils[c]["locked"] for c in members):
                result += self.rules["setup_cost"] * len({self.setup(run) for run in locked_runs}) + terms
            else:
                result += min(0, self.rules["setup_cost"] + terms)
        return max(0, result)

    def term(self, c: int, claim: dict, total: bool) -> int:
        coil, prices = self.coils[c], claim["prices"]
        handling = coil["handling_cost"] if total else 0
        width, weight = coil["width_nm"], coil["weight_g"]
        if coil["locked"]:
            term = self.rest_cost(c)
            for run in self.c["plan"]["runs"]:
                if run["coil"] == c:
                    paid = sum(n * self.orders[o]["width_nm"] * prices[o] for o, n in run["strips"])
                    term += handling + floor(Fraction(run["consumed_g"] * (self.loss_num(run) - paid), 1000 * width))
            return term
        if not self.c["eligible"][c]:
            return 0
        loss = coil["cost_rate"] - coil["scrap_rate"]
        grid = self.grid(c)
        if self.rules["max_runs_per_coil"] > 1:
            earned = grid * self.brute_b(c, prices, weight, weight, unlimited=True)
            return min(0, handling + floor(Fraction(weight * (width * loss - earned), 1000 * width)))

        def value(low: int, top: int) -> int:
            earned = grid * self.brute_b(c, prices, low, top)
            return handling + floor(
                Fraction(top * (width * loss - earned) + (weight - top) * coil["return_rate"] * width, 1000 * width)
            )

        values = [0, value(weight, weight)]
        first, last = max(1, coil["min_run_g"]), weight - max(1, coil["min_return_g"])
        if coil["allow_partial"] and first <= last:
            cuts = [level for level in claim["levels"][c] if first <= level < last]
            starts, ends = [first] + [level + 1 for level in cuts], [*cuts, last]
            values += [value(low, top) for low, top in zip(starts, ends, strict=True)]
        return min(values)

    def grid(self, c: int) -> int:
        cap = self.coils[c]["width_nm"] - 2 * self.coils[c]["edge_nm"]
        exact = gcd(*(self.orders[o]["width_nm"] for o in self.c["eligible"][c]))
        return exact if cap // exact <= 20000 else ceil(Fraction(cap, 20000))

    def brute_b(self, c: int, prices: list[int], low: int, top: int, unlimited: bool = False) -> int:
        """The definition of B(low, top): try every combination of strip counts."""
        coil, eligible, g = self.coils[c], self.c["eligible"][c], self.grid(c)
        width, most = coil["width_nm"], coil["max_strips"]
        cap = width - 2 * coil["edge_nm"]
        spill = max(self.orders[o]["width_nm"] % g for o in eligible)
        credit = max(0, coil["remnant_rate"] - coil["scrap_rate"])
        units, gains, limits = [], [], []
        for o in eligible:
            order = self.orders[o]
            units.append(order["width_nm"] // g)
            price = coil["cost_rate"] - coil["scrap_rate"] + prices[o] - order["fill_rate"]
            gains.append(ceil(Fraction(order["width_nm"] * price, g)))
            limits.append(most if unlimited else floor(Fraction(order["max_g"] * width, low * order["width_nm"])))
        best = None
        for counts in itertools.product(*(range(min(limit, most) + 1) for limit in limits)):
            s, n = sum(map(int.__mul__, counts, units)), sum(counts)
            if s > cap // g or n > most:
                continue
            if n == most and coil["max_edge_nm"] is not None and g * s + n * spill < width - 2 * coil["max_edge_nm"]:
                continue
            x, bonus = cap - g * s, 0
            narrowest = self.rules["min_remnant_nm"]
            if narrowest is not None and n < most and x >= narrowest and x * top >= self.rules["min_remnant_g"] * width:
                bonus = ceil(Fraction(x * credit, g))
            earned = sum(map(int.__mul__, counts, gains)) + bonus
            best = earned if best is None else max(best, earned)
        for o, gain, limit in zip(eligible, gains, limits, strict=True):
            if self.orders[o]["width_nm"] == width and limit >= 1:
                best = max(best, gain)
        return best


def random_certificate(rng: random.Random) -> dict:
    """A small shop with awkward numbers; the plan may break rules and the claims are made up."""
    unit = rng.choice([1, 1_000_000, 1_000_000, 9_999, 3_175_000])
    fine = rng.random() < 0.25  # no common grid: the checker must use the coarse one
    largest_price = rng.choice([100, 2_000_000, 2_000_000, 2_000_000, 9_000_000_000_000_000])
    tiny_orders = fine and unit > 1 and rng.random() < 0.3
    rules = {
        "min_remnant_nm": rng.choice([None, unit * rng.randint(1, 12)]),
        "min_remnant_g": rng.choice([0, 200_000, rng.randint(0, 3_000_000)]),
        "setup_cost": rng.choice([0, rng.randint(0, 10**9)]),
        "max_runs_per_coil": rng.choice([1, 1, 1, 2]),
    }
    coils, orders = [], []
    for i in range(rng.randint(1, 3)):
        width = unit * rng.randint(20, 60)
        weight = rng.randint(2, 12_000_000 if largest_price < 10**15 else 400)
        edge = rng.choice([0, unit, unit * 2])
        cost = rng.randint(0, 3_000_000)
        coils.append(
            {
                "id": f"C{i}",
                "tooling": rng.choice(["a", "b"]),
                "width_nm": width,
                "weight_g": weight,
                "edge_nm": edge,
                "max_edge_nm": rng.choice([None, edge, edge + unit * rng.randint(0, 6)]),
                "max_strips": rng.randint(1, 6),
                "cost_rate": cost,
                "scrap_rate": rng.randint(0, cost),
                "remnant_rate": rng.randint(0, cost),
                "handling_cost": rng.choice([0, rng.randint(0, 10**9)]),
                "return_rate": rng.choice([0, rng.randint(0, 200_000)]),
                "allow_partial": rng.random() < 0.7,
                "min_run_g": rng.choice([0, rng.randint(0, weight)]),
                "min_return_g": rng.choice([0, rng.randint(0, weight)]),
                "locked": False,
            }
        )
    for i in range(rng.randint(1, 4)):
        width = unit * rng.randint(4, 40) + (rng.randint(0, unit) if fine else 0)
        if rng.random() < 0.15:
            width = rng.choice(coils)["width_nm"]
        if tiny_orders and rng.random() < 0.5:
            width = rng.randint(1, 300)
        # Huge prices only prove something when the weights are tiny and being short is expensive.
        most, dearest = (10_000_000, 10**10) if largest_price < 10**15 else (900, 9 * 10**15)
        middle = sorted(rng.sample(range(1, most), rng.randint(1, 3)))
        orders.append(
            {
                "id": f"O{i}",
                "width_nm": width,
                "target_g": middle[-1],
                "min_g": middle[0],
                "max_g": middle[-1],
                "curve": [[g, rng.choice([0, rng.randint(0, dearest)])] for g in [0, *middle]],
                "fill_rate": rng.choice([0, 0, rng.randint(0, 100_000)]),
                "min_strip_g": rng.choice([None, rng.randint(1, 1_000_000)]),
                "max_strip_g": rng.choice([None, rng.randint(1_000_000, 5_000_000)]),
            }
        )
    everything = range(len(orders))
    eligible = [sorted(rng.sample(everything, rng.randint(0, len(orders)))) for _ in coils]
    runs = []
    for _ in range(rng.randint(0, 3)):
        c = rng.randrange(len(coils))
        chosen = sorted(rng.sample(everything, rng.randint(1, min(3, len(orders)))))
        full = coils[c]["weight_g"]
        run = {
            "coil": c,
            "consumed_g": rng.choice([full, rng.randint(1, full)]),
            "strips": [[o, rng.randint(1, 3)] for o in chosen],
            "remnant_nm": rng.choice([0, 0, unit * rng.randint(-1, 15)]),
            "segments": rng.randint(1, 4),
        }
        runs.append(run)
        coils[c]["locked"] = coils[c]["locked"] or rng.random() < 0.3
    claims = {}
    for name in ("total", "metal"):
        prices = [rng.randint(-largest_price // 3, largest_price) for _ in orders]
        levels = [sorted(rng.sample(range(1, coil["weight_g"]), min(rng.randint(0, 3), coil["weight_g"] - 1))) for coil in coils]
        claims[name] = {"cost": 0, "floor": 0, "prices": prices, "levels": levels}
    return miniature() | {
        "rules": rules,
        "coils": coils,
        "orders": orders,
        "eligible": eligible,
        "plan": {"runs": runs},
        "claims": claims,
    }


def test_random_shops_agree_with_the_specification():
    rng = random.Random(20261223)
    certificates = [random_certificate(rng) for _ in range(400)]
    interesting = 0
    for certificate, result in zip(certificates, check_all(certificates), strict=True):
        reference = Reference(certificate)
        plan = reference.plan()
        expected = (plan["total"], reference.floor("total"), plan["metal"], reference.floor("metal"))
        assert numbers(result) == expected, json.dumps(certificate)
        assert codes(result) - {"COST", "FLOOR"} == plan["codes"], json.dumps(certificate)
        assert ("COST" in codes(result)) == (plan["total"] != 0 or plan["metal"] != 0)
        assert result["setups"] == plan["setups"]
        assert [int(order["delivered_lo"]) for order in result["orders"]] == plan["lo"]
        assert [int(order["delivered_hi"]) for order in result["orders"]] == plan["hi"]
        short = [max(0, order["min_g"] - lo) for order, lo in zip(certificate["orders"], plan["lo"], strict=True)]
        assert [int(order["short"]) for order in result["orders"]] == short
        interesting += expected[1] > 0
    assert interesting > 100  # the comparison means little if every floor is zero


# ----------------------------------------------------------------------------------------------------------------------
# Is the floor really a floor? Tiny shops, every plan enumerated.


def tiny_shop(rng: random.Random) -> dict:
    """Coils of a few grams and nanometres, so that all plans can be listed. The high rates keep rounding harmless."""
    several = rng.random() < 0.3
    coils = []
    for i in range(1 if several else rng.randint(1, 2)):
        cost = rng.randint(1, 9) * 10**6
        edge = rng.randint(0, 1)
        coils.append(
            miniature()["coils"][0]
            | {
                "id": f"C{i}",
                "tooling": rng.choice(["a", "a", "b"]),
                "width_nm": rng.randint(5, 9),
                "weight_g": rng.randint(2, 6),
                "edge_nm": edge,
                "max_edge_nm": rng.choice([None, edge, edge + 1]),
                "max_strips": rng.randint(1, 4),
                "cost_rate": cost,
                "scrap_rate": rng.randint(0, cost),
                "remnant_rate": rng.randint(0, cost),
                "handling_cost": rng.choice([0, 700, 3000]),
                "return_rate": rng.choice([0, 200_000, 2_000_000]),
                "allow_partial": rng.random() < 0.8,
                "min_run_g": rng.randint(0, 2),
                "min_return_g": rng.randint(0, 2),
            }
        )
    orders = []
    for i in range(rng.randint(1, 2)):
        most = rng.randint(2, 6)
        least = rng.randint(1, most - 1)
        orders.append(
            miniature()["orders"][0]
            | {
                "id": f"O{i}",
                "width_nm": rng.randint(1, 7),
                "min_g": least,
                "max_g": most,
                "curve": [[0, rng.randint(0, 40_000)], [least, 0], [most, rng.choice([0, 0, 5000])]],
                "fill_rate": rng.choice([0, 0, 500_000]),
            }
        )
    rules = {
        "min_remnant_nm": rng.choice([None, 1, 2]),
        "min_remnant_g": rng.randint(0, 1),
        "setup_cost": rng.choice([0, 900, 4000]),
        "max_runs_per_coil": 2 if several else 1,
    }
    eligible = [list(range(len(orders))) for _ in coils]
    return miniature() | {"rules": rules, "coils": coils, "orders": orders, "eligible": eligible, "plan": {"runs": []}}


def all_plans(shop: dict):
    """Every feasible plan. More segments only tighten rule R5, so one segment is enough."""
    per_coil = []
    for c, coil in enumerate(shop["coils"]):
        runs = []
        for counts in itertools.product(*(range(coil["width_nm"] // order["width_nm"] + 1) for order in shop["orders"])):
            strips = [[o, n] for o, n in enumerate(counts) if n]
            free = coil["width_nm"] - sum(n * shop["orders"][o]["width_nm"] for o, n in strips)
            if not strips or free < 0:
                continue
            for consumed, remnant in itertools.product(range(1, coil["weight_g"] + 1), range(free + 1)):
                run = {"coil": c, "consumed_g": consumed, "strips": strips, "remnant_nm": remnant, "segments": 1}
                if not Reference(shop | {"plan": {"runs": [run]}}).plan()["codes"] - {"R7"}:
                    runs.append(run)
        choices = [[], *([run] for run in runs)]
        if shop["rules"]["max_runs_per_coil"] == 2:
            choices += [list(pair) for pair in itertools.combinations_with_replacement(runs, 2)]
        per_coil.append(choices)
    for parts in itertools.product(*per_coil):
        yield [run for part in parts for run in part]


def test_no_plan_of_a_tiny_shop_is_below_the_floor():
    rng = random.Random(7)
    claims, optima = [], []
    while len(optima) < 12:
        shop = tiny_shop(rng)
        plans = list(itertools.islice(all_plans(shop), 6001))
        if not 20 < len(plans) <= 6000:
            continue
        results = [Reference(shop | {"plan": {"runs": runs}}).plan() for runs in plans]
        feasible = [result for result in results if not result["codes"]]
        optima.append({name: min(result[name] for result in feasible) for name in ("total", "metal")})
        for _ in range(150):
            top = rng.choice([1_000_000, 5_000_000, 20_000_000])
            attempt = copy.deepcopy(shop)
            attempt["claims"] = {
                name: {
                    "cost": 0,
                    "floor": 0,
                    "prices": [rng.randint(-top // 10, top) for _ in shop["orders"]],
                    "levels": [
                        sorted(rng.sample(range(1, coil["weight_g"]), rng.randint(0, coil["weight_g"] - 1)))
                        for coil in shop["coils"]
                    ],
                }
                for name in ("total", "metal")
            }
            claims.append((len(optima) - 1, attempt))
    best = [{"total": 0, "metal": 0} for _ in optima]
    for (i, _), result in zip(claims, check_all([certificate for _, certificate in claims]), strict=True):
        for name in ("total", "metal"):
            found = int(result[name]["floor"])
            assert found <= optima[i][name]
            best[i][name] = max(best[i][name], found)
    # Not vacuous: for some shop the best of the random prices must come close to the true optimum.
    assert max(Fraction(b["total"], o["total"]) for b, o in zip(best, optima, strict=True) if o["total"]) > Fraction(8, 10)


# ----------------------------------------------------------------------------------------------------------------------
# The certificate page

_spec = importlib.util.spec_from_file_location("coilmin_render", ROOT / "checker" / "html" / "render.py")
render_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(render_module)
render = render_module.render

HOSTILE = "</script><script>window.hacked = 1</script><!--<script>\u2028]]><img src=x onerror='window.hacked = 1'>{{CHECKER}}&lt;\\u003c\"'"


class PageParts(HTMLParser):
    """The elements of the raw page, as a browser sees them before any script runs."""

    def __init__(self, page: str):
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict]] = []
        self.texts: dict[str, str] = {}
        self._inside: str | None = None
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        self._inside = dict(attrs).get("id", tag)

    def handle_endtag(self, tag):
        self._inside = None

    def handle_data(self, data):
        if self._inside:
            self.texts[self._inside] = self.texts.get(self._inside, "") + data


def hostile_certificate() -> dict:
    certificate = json.loads((ROOT / "tests/fixtures/certificates/small-08.json").read_text())
    certificate |= {"title": HOSTILE, "currency": HOSTILE, "created_at": HOSTILE}
    for row in certificate["coils"] + certificate["orders"]:
        row["id"] += HOSTILE
    for coil in certificate["coils"]:
        coil["tooling"] += HOSTILE
    certificate["left_out"] = [{"scope": HOSTILE, "id": HOSTILE, "reason": HOSTILE}, None, 5, "x", {}, {"scope": "coil", "id": 5}]
    return certificate


def test_page_is_self_contained():
    page = render(miniature())
    parts = PageParts(page)
    urls = [
        value for _, attrs in parts.tags for name, value in attrs.items() if name in ("src", "href", "action", "data", "srcset")
    ]
    assert urls == ["data:,"]
    assert "@import" not in page
    assert "url(#hatch)" in page and "url(http" not in page
    assert not re.search(r"\{\{[A-Z]+\}\}", page)

    policy = next(attrs["content"] for tag, attrs in parts.tags if attrs.get("http-equiv") == "Content-Security-Policy")
    directives = {name: values for name, *values in (part.split() for part in policy.split(";"))}
    assert (
        directives["default-src"]
        == directives["connect-src"]
        == directives["base-uri"]
        == directives["form-action"]
        == ["'none'"]
    )
    assert directives["worker-src"] == ["blob:"]
    assert "unsafe" not in policy
    for directive, blocks in {"script-src": ["checker", "viewer"], "style-src": ["style"]}.items():
        digests = [base64.b64encode(hashlib.sha256(parts.texts[block].encode()).digest()).decode() for block in blocks]
        assert directives[directive] == [f"'sha256-{digest}'" for digest in digests]


@pytest.mark.parametrize("certificate", [miniature(), hostile_certificate()], ids=["plain", "hostile"])
def test_page_carries_the_certificate_unchanged(certificate):
    page = render(certificate)
    parts = PageParts(page)
    assert json.loads(parts.texts["certificate"]) == certificate
    assert parts.texts["title"] == certificate["title"]
    scripts = [attrs for tag, attrs in parts.tags if tag == "script"]
    assert [script["id"] for script in scripts] == ["certificate", "words", "checker", "viewer"]
    assert not [tag for tag, _ in parts.tags if tag == "img"]


def test_page_needs_the_whole_checker(monkeypatch):
    """The page leaves the command line of the checker out, so it has to know where that begins."""
    monkeypatch.setattr(
        Path, "read_text", lambda path, *_: "// no such section" if path.suffix == ".js" else path.read_bytes().decode()
    )
    with pytest.raises(ValueError, match="Command line"):
        render(miniature())


def test_page_language():
    assert '<html lang="vi">' in render(miniature(), "vi")
    for lang in ("en", "de", "", '"><script>', None):
        assert '<html lang="en">' in render(miniature(), lang)


def test_page_for_a_certificate_without_a_title():
    for title in (None, 5, ["x"]):
        assert "<title></title>" in render(miniature() | {"title": title})


def test_dictionaries_match():
    words = json.loads(PageParts(render(miniature())).texts["words"])
    assert set(words) == {"en", "vi"}
    assert list(words["en"]) == list(words["vi"])
    for key, english in words["en"].items():
        vietnamese = words["vi"][key]
        assert english.strip() and vietnamese.strip()
        assert set(re.findall(r"\{\w+\}", english)) == set(re.findall(r"\{\w+\}", vietnamese)), key


PAGE_DRIVER = """
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import vm from "node:vm";
const { JSDOM, VirtualConsole } = createRequire(process.argv[1])("jsdom");

/** jsdom has no workers. This one runs the text as a classic script and is "blocked" by the browser or "dies" on request. */
function addWorkers(window, fate, progress) {
  window.Blob = class { constructor(parts) { this.text = parts.join(""); } };
  window.URL.createObjectURL = (blob) => blob.text;
  window.Worker = class {
    constructor(text, options) {
      const self = { postMessage: (data) => setTimeout(() => this.onmessage({ data: structuredClone(data) })) };
      const blocked = fate === "blocked" || options?.type === "module";
      if (blocked) setTimeout(() => this.onerror({}));
      else vm.runInNewContext(text, { self });
      this.postMessage = (data) => {
        if (blocked) return;
        if (fate === "works") return setTimeout(() => self.onmessage({ data }));
        setTimeout(() => {
          this.onmessage({ data: { share: 0.25 } });
          progress.push(window.document.querySelector("progress").getAttribute("value"));
          this.onerror({});
        });
      };
    }
    terminate() {}
  };
}

const reports = [];
for (const { page, click, worker } of JSON.parse(readFileSync(0, "utf8"))) {
  const errors = [];
  const progress = [];
  const virtualConsole = new VirtualConsole().on("jsdomError", (error) => errors.push(String(error.message)));
  // "dangerously" lets injected scripts run, so that an escape would be noticed. jsdom skips module scripts, so ours are run by hand.
  const { window } = new JSDOM(page, { runScripts: "dangerously", pretendToBeVisual: true, virtualConsole });
  const { document } = window;
  const code = (id) => document.getElementById(id).textContent;
  const texts = (selector) => [...document.querySelectorAll(selector)].map((node) => node.textContent);
  if (worker) addWorkers(window, worker, progress);
  const before = document.getElementById("page").textContent;
  window.eval(`(() => {${code("checker")}})()`);
  const check = window.coilminCheck;
  let checkedHere = false;
  window.coilminCheck = (text) => { checkedHere = true; return check(text); };
  window.eval(`(() => {${code("viewer")}})()`);
  const during = [texts(".status")[0], texts("progress").length];
  while (!document.querySelector("pre")) await new Promise((resolve) => setTimeout(resolve, 5));
  if (click) document.querySelector(`.languages [lang="${click}"]`).click();
  reports.push({
    errors,
    before,
    during,
    progress,
    checkedHere,
    hacked: window.hacked ?? null,
    lang: document.documentElement.lang,
    title: document.title,
    heading: texts("h1")[0],
    status: texts(".status")[0],
    bad: texts(".bad")[0] ?? null,
    wrong: document.querySelectorAll(".wrong").length,
    conditions: texts(".verdict li"),
    fields: texts(".fields dd"),
    sections: texts("h2"),
    section: Object.fromEntries([...document.querySelectorAll("section")].map((node) => [node.querySelector("h2").textContent, node.textContent])),
    rows: [...document.querySelectorAll(".verdict tbody tr")].map((row) => [...row.querySelectorAll("td")].map((cell) => cell.firstChild.textContent)),
    bars: [...document.querySelectorAll(".bar")].map((bar) => [...bar.querySelectorAll("rect")].map((rect) => [rect.getAttribute("class"), rect.getAttribute("width")])),
    images: document.images.length,
    scripts: document.scripts.length,
    text: document.getElementById("page").textContent,
  });
  window.close();
}
console.log(JSON.stringify(reports));
"""


def open_pages(requests: list[dict]) -> list[dict]:
    """Open pages in jsdom. Without a wish for a worker there is none, so this also covers the fallback for such browsers."""
    if not (ROOT / "web" / "node_modules" / "jsdom").is_dir():
        pytest.skip("needs jsdom from web/ (cd web && npm install)")
    done = subprocess.run(
        ["node", "--input-type=module", "-e", PAGE_DRIVER, str(ROOT / "web" / "package.json")],
        input=json.dumps(requests),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    reports = json.loads(done.stdout)
    assert [report["errors"] for report in reports] == [[] for _ in reports]
    return reports


def test_page_says_that_nothing_is_checked_until_its_scripts_run():
    for lang in ("en", "vi"):
        report = open_pages([{"page": render(miniature(), lang)}])[0]
        assert "miniature" in report["before"]
        assert "Nothing has been checked yet." in report["before"]
        assert "Chưa kiểm tra gì cả." in report["before"]
        assert "Nothing has been checked yet." not in report["text"]
        assert report["during"] == [
            {"en": "Checking the plan on this computer …", "vi": "Đang kiểm tra kế hoạch ngay trên máy này"}[lang],
            1,
        ]


def test_page_checks_in_a_classic_worker():
    """Module workers do not start on a page without an origin: a file on disk, or the view inside Coilmin."""
    page = render(miniature())
    works, blocked, dies = open_pages([{"page": page, "worker": fate} for fate in ("works", "blocked", "dies")])
    assert not works["checkedHere"]
    assert blocked["checkedHere"]
    for report in (works, blocked):
        assert report["status"] == "The plan can be run as written, and both floors are proven."

    # A worker that ran out of memory says nothing about the plan, and the page must not try the same itself.
    assert not dies["checkedHere"]
    assert dies["progress"] == ["0.25"]
    assert dies["status"] == "Not finished: the check stopped before it had a result."
    assert dies["bad"] is None
    assert dies["sections"] == ["Verdict", "Check it again, independently"]


def test_page_for_a_file_that_is_too_large():
    english, vietnamese, wrong = open_pages(
        [
            {"page": render(too_large("total"))},
            {"page": render(too_large("total"), "vi")},
            {"page": render(edited(too_large("total"), {"claims.metal.cost": 5}))},
        ]
    )
    assert english["status"] == "Not finished: this file is too large to check completely in the browser."
    assert vietnamese["status"] == "Chưa kiểm tra xong: tệp này quá lớn để kiểm tra trọn vẹn trong trình duyệt."
    for report in (english, vietnamese):
        assert report["bad"] is None
        assert report["wrong"] == 0
        assert "Python" in report["section"][report["sections"][0]]
        assert len(report["bars"]) == 1  # the plan itself is shown
    # The costs and the floor that was finished are there.
    assert english["rows"] == [
        ["600.00 USD", "600.00 USD"],
        ["0.00 USD", "0.00 USD"],
        ["740.00 USD", "740.00 USD"],
        ["0.00 USD", "not recomputed here"],
    ]
    assert "Your browser has just worked out all choices" not in english["text"]

    assert wrong["status"] == "NOT VALID"
    assert "COST" in wrong["bad"] and "LIMIT" not in wrong["bad"]  # too large is not something that is wrong
    assert wrong["wrong"] == 1
    assert wrong["rows"][3] == ["0.00 USD", "not recomputed here"]


def with_decisions() -> dict:
    """A plan in which people locked a coil, forbade pairs and set rows aside, and two rows that the planner could not use."""
    certificate = edited(miniature(), {"coils.0.locked": True})
    aside = "set aside by the user"
    certificate["left_out"] = [
        {"scope": "coil", "id": "C8", "code": "set_aside", "reason": aside},
        {"scope": "coil", "id": "C9", "code": "set_aside", "reason": aside},
        {"scope": "order", "id": "B", "code": "set_aside", "reason": aside},
        {"scope": "order", "id": "D", "code": "order_coils_aside", "reason": "every coil that would match was set aside"},
        {"scope": "coil", "id": "C7", "code": "coil_too_wide", "reason": "wider than the line takes (1600 mm)"},
        {"scope": "order", "id": "E", "code": "order_table", "reason": "a reason from a later version"},
        {"scope": "order", "id": "F", "reason": "a reason without a code"},
    ]
    return certificate | {"forbidden_pairs": 3}


def test_page_shows_what_people_decided():
    english, vietnamese = open_pages([{"page": render(with_decisions(), lang)} for lang in ("en", "vi")])
    assert english["conditions"] == [
        "Locked coils: 1 of 1. The floors only cover plans that contain exactly their runs.",
        "Forbidden combinations of a coil and an order: 3. The floors only cover plans without them.",
        "Coils left out: 2. The floors do not cover plans that use them.",
        "Orders left out: 1. They are in none of these numbers.",
    ]
    assert len(vietnamese["conditions"]) == 4
    assert english["fields"][2:4] == ["1, and 2 left out by hand", "1, and 1 left out by hand"]
    assert "3 combinations" in english["section"]["Rules the plan had to follow"]
    assert "1 of 1." in english["section"]["Rules the plan had to follow"]

    # Rows set aside are not mixed with rows that the planner could not use.
    aside, unused = english["section"]["Left out by hand"], english["section"]["Rows the planner could not use"]
    assert "Coils (2)C8, C9" in aside and "Orders (1)B" in aside
    assert "C8" not in unused and "set aside by the user" not in english["text"]
    for reason in (
        "every coil that would match was set aside",
        "wider than the line takes (1600 mm)",
        "a reason from a later version",
    ):
        assert reason in unused

    translated = vietnamese["section"]["Các dòng dữ liệu Coilmin không dùng được"]
    assert "Tất cả các cuộn phù hợp với đơn này đều đã bị loại ra khỏi kế hoạch." in translated
    assert "Rộng quá khổ lớn nhất mà dây chuyền nhận." in translated
    assert (
        "a reason from a later version" in translated and "a reason without a code" in translated
    )  # better English than nothing
    assert "every coil that would match" not in translated


def test_page_without_decisions_mentions_none():
    odd = {"forbidden_pairs": "3", "left_out": {"code": "set_aside"}}
    for certificate in (miniature(), miniature() | {"forbidden_pairs": 0, "left_out": []}, miniature() | odd):
        report = open_pages([{"page": render(certificate)}])[0]
        assert report["conditions"] == []
        assert report["fields"][2:4] == ["1", "1"]
        assert len(report["sections"]) == 7


def test_every_fixture_can_be_shown():
    names = [path for path in FIXTURES if path.stem != "demo-by-hand"]
    certificates = [json.loads(path.read_text()) for path in names]
    reports = open_pages([{"page": render(certificate, lang)} for certificate in certificates for lang in ("en", "vi")])
    for i, report in enumerate(reports):
        certificate = certificates[i // 2]
        assert report["bad"] is None
        assert report["lang"] == ("en", "vi")[i % 2]
        assert len(report["sections"]) == (8 if "left_out" in certificate else 7)
        assert len(report["bars"]) == len(certificate["plan"]["runs"])
        assert not re.search(r"undefined|NaN|\[object|\{\w+\}", report["text"])


def test_page_shows_the_plan():
    english, vietnamese = open_pages([{"page": render(miniature())}, {"page": render(miniature()), "click": "vi"}])
    assert english["status"] == "The plan can be run as written, and both floors are proven."
    assert english["rows"] == [["600.00 USD", "600.00 USD", "Nothing"], ["740.00 USD", "740.00 USD", "Nothing"]]
    assert english["sections"] == [
        "Verdict",
        "What this certificate does not prove",
        "Rules the plan had to follow",
        "The plan, run by run",
        "Orders",
        "How the floor works",
        "Check it again, independently",
    ]
    # Drawn to scale: 50 mm of trim, three strips of 300 mm, 50 mm of trim on a coil of 1000 mm.
    strips = [["strip tint-0", "30%"]] * 3
    assert english["bars"] == [[["outline", "100%"], ["trim", "5%"], *strips, ["trim", "5%"]]]

    assert vietnamese["lang"] == "vi"
    assert vietnamese["rows"][0][:2] == ["600,00 USD", "600,00 USD"]
    assert "Số cuộn trong danh sách" in vietnamese["text"]


def test_page_never_rounds_a_floor_up():
    certificate = edited(miniature(), {"claims.metal.floor": 599_999_999, "claims.total.floor": 0})
    # The page shows what it proved itself, so the recomputed floor has to end in a fraction of a cent.
    certificate["rules"]["min_remnant_nm"] = 50_000_000
    certificate["plan"]["runs"][0]["remnant_nm"] = 80_000_000
    certificate["claims"]["metal"] |= {"cost": 280_000_000, "floor": 279_999_000}
    certificate["claims"]["total"] |= {"cost": 420_000_000, "floor": 419_999_000}
    report = open_pages([{"page": render(certificate)}])[0]
    assert report["rows"] == [["280.00 USD", "279.99 USD", "0.01 USD"], ["420.00 USD", "419.99 USD", "0.01 USD"]]


def test_page_with_a_currency_without_cents():
    certificate = miniature() | {"currency": "VND", "units_per_currency": 100}
    report = open_pages([{"page": render(certificate, "vi")}])[0]
    assert report["rows"][0][0] == "6.000.000 VND"


def test_only_a_coil_in_one_piece_is_called_uncut():
    whole = {"orders.0.width_nm": 1_000_000_000, "orders.0.max_g": 10_000_000, "plan.runs.0.strips": [[0, 1]]}
    whole["orders.0.curve"] = [[0, 9_000_000_000], [10_000_000, 0]]
    halves = whole | {"orders.0.width_nm": 500_000_000, "plan.runs.0.strips": [[0, 2]], "coils.0.edge_nm": 0}
    uncut, cut = open_pages([{"page": render(edited(miniature(), changes))} for changes in (whole, halves)])
    assert uncut["bars"][0][1:] == [["strip tint-0", "100%"]]
    assert "not cut" in uncut["text"]
    assert cut["bars"][0][1:] == [["strip tint-0", "50%"]] * 2
    assert "not cut" not in cut["text"]


def test_tampered_page_is_loudly_red():
    wrong_floor = edited(miniature(), {"claims.metal.floor": 600_000_001})
    wrong_plan = edited(miniature(), {"plan.runs.0.strips": [[0, 4]]})
    wrong_run = edited(miniature(), {"plan.runs.0.coil": 7})
    wrong_type = edited(miniature(), {"coils.0.weight_g": "10"})
    too_large = edited(miniature(), {"coils.0.cost_rate": 2**60})
    pages = [render(certificate) for certificate in (wrong_floor, wrong_plan, wrong_run, wrong_type, too_large)]
    broken_json = render(miniature()).replace('"format":"coilmin-certificate"', '"format":', 1)
    reports = open_pages([{"page": page} for page in [*pages, broken_json]])
    assert [report["status"] for report in reports] == ["NOT VALID"] * 6
    floor_report, plan_report, _, type_report, large_report, json_report = reports
    assert "The claimed floor is not proven." in floor_report["bad"]
    assert "The strips leave too little metal" in plan_report["bad"]
    assert "An order gets more than its upper limit." in plan_report["bad"]
    for report in (type_report, large_report):
        assert "coils[0]" in report["bad"]
    for report in (type_report, large_report, json_report):
        assert report["sections"] == ["Verdict", "Check it again, independently"]


def test_hostile_text_stays_text():
    broken = edited(hostile_certificate(), {"claims.total.cost": 1, "eligible": [[]] * 5})
    for report in open_pages([{"page": render(hostile_certificate(), "vi")}, {"page": render(broken)}]):
        assert report["hacked"] is None
        assert report["images"] == 0
        assert report["scripts"] == 4
        assert report["heading"] == HOSTILE
        assert report["text"].count(HOSTILE) > 5
