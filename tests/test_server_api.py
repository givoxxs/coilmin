"""Lines, batches, plans, imports and downloads."""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote

import openpyxl
import pytest
from coilmin.domain import Settings
from coilmin_server import errors, planning
from fastapi.testclient import TestClient
from test_server_kit import COILS, ORDERS, RUN, config, error, events, ok, running, small_batch, start


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with running(config(tmp_path)) as c:
        yield c


def patch(client: TestClient, batch: dict, status: int = 200, **values: object) -> dict:
    return ok(client.patch(f"/api/batches/{batch['id']}", json={"rev": batch["rev"], **values}), status)


def by_hand(client: TestClient, batch: dict, **more: object) -> dict:
    return ok(client.post(f"/api/batches/{batch['id']}/plans", json={"name": "By hand", "runs": [RUN], **more}), 201)


def test_search_across_batches(client: TestClient) -> None:
    first = small_batch(client, "Thép Hà Nội")
    second = small_batch(client)
    plan = by_hand(client, first)

    def find(query: str, **options: object) -> list:
        return ok(client.post("/api/search", json={"query": query, **options}))

    assert find("HÀ NỘI")[0]["batch"] == first["id"]
    assert find("by HAND")[0]["id"] == plan["id"]
    assert {row["batch"] for row in find("so-0")} == {first["id"], second["id"]}
    assert len(find("shelving", exclude=first["id"])) == len(ORDERS)
    assert len(find("C0", offset=1)) == 1
    assert find("%") == []


def test_search_does_not_need_accents(client: TestClient) -> None:
    orders = [{**ORDERS[0], "customer": "Ống thép An Phú"}, {**ORDERS[1], "customer": "CÔNG TY ĐÔNG Á"}]
    batch = small_batch(client, "Lô tháng Mười Hai")
    patch(client, batch, orders=orders)

    def find(query: str) -> list[str]:
        return [row["label"].split(" · ")[-1] for row in ok(client.post("/api/search", json={"query": query}))]

    for query in ("an phu", "AN PHÚ", "ong thep", unicodedata.normalize("NFD", "Ống thép")):
        assert find(query) == ["Ống thép An Phú"]
    assert find("dong a") == find("đông á") == ["CÔNG TY ĐÔNG Á"]
    assert find("lo thang muoi hai") == ["Lô tháng Mười Hai"]
    assert find("phu an") == []


# --- lines -----------------------------------------------------------------------------------------------------------


def test_there_is_always_a_line(client: TestClient) -> None:
    metric, first = ok(client.get("/api/lines"))
    assert metric["settings"] == Settings(name=metric["settings"]["name"]).model_dump(mode="json")
    assert first["settings"] == Settings.in_inches(name=first["settings"]["name"]).model_dump(mode="json")
    ok(client.delete(f"/api/lines/{metric['id']}"))
    error(client.delete(f"/api/lines/{first['id']}"), 409, "last_line")
    second = ok(client.post("/api/lines", json={"settings": {"name": "Line 2", "currency": "EUR"}}), 201)
    changed = {**second["settings"], "max_coil_width_mm": 1250}
    assert ok(client.put(f"/api/lines/{second['id']}", json={"settings": changed}))["settings"]["max_coil_width_mm"] == 1250
    ok(client.delete(f"/api/lines/{first['id']}"))
    assert [x["id"] for x in ok(client.get("/api/lines"))] == [second["id"]]
    error(client.put("/api/lines/nope", json={"settings": changed}), 404, "line_not_found")
    error(client.delete("/api/lines/nope"), 404, "line_not_found")


def test_a_line_with_impossible_rules_is_refused(client: TestClient) -> None:
    bands = [{"max_thickness_mm": t, "edge_trim_mm": 5, "max_cuts": 5, "min_strip_mm": 30} for t in (3, 2)]
    fields = error(client.post("/api/lines", json={"settings": {"bands": bands}}), 422, "validation_failed")["fields"]
    assert fields == [{"path": "settings", "message": "thickness bands must be in ascending order without repeats"}]


# --- batches ---------------------------------------------------------------------------------------------------------


def test_a_batch_copies_the_settings_of_its_line(client: TestClient) -> None:
    line = ok(client.post("/api/lines", json={"settings": {"currency": "CHF"}}), 201)
    batch = ok(client.post("/api/batches", json={"name": " Week 51 ", "line_id": line["id"]}), 201)
    assert batch["name"] == "Week 51" and batch["settings"]["currency"] == "CHF"
    ok(client.put(f"/api/lines/{line['id']}", json={"settings": {"currency": "SEK"}}))
    assert ok(client.get(f"/api/batches/{batch['id']}")) == batch
    error(client.post("/api/batches", json={"name": "x", "line_id": "nope"}), 404, "line_not_found")
    assert error(client.post("/api/batches", json={}), 422, "validation_failed")["fields"][0]["path"] == "name"
    error(client.post("/api/batches", json={"name": "  "}), 422, "validation_failed")


def test_a_batch_can_start_with_other_settings_than_its_line(client: TestClient) -> None:
    line = ok(client.post("/api/lines", json={"settings": {"name": "Line 1", "currency": "USD"}}), 201)
    money = {"currency": "VND", "price_per_kg": 17500, "line_cost_per_hour": 1500000}
    body = {"name": "Week 51", "line_id": line["id"], "settings": line["settings"] | money}
    batch = ok(client.post("/api/batches", json=body), 201)
    assert batch["settings"] == line["settings"] | money
    assert ok(client.get(f"/api/batches/{batch['id']}")) == batch
    assert ok(client.get("/api/lines"))[-1] == line
    refused = error(client.post("/api/batches", json=body | {"settings": {"currency": "dong"}}), 422, "validation_failed")
    assert refused["fields"][0]["path"] == "settings.currency"
    assert len(ok(client.get("/api/batches"))) == 1


def test_saving_needs_the_latest_revision(client: TestClient) -> None:
    batch = small_batch(client)
    renamed = patch(client, batch, name="Week 52")
    assert (renamed["name"], renamed["rev"], renamed["coils"]) == ("Week 52", batch["rev"] + 1, batch["coils"])
    answer = client.patch(f"/api/batches/{batch['id']}", json={"rev": batch["rev"], "coils": []})
    assert error(answer, 409, "stale_rev") == {"rev": renamed["rev"]}
    assert ok(client.get(f"/api/batches/{batch['id']}")) == renamed
    error(client.patch("/api/batches/nope", json={"rev": 1, "name": "x"}), 404, "batch_not_found")


def test_the_data_check_speaks_about_rows_that_cannot_be_planned(client: TestClient) -> None:
    batch = small_batch(client)
    assert batch["issues"] == []
    batch = patch(client, batch, orders=[*ORDERS, {**ORDERS[0], "id": "SO-9", "thickness_mm": 5}])
    (issue,) = batch["issues"]
    assert (issue["level"], issue["id"], issue["code"], issue["params"]) == (
        "error",
        "SO-9",
        "order_no_gauge",
        {"nearest_mm": 2.0},
    )


def test_wrong_values_are_named_with_their_place(client: TestClient) -> None:
    batch = small_batch(client)
    url = f"/api/batches/{batch['id']}"
    rows = [*COILS[:3], {**COILS[3], "width_mm": -5}]
    fields = error(client.patch(url, json={"rev": 2, "coils": rows}), 422, "validation_failed")["fields"]
    assert [f["path"] for f in fields] == ["coils.3.width_mm"]
    fields = error(client.patch(url, json={"rev": 2, "coils": [*COILS, COILS[1]]}), 422, "validation_failed")["fields"]
    assert [f["path"] for f in fields] == ["coils.4.id"]
    many = error(client.patch(url, json={"rev": 2, "coils": [{}] * 1000}), 422, "validation_failed")
    assert len(many["fields"]) == 100 and many["count"] == 5000
    too_many = [{**COILS[0], "id": f"C{i}"} for i in range(5001)]
    assert error(client.patch(url, json={"rev": 2, "coils": too_many}), 422, "validation_failed")["fields"][0]["path"] == "coils"
    headers = {"Content-Type": "application/json"}
    error(client.patch(url, content='{"rev": 2, "coils": [', headers=headers), 400, "bad_json")
    error(client.patch(url, content='{"rev": 2, "price": NaN}', headers=headers), 422, "validation_failed")
    assert ok(client.get(url)) == batch


def test_duplicate_and_delete(client: TestClient) -> None:
    batch = small_batch(client)
    by_hand(client, batch)
    copy = ok(client.post(f"/api/batches/{batch['id']}/duplicate"), 201)
    assert copy["name"] == "Week 51 (copy)" and copy["coils"] == batch["coils"] and copy["plans"] == []
    ok(client.delete(f"/api/batches/{batch['id']}"))
    error(client.get(f"/api/batches/{batch['id']}"), 404, "batch_not_found")
    error(client.delete(f"/api/batches/{batch['id']}"), 404, "batch_not_found")
    assert [b["id"] for b in ok(client.get("/api/batches"))] == [copy["id"]]


def test_the_list_shows_the_latest_change_first(client: TestClient) -> None:
    first, second = small_batch(client, "One"), small_batch(client, "Two")
    assert [b["name"] for b in ok(client.get("/api/batches"))] == ["Two", "One"]
    patch(client, first, name="One again")
    summary = ok(client.get("/api/batches"))[0]
    assert summary["name"] == "One again"
    assert (summary["coils"], summary["orders"], summary["grades"]) == (4, 5, ["S235JR"])
    assert (summary["latest"], summary["plans"], summary["running_job"], summary["sample"]) == (None, 0, None, False)
    by_hand(client, second)
    assert ok(client.get("/api/batches"))[0]["plans"] == 1


def test_a_damaged_batch_does_not_break_the_others(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    with running(cfg) as client:
        bad, good = small_batch(client, "Bad"), small_batch(client, "Good")
        plan = by_hand(client, bad)
        with sqlite3.connect(cfg.data / "coilmin.sqlite3") as db:
            db.execute("UPDATE batches SET coils = '[{', grades = '' WHERE id = ?", (bad["id"],))
            db.execute("UPDATE plans SET totals = 'x', view = 'x' WHERE id = ?", (plan["id"],))
        assert {b["name"] for b in ok(client.get("/api/batches"))} == {"Bad", "Good"}
        assert ok(client.get(f"/api/batches/{good['id']}"))["coils"] == good["coils"]
        error(client.get(f"/api/batches/{bad['id']}"), 500, "batch_damaged")
        error(client.get(f"/api/plans/{plan['id']}"), 500, "internal_error")
        ok(client.delete(f"/api/batches/{bad['id']}"))


def test_everything_is_still_there_after_a_restart(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    with running(cfg) as client:
        batch = small_batch(client)
        plan = by_hand(client, batch)
    with running(cfg) as client:
        assert ok(client.get(f"/api/plans/{plan['id']}")) == plan
        assert len(ok(client.get("/api/lines"))) == 2
        with pytest.raises(RuntimeError, match="already using"), running(cfg):
            pass


def test_a_database_from_a_newer_version_is_left_alone(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    with running(cfg):
        pass
    with sqlite3.connect(cfg.data / "coilmin.sqlite3") as db:
        db.execute("PRAGMA user_version = 99")
    with pytest.raises(RuntimeError, match="newer"), running(cfg):
        pass


# --- plans -----------------------------------------------------------------------------------------------------------


def test_checking_and_storing_a_plan_made_by_hand(client: TestClient) -> None:
    batch = small_batch(client)
    found = ok(client.get(f"/api/plans/{events(client, start(client, batch['id']))[-1]['plan_id']}"))
    url = f"/api/batches/{batch['id']}"

    bare = ok(client.post(f"{url}/check", json={"runs": [RUN]}))
    assert set(bare) == {"feasible", "view", "run_problems", "issues"}
    assert bare["feasible"] and "metal_floor" not in bare["view"]["totals"]
    check = ok(client.post(f"{url}/check", json={"runs": [RUN], "floor_from": found["id"]}))
    assert check["view"]["totals"]["total_floor"] == pytest.approx(found["totals"]["total_floor"], rel=0.01)
    assert check["view"]["totals"]["total_cost"] >= found["totals"]["total_floor"]

    unknown = {"coil": "C0", "strips": [{"order": "SO-77", "count": 1}]}
    bad = ok(client.post(f"{url}/check", json={"runs": [RUN, unknown]}))
    assert not bad["feasible"] and bad["run_problems"][0]["run"] == 1
    fields = error(client.post(f"{url}/plans", json={"name": "x", "runs": [RUN, unknown]}), 422, "bad_runs")["fields"]
    assert fields[0]["path"] == "runs.1"
    error(client.post(f"{url}/check", json={"runs": [], "floor_from": "nope"}), 404, "plan_not_found")

    plan = by_hand(client, batch, floor_from=found["id"])
    assert (plan["kind"], plan["stopped"], plan["groups"], plan["feasible"]) == ("edited", None, None, True)
    assert plan["verified"] is True
    too_much = {"coil": "C0", "strips": [{"order": "SO-1", "count": 5}]}
    impossible = by_hand(client, batch, runs=[too_much])
    assert not impossible["feasible"] and impossible["view"]["problems"] and impossible["verified"] is None

    assert ok(client.patch(f"/api/plans/{plan['id']}", json={"name": "Agreed"}))["name"] == "Agreed"
    ok(client.delete(f"/api/plans/{impossible['id']}"))
    assert [p["name"] for p in ok(client.get(url))["plans"]] == ["Agreed", "Plan 1"]
    error(client.get(f"/api/plans/{impossible['id']}"), 404, "plan_not_found")


def test_plans_are_named_in_the_language_of_the_user(client: TestClient) -> None:
    batch = small_batch(client)
    for name in ("Kế hoạch", "Kế hoạch"):
        events(client, start(client, batch["id"], name=name))
    assert {p["name"] for p in ok(client.get(f"/api/batches/{batch['id']}"))["plans"]} == {"Kế hoạch 1", "Kế hoạch 2"}


def test_runs_with_the_same_knives_are_cut_behind_each_other(client: TestClient) -> None:
    batch = small_batch(client)
    first, second = ({"coil": c, "strips": [{"order": o, "count": 1}]} for c, o in (("C0", "SO-1"), ("C1", "SO-2")))
    plan = by_hand(client, batch, runs=[first, second, first | {"coil": "C2"}, {"coil": "C3", "strips": []}])
    assert [(r["coil"], r["setup"]) for r in plan["view"]["runs"]] == [("C0", 1), ("C2", 1), ("C1", 2)]
    assert [r["coil"] for r in plan["runs"]] == ["C0", "C2", "C1"]


def test_a_batch_is_compiled_once_for_all_checks_of_its_plans(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    compiled = []
    compile_instance = planning.compile_instance
    monkeypatch.setattr(planning, "compile_instance", lambda *args: compiled.append(args) or compile_instance(*args))
    batch = small_batch(client)
    for seconds in (2, 5, 15):  # a slow computer needs more time to prove a floor
        found = ok(client.get(f"/api/plans/{events(client, start(client, batch['id'], seconds=seconds))[-1]['plan_id']}"))
        if found["view"]["totals"]["total_floor"]:
            break

    def check() -> dict:
        body = {"runs": [RUN], "floor_from": found["id"]}
        return ok(client.post(f"/api/batches/{batch['id']}/check", json=body))["view"]

    saved = len(compiled)
    first = check()
    assert check() == first
    by_hand(client, batch, floor_from=found["id"])
    assert len(compiled) == saved

    # what only looks different is still shown as it is now, and a new rule counts at once
    batch = patch(client, batch, orders=batch["orders"][::-1])
    assert [o["id"] for o in check()["orders"]] == [o["id"] for o in first["orders"]][::-1]
    batch = patch(client, batch, settings={**batch["settings"], "width_unit": "in"})
    certificate = client.get(f"/api/plans/{by_hand(client, batch)['id']}/certificate.json").json()
    assert certificate["display"]["width"] == "in" and certificate["title"] == batch["name"]
    patch(client, batch, settings={**batch["settings"], "line_cost_per_hour": batch["settings"]["line_cost_per_hour"] / 4})
    cheaper = check()
    for total in ("total_cost", "total_floor"):
        assert cheaper["totals"][total] < first["totals"][total]


def test_a_plan_without_runs_has_no_percentage(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    with running(cfg) as client:
        plan = by_hand(client, small_batch(client), runs=[])
        assert plan["feasible"] and plan["verified"] is None  # nothing to check
        with sqlite3.connect(cfg.data / "coilmin.sqlite3") as db:  # as earlier versions have stored it
            db.execute(
                "UPDATE plans SET totals = json_set(totals, '$.metal_pct', 0), view = json_set(view, '$.totals.metal_pct', 0)"
            )
        plan = ok(client.get(f"/api/plans/{plan['id']}"))
        assert plan["totals"]["metal_pct"] is None and plan["totals"] == plan["view"]["totals"]
        assert ok(client.get("/api/batches"))[0]["latest"]["metal_pct"] is None


def test_the_list_never_shows_figures_of_a_rejected_plan(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    with running(cfg) as client:
        batch = small_batch(client)
        good, bad = by_hand(client, batch), by_hand(client, batch)

        def latest() -> str | None:
            shown = ok(client.get("/api/batches"))[0]["latest"]
            return shown and shown["plan_id"]

        assert latest() == bad["id"]
        with sqlite3.connect(cfg.data / "coilmin.sqlite3") as db:
            db.execute("UPDATE plans SET verified = 0 WHERE id = ?", (bad["id"],))
        assert latest() == good["id"]
        with sqlite3.connect(cfg.data / "coilmin.sqlite3") as db:
            db.execute("UPDATE plans SET verified = 0")
        assert latest() is None


def test_a_plan_that_breaks_rules_never_stands_for_the_batch(client: TestClient) -> None:
    batch = small_batch(client)
    too_much = [{"coil": "C0", "strips": [{"order": "SO-1", "count": 5}]}]

    def latest() -> tuple[str, bool]:
        shown = ok(client.get("/api/batches"))[0]["latest"]
        return shown["plan_id"], shown["feasible"]

    broken = [by_hand(client, batch, runs=too_much)["id"] for _ in range(2)]
    assert latest() == (broken[1], False)  # nothing else to show: the newest of them, marked
    good = by_hand(client, batch)["id"]
    assert latest() == (good, True)
    newest = by_hand(client, batch, runs=too_much)["id"]
    assert latest() == (good, True)
    newer = by_hand(client, batch)["id"]
    assert latest() == (newer, True)
    for plan in (good, newer):
        ok(client.delete(f"/api/plans/{plan}"))
    assert latest() == (newest, False)


def test_a_plan_knows_the_orders_that_no_coil_serves(client: TestClient) -> None:
    batch = small_batch(client)
    odd = {**batch["orders"][0], "id": "SO-X", "customer": "Đại Phát", "grade": "X999"}
    batch = patch(client, batch, orders=[*batch["orders"], odd])
    assert [i["id"] for i in batch["issues"] if i["level"] == "error"] == ["SO-X"]
    plan = by_hand(client, batch)
    assert "SO-X" not in {o["id"] for o in plan["view"]["orders"]}
    patch(client, batch, orders=batch["orders"][:-1])  # the plan keeps what it was made from
    (left,) = (i for i in ok(client.get(f"/api/plans/{plan['id']}"))["issues"] if i["level"] == "error")
    assert (left["code"], left["order"]) == ("order_no_grade", odd)
    sheet = openpyxl.load_workbook(BytesIO(client.get(f"/api/plans/{plan['id']}/plan.xlsx").content))["Orders"]
    listed = [row[0] for row in sheet.iter_rows(min_row=2, values_only=True)]
    assert listed[0] == odd["id"] and listed.count(odd["id"]) == 1  # Excel lists it as well


def test_every_download_of_a_plan_without_runs(client: TestClient) -> None:
    plan = by_hand(client, small_batch(client), runs=[])
    for path in ("plan.csv", "tickets.pdf", "certificate.html", "certificate.json", "plan.xlsx"):
        assert client.get(f"/api/plans/{plan['id']}/{path}").status_code == 200, path


def test_a_plan_is_stale_while_the_data_differs_from_what_it_was_made_from(client: TestClient) -> None:
    batch = small_batch(client)
    plan = by_hand(client, batch)

    def stale() -> bool:
        states = {
            ok(client.get(f"/api/batches/{batch['id']}"))["plans"][0]["stale"],
            ok(client.get(f"/api/plans/{plan['id']}"))["stale"],
        }
        assert len(states) == 1
        return states.pop()

    assert not stale()
    batch = patch(client, batch, name="Other name", actual=[RUN], settings={**batch["settings"], "width_unit": "in"})
    assert not stale()  # only shown differently
    batch = patch(client, batch, coils=batch["coils"][::-1])
    assert not stale()
    batch = patch(client, batch, settings={**batch["settings"], "price_per_kg": 2})
    assert stale()
    batch = patch(client, batch, settings={**batch["settings"], "price_per_kg": 1.1})
    assert not stale()  # taken back
    patch(client, batch, constraints={"skip_coils": ["C3"]})
    assert stale()


def test_advice(client: TestClient) -> None:
    batch = small_batch(client)
    url = f"/api/batches/{batch['id']}/advice"
    (group,) = ok(client.post(url, json={"step_mm": 100}))
    assert group["grade"] == "S235JR" and group["best"]
    error(client.post(url, json={"step_mm": 0}), 422, "validation_failed")


def test_the_documentation_names_every_error() -> None:
    root = Path(planning.__file__).parents[2]
    doc = (root / "docs/API.md").read_text()
    source = "".join(p.read_text() for p in (root / "server/coilmin_server").glob("*.py"))
    codes = {*re.findall(r'(?:ApiError\(\s*\d{3},|failure\(|ImportProblem\()\s*"(\w+)"', source), *errors.CODES.values()}
    statuses = {*re.findall(r"ApiError\(\s*(\d{3}),", source), *map(str, errors.CODES)}
    assert len(codes) > 40 and len(statuses) > 8
    assert {c for c in codes if not re.search(rf"\b{c}\b", doc)} == set()
    assert {s for s in statuses if not re.search(rf"\b{s}\b", doc)} == set()


# --- demo data, import, files ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("kind", "currency", "units"), [("metric", "EUR", ("mm", "kg")), ("inch", "USD", ("in", "lb"))])
def test_the_demo_data_comes_with_the_plan_that_was_run(client: TestClient, kind: str, currency: str, units: tuple) -> None:
    batch = ok(client.post("/api/batches", json={"name": "Try it", "sample": kind}), 201)
    s = batch["settings"]
    assert (s["currency"], s["width_unit"], s["weight_unit"]) == (currency, *units)
    assert batch["sample"] and len(batch["coils"]) == 51 and len(batch["orders"]) == 67
    assert batch["coils"][0]["width_mm"] == pytest.approx(1500 if kind == "metric" else 60 * 25.4)
    assert batch["coils"][0]["price_per_kg"] == pytest.approx(0.928, abs=0.002)
    assert {i["id"] for i in batch["issues"] if i["level"] == "error"} == {"SO-7390", "SO-7391"}
    check = ok(client.post(f"/api/batches/{batch['id']}/check", json={"runs": batch["actual"]}))
    assert not check["run_problems"] and check["feasible"]


def test_the_demo_names_its_customers_in_the_language_of_the_reader(client: TestClient) -> None:
    english, vietnamese = (ok(client.post("/api/batches", json={"sample": "metric", "lang": lang}), 201) for lang in ("en", "vi"))
    for rows, field in (("coils", "finish"), ("orders", "finish"), ("orders", "customer")):
        for mine, theirs in zip(english[rows], vietnamese[rows], strict=True):
            assert bool(mine[field]) == bool(theirs[field])
            assert not mine[field] or mine[field] != theirs[field]  # every word is translated
            assert {k: v for k, v in mine.items() if k not in ("customer", "finish")} == {
                k: v for k, v in theirs.items() if k not in ("customer", "finish")
            }
    assert english["actual"] == vietnamese["actual"]


def test_the_demo_has_a_name_of_its_own(client: TestClient) -> None:
    assert "Demo" in ok(client.post("/api/batches", json={"sample": "inch"}), 201)["name"]


def test_import_goes_through_the_browser(client: TestClient, tmp_path: Path) -> None:
    text = "Coil ID;Grade;Thickness (mm);Width (mm);Weight (kg)\nA1;DC01;1,5;1250;12000\n;;;;\nA2;DC01;1,5;1000;x\n"
    file = {"file": ("../../etc/coils.csv", text.encode(), "text/csv")}
    guess = ok(client.post("/api/import/inspect", files=file, data={"kind": "coils"}))
    assert guess["mapping"]["id"] == 0 and guess["decimal"] == ","
    result = ok(client.post("/api/import/read", files=file, data={"options": json.dumps({**guess, "kind": "coils"})}))
    assert result["count"] == 1 and result["rows"][0]["thickness_mm"] == 1.5
    assert result["errors"][0]["row"] == 4
    batch = small_batch(client)
    assert patch(client, batch, coils=result["rows"])["coils"][0]["id"] == "A1"
    assert [p.name for p in (tmp_path / "data").iterdir() if "coilmin" not in p.name] == []


def test_bad_uploads(client: TestClient) -> None:
    def send(data: bytes, name: str = "a.xlsx", **form: str) -> object:
        return client.post("/api/import/inspect", files={"file": (name, data)}, data={"kind": "coils", **form})

    answer = send(b"PK\x03\x04 this is no workbook")
    assert answer.status_code == 400 and answer.json()["error"]["code"]
    error(send(b"a,b", kind="prices"), 422, "validation_failed")
    error(send(b"x" * (10 * 1024 * 1024 + 1)), 413, "too_large")
    error(client.post("/api/import/inspect", data={"kind": "coils"}), 422, "validation_failed")
    file = {"file": ("a.csv", b"a,b\n1,2")}
    error(client.post("/api/import/read", files=file, data={"options": "{"}), 422, "validation_failed")
    error(client.post("/api/import/read", files=file, data={"options": '{"kind": "coils"}'}), 400, "bad_options")


def test_too_many_rows_in_a_file(client: TestClient) -> None:
    text = "Coil ID,Grade,Thickness (mm),Width (mm),Weight (kg)\n" + "".join(f"A{i},DC01,1.5,1250,12000\n" for i in range(5001))
    file = {"file": ("coils.csv", text.encode())}
    error(client.post("/api/import/inspect", files=file, data={"kind": "coils"}), 400, "too_many_rows")


def test_templates(client: TestClient) -> None:
    for kind in ("coils", "orders", "actual"):
        answer = client.get(f"/api/templates/{kind}.xlsx?width_unit=in&weight_unit=lb&lang=vi")
        assert answer.status_code == 200 and answer.headers["content-disposition"].startswith("attachment;")
        openpyxl.load_workbook(BytesIO(answer.content))
    error(client.get("/api/templates/prices.xlsx"), 422, "validation_failed")


def names(answer: object) -> tuple[str, str]:
    m = re.fullmatch(r"attachment; filename=\"([ -~]*)\"; filename\*=UTF-8''([!-~]*)", answer.headers["content-disposition"])
    assert m and not set('"\\/') & set(m[1])
    return m[1], unquote(m[2])


def test_every_download_of_a_plan(client: TestClient) -> None:
    batch = small_batch(client, 'Tuần 51/"Đợt 2"\r\n\u202egnp.exe')
    plan = by_hand(client, batch)
    base = f"/api/plans/{plan['id']}"

    def all_files() -> dict[str, bytes]:
        paths = (
            "certificate.json",
            "certificate.html?lang=vi",
            "tickets.pdf?lang=vi&paper=letter",
            "plan.xlsx?lang=xx",
            "plan.csv",
        )
        out = {}
        for path in paths:
            answer = client.get(f"{base}/{path}")
            assert answer.status_code == 200, answer.text
            plain, real = names(answer)
            ending = "." + path.split("?")[0].rpartition(".")[2]
            assert plain.endswith(ending) and real.endswith(ending)
            assert real.startswith("Tuần 51__Đợt 2_") and "\u202e" not in real
            out[path.split("?")[0]] = answer.content
        return out

    files = all_files()
    certificate = json.loads(files["certificate.json"])
    assert certificate["format"] == "coilmin-certificate" and len(certificate["plan"]["runs"]) == 1
    assert files["tickets.pdf"].startswith(b"%PDF")
    assert openpyxl.load_workbook(BytesIO(files["plan.xlsx"])).sheetnames[0]
    assert b"SO-0" in files["plan.csv"]
    assert b"<script" in files["certificate.html"]

    patch(client, batch, name="Tuần 51__Đợt 2_ later", coils=[], orders=[], settings={"currency": "JPY"})
    later = all_files()
    for same in ("certificate.json", "certificate.html", "plan.csv"):  # the others carry the time they were written
        assert later[same] == files[same]
    sheet = openpyxl.load_workbook(BytesIO(later["plan.xlsx"]))
    assert "JPY" not in str([[c.value for c in row] for ws in sheet for row in ws])
    error(client.get(f"{base}/tickets.pdf?paper=a5"), 422, "validation_failed")
    error(client.get("/api/plans/nope/plan.csv"), 404, "plan_not_found")


def test_the_certificate_page_can_be_viewed_in_a_sandbox(client: TestClient) -> None:
    plan = by_hand(client, small_batch(client))
    answer = client.get(f"/api/plans/{plan['id']}/certificate.html?view=1")
    assert answer.headers["content-disposition"] == "inline"
    csp = answer.headers["content-security-policy"]
    assert "sandbox allow-scripts" in csp and "allow-same-origin" not in csp
    assert "default-src 'none'" in csp
    assert "worker-src blob:" in csp  # the page checks itself in a worker
