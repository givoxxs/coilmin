# Coilmin: how the parts fit together

```
browser (web/)  ──HTTP/JSON──>  server/coilmin_server  ──function calls──>  engine/coilmin (compile, quick, advisor)
                                        │  one process per search
                                        └──stdin/stdout JSON lines──>  python -m coilmin.worker
checker/python, checker/js : re-check certificates from docs/CERTIFICATE.md alone, share no code with the engine
```

Everything inside the program is millimetres, kilograms and plain currency (floats). Inches, pounds and tonnes exist only on screen, in imported
files, in exported files and on printed tickets. `settings.width_unit` / `settings.weight_unit` say what the user wants to see.

## 1. Data types

The Python source of truth is `engine/coilmin/domain.py` (pydantic): `Settings`, `Band`, `Substitution`, `CoilRow`, `OrderRow`, `RunRow`, `Constraints`.
JSON uses the same field names. `Issue` objects come from `engine/coilmin/compile.py`:

```jsonc
{"level": "error|warning|info", "scope": "coil|order", "id": "SO-7390", "code": "order_no_gauge", "message": "English text", "params": {"nearest_mm": 3.0}}
```

Issue codes: `coil_too_thick, coil_too_wide{max_mm}, coil_all_edge, coil_all_head, coil_no_order, order_no_grade{grade}, order_no_gauge{nearest_mm},
order_no_finish{finish}, order_too_narrow{min_mm}, order_too_wide{widest_mm}, order_strip_too_heavy{best_kg}, order_all_forbidden,
order_coils_aside, order_short_metal{have_kg, need_kg}`. `order_coils_aside`: the user set aside every coil that would match. Screens translate by
code and format the `_mm` / `_kg` params in the user's units; `message` is the fallback.

`View` is what `engine/coilmin/view.py: plan_view()` returns: `currency, runs[], orders[], problems[], totals{}`. Read that file for the fields.
Three things about `totals`:

* `metal_pct` and `metal_floor_pct` are `null` when a plan uses no metal. The floors are missing when nothing has been proven for this data.
* `breakdown` splits `total_cost` into `trim, remnant, stock_strips, returned, shortage, head_tail, handling, setup`. `head_tail` is the money
  lost on the head and tail that are cut off and scrapped, charged for every run; `head_tail_kg` is the weight taken off the coils for it,
  once per coil, however often the coil runs. Every run has `head_tail_cost` next to
  `handling_cost`. The metal loss (`metal_cost`, `metal_pct`) and its floor do not contain head and tail. They do contain
  `breakdown.shortage`, the charge for orders that get too little, which is not lost metal.
* Plans stored by earlier versions have no `head_tail`, `head_tail_kg` and `head_tail_cost`: there it is part of `handling`.

A certificate has a few keys for people, which checkers ignore: `left_out` is a list of `{"scope": "coil"|"order", "id", "code", "reason"}` with `code` =
`set_aside` (by the user) or an issue code, and `reason` an English sentence; `forbidden_pairs` is the number of coil and order pairs the user forbade
(missing = none). Certificates of earlier versions have no `code`.

## 2. HTTP API (prefix `/api`)

Errors are always `{"error": {"code": "snake_case", "message": "English text", "params": {}}}` with a fitting status: 400, 401, 403 (`cross_origin`), 404, 405
(`method_not_allowed`), 409, 413, 422, 429, 500 (`internal_error`, `batch_damaged`, `advice_failed`) or 503 (`server_stopping`, `not_installed`,
`advice_too_slow`). For 422 from field validation, `params.fields` is a list of `{"path": "coils.3.width_mm", "message": "..."}`, at most 100 of
`params.count`.

Codes: general `bad_request, bad_json, validation_failed{fields, count}, not_found, method_not_allowed, too_large{max_mb}, internal_error,
server_stopping, not_installed`; access
`login_required, wrong_password, too_many_attempts{seconds}, unknown_host{host}, cross_origin`; missing things `batch_not_found, plan_not_found, job_not_found,
line_not_found, sample_missing`; saving `stale_rev{rev}, last_line, bad_runs{fields, run_problems}, bad_lock{problems}, batch_damaged`; searching
`already_running{job}, nothing_to_plan, job_lost, job_failed, advice_too_slow, advice_failed` and in `Job.error` also `server_restarted,
stopped_before_start, batch_deleted, worker_timeout, out_of_memory, worker_crashed`; files `file_too_large{limit_mb}, file_too_large_unpacked, empty_file,
old_excel, password, not_a_table, damaged_file, unsafe_file, no_sheet, no_such_sheet{sheet, sheets}, too_many_columns{limit}, too_many_rows{limit}, too_many_lines{limit},
bad_options`.
Screens translate by code (`error.<code>` in `web/src/i18n`) and fall back to `message`.

| Call | Does |
|---|---|
| `GET /api/health` | `{"ok": true}`; never needs a login |
| `GET /api/session` | `{"auth_required": bool, "signed_in": bool, "version": "1.0.0", "limits": {"upload_mb": 10, "rows": 5000, "max_seconds": 600}}` |
| `POST /api/login {"password"}`, `POST /api/logout` | session cookie (only when `COILMIN_PASSWORD` is set) |
| `GET /api/lines` | `[{"id", "settings": Settings}]`: saved slitting lines; there is always at least one, a new installation has one in mm and kg and one in inches and pounds |
| `POST /api/lines {"settings"}`, `PUT /api/lines/{id} {"settings"}`, `DELETE /api/lines/{id}` | the last line cannot be deleted (409) |
| `POST /api/search {"query", "exclude"?, "offset"?}` | Literal search of batch names, plans, coil and order IDs and customers; capitals and accents make no difference (`an phu` finds `Ống thép An Phú`, and đ counts as d). Returns up to 51 hits `{batch, name, kind, id, label}` per request. Display 50 and use the extra hit to enable the next page. Exclude the locally edited batch by ID. |
| `GET /api/batches` | `[BatchSummary]`, newest change first |
| `POST /api/batches {"name", "line_id"?, "settings"?, "sample"?: "metric"\|"inch", "lang"?}` | new batch; copies the line's settings, or takes `settings` instead; `sample` loads the demo data incl. the plan that was run, with customers and finishes named in `lang` |
| `GET /api/batches/{id}` | `Batch` |
| `PATCH /api/batches/{id} {"rev", name?, settings?, coils?, orders?, constraints?, actual?}` | replaces the given fields as a whole; 409 `stale_rev` if somebody else saved in between; returns `Batch` |
| `POST /api/batches/{id}/duplicate`, `DELETE /api/batches/{id}` | |
| `POST /api/import/inspect` | multipart `file`, `kind`=`coils\|orders\|actual`, optional `sheet` → `Inspection` |
| `POST /api/import/read` | multipart `file`, `options`=JSON `ReadOptions` → `ReadResult`. Nothing is stored; the browser then PATCHes the batch |
| `GET /api/templates/{kind}.xlsx?width_unit=&weight_unit=&lang=` | empty import template with one example row |
| `POST /api/batches/{id}/solve {"seconds", "locked": [RunRow], "start_plan": id\|null, "name"?: "Plan"}` | `{"job": id}`; the plan is called `name` and the next free number; 409 `already_running` if this batch has a running job |
| `GET /api/jobs/{id}` | `Job` |
| `GET /api/jobs/{id}/events` | Server-Sent Events. Each `data:` is one JSON event; replays from the start, then follows live |
| `POST /api/jobs/{id}/stop` | finish now and keep the best plan so far |
| `GET /api/plans/{id}` | `Plan` |
| `PATCH /api/plans/{id} {"name"}`, `DELETE /api/plans/{id}` | |
| `POST /api/batches/{id}/check {"runs": [RunRow], "floor_from": plan_id\|null}` | `Check`: instant price and rule check of a typed-in or edited plan, nothing stored. One at a time per batch; a waiting check is dropped when its client disconnects |
| `POST /api/batches/{id}/plans {"name", "runs", "floor_from"}` | stores an edited plan → `Plan` |
| `POST /api/batches/{id}/advice {"step_mm": 10}` | `[Advice]`, the largest group of orders first (takes a few seconds) |
| `GET /api/plans/{id}/certificate.json` | download |
| `GET /api/plans/{id}/certificate.html?lang=&view=` | one self-contained page that re-checks itself, works from disk without a server. A download; with `view=1` the browser shows it, in a sandbox without access to this server |
| `GET /api/plans/{id}/tickets.pdf?lang=&paper=a4\|letter` | one slit ticket per run |
| `GET /api/plans/{id}/plan.xlsx?lang=`, `GET /api/plans/{id}/plan.csv` | |

```ts
type BatchSummary = { id: string; name: string; created_at: string; updated_at: string; sample: boolean; coils: number; orders: number;
  grades: string[]; running_job: string | null; plans: number;
  // the newest plan that breaks no rule; `feasible: false` if all break some. Never one the checker rejected
  latest: { plan_id: string; feasible: boolean; metal_pct: number | null; metal_floor_pct: number | null; orders_short: number } | null }
type Batch = { id: string; name: string; rev: number; created_at: string; updated_at: string; sample: boolean; settings: Settings;
  coils: CoilRow[]; orders: OrderRow[]; constraints: Constraints; actual: RunRow[]; issues: Issue[]; plans: PlanSummary[]; running_job: string | null }
type PlanSummary = { id: string; name: string; kind: "search" | "edited"; created_at: string; stale: boolean;   // stale: data or rules changed since
  stopped: "time" | "user" | "proven" | "settled" | "stalled" | "broken" | null; seconds: number | null; feasible: boolean;
  verified: boolean | null; totals: View["totals"] }
type Plan = PlanSummary & { batch_id: string; runs: RunRow[]; view: View;
  issues: (Issue & { order?: OrderRow })[];   // `order`: for orders without a usable coil, which are not in the view
  groups: { all: number; settled: number } | null; width_unit: "mm" | "in"; weight_unit: "kg" | "t" | "lb" }
type Check = { feasible: boolean; view: View; run_problems: { run: number; code: string; message: string; params: object }[]; issues: Issue[] }
type Job = { id: string; batch_id: string; state: "queued" | "running" | "done" | "failed"; seconds: number; started_at: string | null;
  plan_id: string | null; error: { code: string; message: string } | null }
type JobEvent =
  | { type: "queued"; position: number }
  | { type: "started"; seconds: number }
  | { type: "progress"; seconds: number; phase: "start" | "floor" | "build" | "improve" | "done"; cost: number | null; floor: number }  // total cost, currency
  | { type: "result"; plan_id: string; stopped: string }
  | { type: "error"; code: string; message: string }
type Advice = { grade: string; thickness_mm: number; orders: number; weight_kg: number;      // open orders of this grade and thickness
  unserved_orders: number; unserved_kg: number;        // those among them for which no coil in stock fits today
  left_out_orders: number; left_out_kg: number;        // not among them: the line cannot make these at any coil width
  stock_widths_mm: number[];                           // empty if this grade or thickness is not in stock at all
  widths: { width_mm: number; loss_pct: number; in_stock: boolean }[]; best: Advice["widths"];
  skipped: number }                                    // widths not worked out because time was short; those in stock come first
```

`verified` is the verdict of the independent checker in `checker/python`, which runs on every plan before it is stored. **`false`: it rejects the plan. Do not
use such a plan,** even if `feasible` is true. `null`: there is no verdict, because the plan breaks rules (`feasible` is false) or has no runs, or because
the checker is not installed, failed, took too long or gave up on a floor that needs too much work (all its problems are `LIMIT`).

`stopped`: `time` = time limit reached, `user` = stopped by hand, `proven` = plan cost equals the floor, `settled` = every independent group was searched to
the end, `stalled` = no improvement for a long time. Preparing thousands of rows counts as search time: when the time is up and there is a plan, the
server asks the search for it.

## 3. Python functions between the server parts

`server/coilmin_server/importer.py`

```python
def inspect(data: bytes, filename: str, kind: str, sheet: str | None = None) -> dict   # Inspection
def read(data: bytes, filename: str, options: dict) -> dict                            # ReadResult
def template(kind: str, width_unit: str, weight_unit: str, lang: str) -> bytes          # .xlsx
class ImportProblem(Exception): code: str; message: str; params: dict                   # unreadable file; becomes a 400
```

```ts
type Inspection = { sheets: string[]; sheet: string | null; header_row: number;            // 1-based row that holds the column names
  columns: { index: number; name: string; samples: string[];
    currency: string | null }[];                   // code named in the column or "$"; it only means something for the price
  rows: number;
  mapping: Record<string, number | null>;          // field -> column index, best guess
  width_unit: "mm" | "in"; thickness_unit: "mm" | "in"; weight_unit: "kg" | "t" | "lb"; price_unit: "kg" | "t" | "lb" | "cwt";
  decimal: "." | ","; date_order: "ymd" | "dmy" | "mdy";
  fields: { name: string; required: boolean }[]; guessed_from: "header" | "samples" | "default";
  // what is not certain and should be checked, with the names of the columns concerned
  doubts: { code: "columns" | "units" | "decimal" | "dates" | "short_ton" | "not_used"; columns: string[] }[] }
type ReadOptions = { kind: "coils" | "orders" | "actual"; sheet: string | null; header_row: number; mapping: Record<string, number | null>;
  width_unit; thickness_unit; weight_unit; price_unit; decimal; date_order }
type ReadResult = { rows: CoilRow[] | OrderRow[] | RunRow[]; count: number; skipped_blank: number;
  skipped_totals: { row: number; text: string }[];     // lines with totals below or between the data
  hidden_rows: number;                                 // imported although a filter hides them in the file
  errors: { row: number; column: string; code: string; message: string; value: string; params: object }[] }   // row = row number in the file
```

`doubts`: `columns` = another column fits as well, or the choice rests on the values alone; `units`, `decimal`, `dates` = the unit, the decimal sign or the
order of day and month is a guess; `short_ton` = weights taken as tonnes that may be short tons (907 kg); `not_used` = columns the planner could use, but not
in the form they have.

`server/coilmin_server/exporter.py`

```python
def plan_xlsx(view: dict, settings: Settings, title: str, lang: str, unserved=()) -> bytes   # sheets: Summary, Runs, Strips, Orders
def plan_csv(view: dict, settings: Settings) -> bytes                           # one line per strip group, UTF-8 with BOM
```

`server/coilmin_server/tickets.py`

```python
def tickets_pdf(view: dict, settings: Settings, title: str, lang: str, paper: str) -> bytes
```

`checker/html/render.py`

```python
def render(certificate: dict, lang: str = "en") -> str    # template.html + coilmin-check.js + data in one self-contained page
```

`checker/python/coilmin_check.py`: standard library only, Python 3.10 or newer, also a command (`python3 coilmin_check.py plan.json`, exit code 0 = valid,
1 = not valid, 2 = unreadable, 3 = nothing wrong found, but too large to finish)

```python
def check(certificate: dict) -> dict
```

`checker/js/coilmin-check.js`: one ES module, usable in browsers and as a command with Node 20 or newer (`node coilmin-check.js plan.json`, same exit codes)

```js
export function check(certificate)   // object from parse(), or from JSON.parse if the raw text does not matter
export function parse(text)          // like JSON.parse, but refuses a key that appears twice and keeps 1.0 apart from 1
export function* checkText(text)     // both in small steps: yields the share that is done (0 to 1), returns the result
```

Both return `{"valid": bool, "problems": [{"code", "where", "message"}], "total": {"cost", "floor"}, "metal": {"cost", "floor"}, "setups": int,
"orders": [{"id", "delivered_lo", "delivered_hi", "short"}]}`. In JavaScript the money values and grams are decimal **strings** (they can exceed 2^53); in Python they are ints.
When only `DATA` problems are reported the other keys are `null`. A `floor` is `null` when it needs more work than the checker allows itself; this is
the problem `LIMIT`. If all problems are `LIMIT`, nothing wrong was found: `valid` is false, but do not call the file wrong. See
[CERTIFICATE.md](CERTIFICATE.md), section 7.

## 4. Settings from the environment

| Variable | Default | Meaning |
|---|---|---|
| `COILMIN_PASSWORD` | empty | one password for everybody; empty means no login |
| `COILMIN_HOSTS` | `localhost,127.0.0.1,[::1]` | names under which the server answers, `*` for any. Protects a server without a password from other web sites |
| `COILMIN_WORKERS` | cores - 1 | cores one search may use |
| `COILMIN_JOBS` | 1 | searches at the same time, the others wait |
| `COILMIN_PROXY` | `127.0.0.1` | only in `compose.yaml`: the address from which a reverse proxy reaches the server, several with commas, also networks such as `172.18.0.0/16`. What the proxy says in `X-Forwarded-For` and `X-Forwarded-Proto` is believed. Passed on as `FORWARDED_ALLOW_IPS`, which uvicorn reads. Do not use `*`: then anybody can invent an address and guess passwords without a limit |
| `COILMIN_BIND` | `127.0.0.1` | only in `compose.yaml`: the address of this computer under which it can be reached, `0.0.0.0` for all |
| `COILMIN_PORT` | 8460 | only in `compose.yaml` |
| `COILMIN_DATA` | `/data` in the image | folder with the SQLite database. For running without Compose: `compose.yaml` does not pass it on |
| `COILMIN_WEB`, `COILMIN_SAMPLES` | next to the server | built web pages, demo data. Also only without Compose |

## 5. Languages

`en` and `vi`. Server-made documents take `lang`; anything else falls back to `en`.
