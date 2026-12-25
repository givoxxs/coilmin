/**
 * Coilmin certificate checker, JavaScript edition.
 * Copyright (c) 2026 Phan Văn Toàn. PolyForm Noncommercial License 1.0.0, see LICENSE.
 * Anybody may run this checker unchanged to check certificates, also in a business; see COMMERCIAL.md.
 *
 * Written from docs/CERTIFICATE.md alone; section numbers in the comments refer to that page. It trusts nothing in the
 * file: the cost of the plan and the floor under every other plan are both recomputed with exact integers.
 *
 *   import { check, parse } from "./coilmin-check.js";   check(parse(text))
 *   node coilmin-check.js plan.json
 *
 * Exit codes: 0 = valid, 1 = not valid, 2 = the file cannot be read, 3 = nothing wrong found, but the file is too large to finish here.
 * Needs Node 20 or newer. Keep package.json next to this file: it tells Node that this is a module.
 *
 * Nothing is imported unless the file is run as a command, so the same text works in Node, in a browser page and in a worker.
 */

const OLDEST_NODE = 20;

const GRID_LIMIT = 20000n; // section 5: finer grids are replaced by a coarse one
const MAX_LISTED_PROBLEMS = 200;
const MAX_DIGITS = 4300; // section 1

// Limits that keep a hostile file from hanging the reader's computer. A floor that needs more is reported as LIMIT, not as wrong.
// Steps are counted, not timed, so the answer for a file does not depend on the computer.
const MAX_CELLS = 2 ** 24; // largest table, 128 MB
const MAX_BIGINT_CELLS = 2 ** 21; // the same for BigInts, which need far more memory each
const MAX_STEPS = 1e11; // table updates for one floor, 5 to 10 minutes
const MAX_REMEMBERED = 2 ** 26; // characters of solved knapsacks that are kept
const BIGINT_STEP = 40; // one BigInt update takes about as long as this many plain ones
const LISTING_STEPS = 100; // what it costs to look at one order of a coil for one range, in the same measure
const FEE_STEPS = 2000; // and to look at one order for the best fee per strip

/**
 * Check one certificate.
 * @param {unknown} certificate result of parse(), or of JSON.parse if it does not matter how the numbers were written
 * @returns {{valid: boolean, problems: {code: string, where: string, message: string}[],
 *   total: {cost: string, floor: string | null} | null, metal: {cost: string, floor: string | null} | null, setups: number | null,
 *   orders: {id: string, delivered_lo: string, delivered_hi: string, short: string}[] | null}}
 *   Money and grams are decimal strings because they can exceed 2^53. After DATA problems everything but `problems` is null.
 *   A floor is null only when recomputing it would exceed the limits above; that is reported as LIMIT. If all problems are LIMIT,
 *   nothing is known to be wrong with the file.
 */
export function check(certificate) {
  const steps = checkInSteps(certificate);
  let step = steps.next();
  while (!step.done) step = steps.next();
  return step.value;
}

/** The same for the text of a file and in small steps: yields the share that is done, from 0 to 1, so that a page can show it. */
export function* checkText(text) {
  let certificate;
  try {
    certificate = parse(text);
  } catch (error) {
    return dataOnly([{ code: "DATA", where: "file", message: `cannot be read: ${error.message}` }]);
  }
  return yield* checkInSteps(certificate);
}

function* checkInSteps(certificate) {
  const log = new ProblemLog();
  checkData(certificate, log);
  if (log.count > 0) return dataOnly(log.list());
  const data = toExact(certificate);
  const runs = readRuns(certificate, data, log);
  const usage = checkCoils(data, runs, log);
  const orders = checkOrders(data, runs, log);

  const metalCost = sum(runs.map((run) => run.metalCost)) + sum(usage.map((use) => use.restCost)) + sum(orders.map((order) => order.cost));
  const setups = countSetups(runs);
  const totalCost = metalCost + sum(runs.map((run) => run.coil.handling)) + BigInt(setups) * data.rules.setupCost;

  const patterns = new Patterns(new WorkMeter());
  const verdicts = {};
  for (const [name, cost] of [["total", totalCost], ["metal", metalCost]]) {
    const claim = certificate.claims[name];
    if (BigInt(claim.cost) !== cost) {
      log.add("COST", `claims.${name}.cost`, `the file claims that the plan costs ${claim.cost} units, but it costs ${cost}`);
    }
    let floor = null;
    try {
      patterns.work.refill();
      floor = yield* proveFloor(data, runs, usage, claim, name === "total", patterns);
    } catch (error) {
      if (!(error instanceof TooLarge)) throw error;
      log.add("LIMIT", `claims.${name}.floor`, "cannot be checked here: the file needs more work than this checker allows");
    }
    if (floor !== null && BigInt(claim.floor) > floor) {
      log.add("FLOOR", `claims.${name}.floor`, `the file claims a floor of ${claim.floor} units, but its prices only prove ${floor}`);
    }
    verdicts[name] = { cost: String(cost), floor: floor === null ? null : String(floor) };
  }
  return {
    valid: log.count === 0,
    problems: log.list(),
    total: verdicts.total,
    metal: verdicts.metal,
    setups,
    orders: orders.map((order) => ({
      id: order.id,
      delivered_lo: String(order.lo),
      delivered_hi: String(order.hi),
      short: String(order.short),
    })),
  };
}

function dataOnly(problems) {
  return { valid: false, problems, total: null, metal: null, setups: null, orders: null };
}

/** Collects problems; a hostile file may contain millions, so only the first ones are kept. */
class ProblemLog {
  #kept = [];
  count = 0;

  add(code, where, message) {
    this.count += 1;
    if (this.#kept.length < MAX_LISTED_PROBLEMS) this.#kept.push({ code, where, message });
  }

  list() {
    const hidden = this.count - this.#kept.length;
    if (hidden === 0) return this.#kept;
    return [...this.#kept, { code: this.#kept.at(-1).code, where: "", message: `${hidden} more problems are not listed` }];
  }
}

// ---------------------------------------------------------------------------------------------------------------------
// Section 2: preconditions on the data

function checkData(file, log) {
  const fail = (where, message) => log.add("DATA", where, message);

  /** Integers only. JSON.parse silently rounds integers beyond 2^53, so anything outside the safe range is refused. */
  const integer = (value, where, min = -Infinity) => {
    if (typeof value !== "number") fail(where, `must be a whole number, found ${describe(value)}`);
    else if (!Number.isSafeInteger(value)) fail(where, "must be a whole number between -(2^53 - 1) and 2^53 - 1");
    else if (value < min) fail(where, `must be at least ${min}, found ${value}`);
    else return true;
    return false;
  };
  const integerOrNull = (value, where, min) => value === null || integer(value, where, min);
  const text = (value, where) => typeof value === "string" || (fail(where, `must be text, found ${describe(value)}`), false);
  const flag = (value, where) => typeof value === "boolean" || (fail(where, `must be true or false, found ${describe(value)}`), false);
  const object = (value, where) => isObject(value) || (fail(where, `must be an object, found ${describe(value)}`), false);
  const list = (value, where, length) => {
    if (!Array.isArray(value)) fail(where, `must be a list, found ${describe(value)}`);
    else if (length !== undefined && value.length !== length) fail(where, `must have ${length} entries, found ${value.length}`);
    else return true;
    return false;
  };
  const ascending = (values, where, min, max) => {
    let previous = -Infinity;
    for (const [i, value] of values.entries()) {
      if (!integer(value, `${where}[${i}]`, min)) return;
      if (value > max) return fail(`${where}[${i}]`, `must be at most ${max}, found ${value}`);
      if (value <= previous) return fail(`${where}[${i}]`, "entries must be strictly ascending");
      previous = value;
    }
  };
  const uniqueIds = (rows, where) => {
    const seen = new Set();
    for (const [i, row] of rows.entries()) {
      if (!isObject(row) || !text(row.id, `${where}[${i}].id`)) continue;
      if (seen.has(row.id)) fail(`${where}[${i}].id`, `the id ${quote(row.id)} is used twice`);
      seen.add(row.id);
    }
  };

  if (!object(file, "file")) return;
  if (file.format !== "coilmin-certificate") return fail("format", "this is not a Coilmin certificate");
  if (file.version !== 1) return fail("version", "this checker only knows version 1");

  // Presentation only, but without them a reader could not say what the numbers mean.
  for (const key of ["title", "created_at", "currency"]) text(file[key], key);
  if (object(file.display, "display")) {
    if (!["mm", "in"].includes(file.display.width)) fail("display.width", 'must be "mm" or "in"');
    if (!["kg", "lb", "t"].includes(file.display.weight)) fail("display.weight", 'must be "kg", "lb" or "t"');
  }

  integer(file.units_per_currency, "units_per_currency", 1);
  if (object(file.rules, "rules")) {
    integerOrNull(file.rules.min_remnant_nm, "rules.min_remnant_nm", 1);
    integer(file.rules.min_remnant_g, "rules.min_remnant_g", 0);
    integer(file.rules.setup_cost, "rules.setup_cost", 0);
    integer(file.rules.max_runs_per_coil, "rules.max_runs_per_coil", 1);
  }

  const haveCoils = list(file.coils, "coils");
  const haveOrders = list(file.orders, "orders");
  if (haveCoils) {
    uniqueIds(file.coils, "coils");
    for (const [i, coil] of file.coils.entries()) checkCoil(coil, `coils[${i}]`);
  }
  if (haveOrders) {
    uniqueIds(file.orders, "orders");
    for (const [i, order] of file.orders.entries()) checkOrder(order, `orders[${i}]`);
  }
  if (haveCoils && haveOrders) {
    if (list(file.eligible, "eligible", file.coils.length)) {
      for (const [i, row] of file.eligible.entries()) {
        if (list(row, `eligible[${i}]`)) ascending(row, `eligible[${i}]`, 0, file.orders.length - 1);
      }
    }
    if (object(file.claims, "claims")) {
      checkClaim(file.claims.total, "claims.total");
      checkClaim(file.claims.metal, "claims.metal");
    }
  }
  if (object(file.plan, "plan") && list(file.plan.runs, "plan.runs")) {
    for (const [i, run] of file.plan.runs.entries()) checkRun(run, `plan.runs[${i}]`);
    if (haveCoils) checkLocked();
  }

  function checkCoil(coil, at) {
    if (!object(coil, at)) return;
    text(coil.tooling, `${at}.tooling`);
    flag(coil.allow_partial, `${at}.allow_partial`);
    flag(coil.locked, `${at}.locked`);
    integer(coil.weight_g, `${at}.weight_g`, 1);
    integer(coil.max_strips, `${at}.max_strips`, 1);
    for (const key of ["handling_cost", "return_rate", "min_run_g", "min_return_g"]) integer(coil[key], `${at}.${key}`, 0);

    const width = integer(coil.width_nm, `${at}.width_nm`, 1);
    const edge = integer(coil.edge_nm, `${at}.edge_nm`, 0);
    if (width && edge && BigInt(coil.edge_nm) * 2n >= BigInt(coil.width_nm)) fail(`${at}.edge_nm`, "the two edges leave no metal");
    const maxEdge = integerOrNull(coil.max_edge_nm, `${at}.max_edge_nm`, 0);
    if (edge && maxEdge && coil.max_edge_nm !== null && coil.max_edge_nm < coil.edge_nm) {
      fail(`${at}.max_edge_nm`, "must not be smaller than edge_nm");
    }
    const cost = integer(coil.cost_rate, `${at}.cost_rate`, 0);
    for (const key of ["scrap_rate", "remnant_rate"]) {
      if (integer(coil[key], `${at}.${key}`, 0) && cost && coil[key] > coil.cost_rate) {
        fail(`${at}.${key}`, "must not be higher than cost_rate");
      }
    }
  }

  function checkOrder(order, at) {
    if (!object(order, at)) return;
    integer(order.width_nm, `${at}.width_nm`, 1);
    integer(order.target_g, `${at}.target_g`, 0);
    integer(order.fill_rate, `${at}.fill_rate`, 0);
    const min = integer(order.min_g, `${at}.min_g`, 0);
    const max = integer(order.max_g, `${at}.max_g`, 1);
    if (min && max && order.min_g > order.max_g) fail(`${at}.min_g`, "must not be higher than max_g");
    const minStrip = integerOrNull(order.min_strip_g, `${at}.min_strip_g`, 1);
    const maxStrip = integerOrNull(order.max_strip_g, `${at}.max_strip_g`, 1);
    if (minStrip && maxStrip && order.min_strip_g !== null && order.max_strip_g !== null && order.min_strip_g > order.max_strip_g) {
      fail(`${at}.min_strip_g`, "must not be higher than max_strip_g");
    }
    if (!list(order.curve, `${at}.curve`)) return;
    if (order.curve.length < 2) return fail(`${at}.curve`, "must have at least two points");
    let previous = -Infinity;
    for (const [i, point] of order.curve.entries()) {
      const spot = `${at}.curve[${i}]`;
      if (!list(point, spot, 2) || !integer(point[0], `${spot}[0]`, 0) || !integer(point[1], `${spot}[1]`, 0)) return;
      if (point[0] <= previous) return fail(`${spot}[0]`, "grams must be strictly ascending");
      previous = point[0];
    }
    if (order.curve[0][0] !== 0) fail(`${at}.curve[0][0]`, "the curve must start at 0 grams");
    if (max && previous !== order.max_g) fail(`${at}.curve`, "the curve must end at max_g");
  }

  function checkClaim(claim, at) {
    if (!object(claim, at)) return;
    integer(claim.cost, `${at}.cost`);
    integer(claim.floor, `${at}.floor`);
    if (list(claim.prices, `${at}.prices`, file.orders.length)) {
      for (const [i, price] of claim.prices.entries()) integer(price, `${at}.prices[${i}]`);
    }
    if (list(claim.levels, `${at}.levels`, file.coils.length)) {
      for (const [i, levels] of claim.levels.entries()) {
        const weight = file.coils[i]?.weight_g;
        if (list(levels, `${at}.levels[${i}]`) && Number.isSafeInteger(weight)) ascending(levels, `${at}.levels[${i}]`, 1, weight - 1);
      }
    }
  }

  /** Only the shape: whether the numbers make a feasible run is a matter for rules R1 to R9. */
  function checkRun(run, at) {
    if (!object(run, at)) return;
    for (const key of ["coil", "consumed_g", "remnant_nm", "segments"]) integer(run[key], `${at}.${key}`);
    if (!list(run.strips, `${at}.strips`)) return;
    for (const [i, strip] of run.strips.entries()) {
      const spot = `${at}.strips[${i}]`;
      if (!list(strip, spot, 2)) continue;
      integer(strip[0], `${spot}[0]`);
      integer(strip[1], `${spot}[1]`);
    }
  }

  /** Section 6: without its runs a locked coil says nothing the floor could speak about. */
  function checkLocked() {
    const used = new Set(file.plan.runs.map((run) => (isObject(run) ? run.coil : undefined)));
    for (const [i, coil] of file.coils.entries()) {
      if (isObject(coil) && coil.locked === true && !used.has(i)) fail(`coils[${i}].locked`, "a locked coil needs at least one run in the plan");
    }
  }
}

function isObject(value) {
  return typeof value === "object" && value !== null && !Array.isArray(value) && !(value instanceof NotWhole);
}

function describe(value) {
  if (value === undefined) return "nothing";
  if (value === null) return "null";
  if (Array.isArray(value)) return "a list";
  if (typeof value === "string") return `the text ${quote(value)}`;
  if (value instanceof NotWhole) return `the number ${value.text.slice(0, 60)}`;
  return typeof value === "object" ? "an object" : String(value);
}

/** Ids come from users and can be of any length. */
function quote(id) {
  return JSON.stringify(id.length > 60 ? `${id.slice(0, 60)}...` : id);
}

/** The checked file as BigInt, so that every formula below is exact without further thought. */
function toExact(file) {
  const big = (value) => (value === null ? null : BigInt(value));
  const orders = file.orders.map((order, index) => ({
    index,
    id: order.id,
    width: big(order.width_nm),
    min: big(order.min_g),
    max: big(order.max_g),
    curve: order.curve.map(([grams, cost]) => [big(grams), big(cost)]),
    fillRate: big(order.fill_rate),
    minStrip: big(order.min_strip_g),
    maxStrip: big(order.max_strip_g),
  }));
  const coils = file.coils.map((coil, index) => ({
    index,
    id: coil.id,
    tooling: coil.tooling,
    width: big(coil.width_nm),
    weight: big(coil.weight_g),
    edge: big(coil.edge_nm),
    maxEdge: big(coil.max_edge_nm),
    maxStrips: big(coil.max_strips),
    scrapLoss: big(coil.cost_rate) - big(coil.scrap_rate), // K
    remnantLoss: big(coil.cost_rate) - big(coil.remnant_rate), // R
    credit: max(0n, big(coil.remnant_rate) - big(coil.scrap_rate)),
    handling: big(coil.handling_cost),
    returnRate: big(coil.return_rate),
    allowPartial: coil.allow_partial,
    minRun: big(coil.min_run_g),
    minReturn: big(coil.min_return_g),
    locked: coil.locked,
    eligible: file.eligible[index].map((o) => orders[o]),
    eligibleIndices: new Set(file.eligible[index]),
  }));
  const rules = {
    minRemnantWidth: big(file.rules.min_remnant_nm),
    minRemnantWeight: big(file.rules.min_remnant_g),
    setupCost: big(file.rules.setup_cost),
    maxRuns: big(file.rules.max_runs_per_coil),
  };
  return { coils, orders, rules };
}

// ---------------------------------------------------------------------------------------------------------------------
// Sections 3 and 4: is the plan feasible, and what does it cost?

/** Checks R1 to R5 and R9. A run that breaks R1, or names an order that does not exist, cannot be priced and is left out. */
function readRuns(file, data, log) {
  const runs = [];
  for (const [i, raw] of file.plan.runs.entries()) {
    const where = `plan.runs[${i}]`;
    const coil = data.coils[raw.coil];
    const name = `run ${i + 1} on coil ${coil ? quote(coil.id) : raw.coil}`;
    const broken = (code, message) => log.add(code, where, `${name}: ${message}`);

    const faults = [];
    if (!coil) faults.push("there is no such coil");
    if (raw.strips.length === 0) faults.push("no strips");
    if (raw.consumed_g < 1) faults.push("consumes no metal");
    if (raw.segments < 1) faults.push("needs at least one segment");
    if (raw.strips.some(([, count]) => count < 1)) faults.push("a strip count is below 1");
    if (raw.strips.some(([o], k) => k > 0 && o <= raw.strips[k - 1][0])) faults.push("orders are not strictly ascending");
    for (const fault of faults) broken("R1", fault);
    if (faults.length > 0) continue;

    const strangers = raw.strips.map(([o]) => o).filter((o) => !coil.eligibleIndices.has(o));
    for (const o of strangers) broken("R2", `order ${data.orders[o] ? quote(data.orders[o].id) : o} may not be cut from this coil`);
    if (strangers.some((o) => !data.orders[o])) continue;

    const strips = raw.strips.map(([o, count]) => ({ order: data.orders[o], count: BigInt(count) }));
    const run = { coil, strips, consumed: BigInt(raw.consumed_g), remnant: BigInt(raw.remnant_nm), segments: BigInt(raw.segments) };
    const used = sum(strips.map(({ order, count }) => count * order.width));
    const count = sum(strips.map((strip) => strip.count));
    const trim = coil.width - used - run.remnant;

    const uncut = count === 1n && run.remnant === 0n && strips[0].order.width === coil.width;
    if (!uncut && trim < 2n * coil.edge) broken("R3", `${trim} nm are left for the two edges, ${2n * coil.edge} nm are needed`);

    const places = count + (run.remnant > 0n ? 1n : 0n) + (coil.maxEdge !== null && trim > 2n * coil.maxEdge ? 1n : 0n);
    if (places > coil.maxStrips) broken("R4", `${places} strips must be wound, the limit is ${coil.maxStrips}`);

    if (run.remnant !== 0n) {
      const { minRemnantWidth, minRemnantWeight } = data.rules;
      if (minRemnantWidth === null) broken("R5", "side remnants are not allowed");
      else if (run.remnant < minRemnantWidth) broken("R5", `a remnant of ${run.remnant} nm is narrower than ${minRemnantWidth} nm`);
      else if (run.consumed * run.remnant < minRemnantWeight * coil.width * run.segments) {
        broken("R5", `the remnant is lighter than ${minRemnantWeight} g`);
      }
    }
    // One finished strip weighs consumed * width / (coil width * segments); compared without dividing.
    for (const { order } of strips) {
      const weight = run.consumed * order.width;
      const share = coil.width * run.segments;
      if (order.maxStrip !== null && weight > order.maxStrip * share) {
        broken("R9", `a strip for order ${quote(order.id)} is heavier than ${order.maxStrip} g`);
      }
      if (order.minStrip !== null && weight < order.minStrip * share) {
        broken("R9", `a strip for order ${quote(order.id)} is lighter than ${order.minStrip} g`);
      }
    }

    const fill = sum(strips.map((strip) => strip.count * strip.order.width * strip.order.fillRate));
    run.loss = trim * coil.scrapLoss + run.remnant * coil.remnantLoss + fill;
    run.metalCost = ceilDiv(run.consumed * run.loss, 1000n * coil.width);
    run.setup = setupKey(run);
    runs.push(run);
  }
  return runs;
}

/** Orders of the same width are interchangeable, so a setup is known by its widths. */
function setupKey(run) {
  const counts = new Map();
  for (const { order, count } of run.strips) counts.set(order.width, (counts.get(order.width) ?? 0n) + count);
  const widths = [...counts].sort(([a], [b]) => compare(a, b)).map(([width, count]) => `${width}x${count}`);
  return JSON.stringify([run.coil.tooling, String(run.remnant), ...widths]);
}

function countSetups(runs) {
  return new Set(runs.map((run) => run.setup)).size;
}

/** Rules R6 and R7, and what it costs to rewind the unused rest. */
function checkCoils(data, runs, log) {
  const usage = data.coils.map(() => ({ runs: [], restCost: 0n }));
  for (const run of runs) usage[run.coil.index].runs.push(run);
  for (const coil of data.coils) {
    const use = usage[coil.index];
    if (use.runs.length === 0) continue;
    const broken = (code, message) => log.add(code, `coils[${coil.index}]`, `coil ${quote(coil.id)}: ${message}`);
    const rest = coil.weight - sum(use.runs.map((run) => run.consumed));
    if (BigInt(use.runs.length) > data.rules.maxRuns) broken("R6", `${use.runs.length} runs, the limit is ${data.rules.maxRuns}`);
    if (rest < 0n) broken("R6", `the runs consume ${-rest} g more than the coil weighs`);
    if (rest > 0n) {
      if (!coil.allowPartial) broken("R7", `${rest} g are left over, but this coil must be used up`);
      if (rest < coil.minReturn) broken("R7", `the rest of ${rest} g is lighter than ${coil.minReturn} g`);
      if (use.runs.some((run) => run.consumed < coil.minRun)) broken("R7", `a run is lighter than ${coil.minRun} g`);
      use.restCost = ceilDiv(rest * coil.returnRate, 1000n);
    }
  }
  return usage;
}

/** Rule R8, and the cost of what every order receives. */
function checkOrders(data, runs, log) {
  const delivered = data.orders.map(() => ({ lo: 0n, hi: 0n }));
  for (const { coil, consumed, strips } of runs) {
    for (const { order, count } of strips) {
      const grams = consumed * count * order.width;
      delivered[order.index].lo += floorDiv(grams, coil.width);
      delivered[order.index].hi += ceilDiv(grams, coil.width);
    }
  }
  return data.orders.map((order) => {
    const { lo, hi } = delivered[order.index];
    if (hi > order.max) log.add("R8", `orders[${order.index}]`, `order ${quote(order.id)}: ${hi} g delivered, the limit is ${order.max} g`);
    // An overfull order still gets a price, so that the reader sees a cost next to the broken rule.
    const from = min(lo, order.max);
    const to = min(hi, order.max);
    let cost = max(curveCost(order.curve, from), curveCost(order.curve, to));
    for (const [grams, value] of order.curve) if (from < grams && grams < to) cost = max(cost, value);
    return { id: order.id, lo, hi, cost, short: max(0n, order.min - lo) };
  });
}

function curveCost(curve, grams) {
  const next = curve.findIndex(([g]) => g >= grams);
  const [g1, c1] = curve[next];
  if (g1 === grams) return c1;
  const [g0, c0] = curve[next - 1];
  return c0 + ceilDiv((c1 - c0) * (grams - g0), g1 - g0);
}

// ---------------------------------------------------------------------------------------------------------------------
// Sections 5 and 6: the floor

/** The floor that the prices of `claim` prove; throws TooLarge at the limits. Yields the share of the work for both floors that is done. */
function* proveFloor(data, runs, usage, claim, isTotal, patterns) {
  const prices = claim.prices.map(BigInt);
  const groups = new Map(); // by tooling
  for (const coil of data.coils) {
    if (!groups.has(coil.tooling)) groups.set(coil.tooling, { terms: 0n, locked: false, lockedRuns: [] });
    const group = groups.get(coil.tooling);
    if (coil.locked) {
      group.locked = true;
      group.lockedRuns = group.lockedRuns.concat(usage[coil.index].runs);
      group.terms += lockedTerm(coil, usage[coil.index], prices, isTotal);
    } else {
      group.terms += freeTerm(coil, prices, claim.levels[coil.index], isTotal, data.rules, patterns);
    }
    yield ((isTotal ? 0 : 1) + (coil.index + 1) / data.coils.length) / 2;
  }
  let floor = sum(data.orders.map((order) => cheapestPoint(order, prices[order.index])));
  for (const { terms, lockedRuns, locked } of groups.values()) {
    if (!isTotal) floor += terms;
    else if (locked) floor += data.rules.setupCost * BigInt(countSetups(lockedRuns)) + terms;
    else floor += min(0n, data.rules.setupCost + terms);
  }
  return max(0n, floor);
}

/** Order part: the smallest value over the curve points. */
function cheapestPoint(order, price) {
  return order.curve.map(([grams, cost]) => cost + floorDiv(price * grams, 1000n)).reduce(min);
}

/** Section 6: the runs of a locked coil are given, so their share is exact. */
function lockedTerm(coil, use, prices, isTotal) {
  let term = use.restCost;
  for (const run of use.runs) {
    const paid = sum(run.strips.map(({ order, count }) => count * order.width * prices[order.index]));
    term += (isTotal ? coil.handling : 0n) + floorDiv(run.consumed * (run.loss - paid), 1000n * coil.width);
  }
  return term;
}

/** Section 5: the least a coil can contribute, whatever is cut from it. */
function freeTerm(coil, prices, levels, isTotal, rules, patterns) {
  if (coil.eligible.length === 0) return 0n;
  const severalRuns = rules.maxRuns > 1n;
  const priced = new PricedCoil(coil, prices, rules, severalRuns);

  /** value(low, top) for B(low, top) = best. It falls when `best` grows. */
  const value = (top, best) => {
    const metal = top * (coil.width * coil.scrapLoss - priced.grid * best);
    const rest = severalRuns ? 0n : (coil.weight - top) * coil.returnRate * coil.width;
    return (isTotal ? coil.handling : 0n) + floorDiv(metal + rest, 1000n * coil.width);
  };

  // Only the smallest value counts. An upper bound on B is cheap and shows how small the value of a range can be at most, so the
  // ranges are solved in that order, until none of the others can be smaller than what was found.
  const listing = coil.eligible.length * LISTING_STEPS;
  const waiting = consumptionRanges(coil, levels, severalRuns).map(([low, top]) => {
    patterns.work.spend(listing);
    const { knapsack, uncut } = priced.range(low, top);
    return { low, top, least: value(top, max(uncut, ceilDiv(BigInt(bounds(knapsack).most), knapsack.scale))) };
  });
  waiting.sort((a, b) => compare(a.least, b.least));
  let term = 0n;
  for (const { low, top, least } of waiting) {
    if (least >= term) break;
    patterns.work.spend(listing);
    const { knapsack, uncut } = priced.range(low, top); // not kept from above, a file may list millions of levels
    term = min(term, value(top, max(uncut, patterns.best(knapsack))));
  }
  return term;
}

/** [low, top] for every way to run the coil: all of it, or a part that leaves a rest which R7 allows. */
function consumptionRanges(coil, levels, severalRuns) {
  const ranges = [[coil.weight, coil.weight]];
  const first = max(1n, coil.minRun);
  const last = coil.weight - max(1n, coil.minReturn);
  if (!coil.allowPartial || severalRuns || first > last) return ranges;
  let low = first;
  for (const level of levels.map(BigInt)) {
    if (level < first || level >= last) continue;
    ranges.push([low, level]);
    low = level + 1n;
  }
  ranges.push([low, last]);
  return ranges;
}

/**
 * Two kinds of numbers for the tables. Doubles are exact up to 2^53, which is enough for real files; BigInts are the slow way out.
 * `never` stays below every sum of gains: a gain is below 2^163 and a pattern has fewer than 2^53 strips.
 *
 * raise() adds one block of strips to a row of the table: every entry becomes the larger of itself and the entry `back` places before
 * it plus `gain`; downwards, so that no entry takes the gain twice. It returns the larger of `best` and the largest new entry with its
 * extra. The loop is there twice, because engines make it several times faster if it only ever meets one kind of number.
 */
const DOUBLES = {
  never: -Infinity,
  from: Number,
  quotient: (a, b) => Math.floor(a / b),
  array: (length) => new Float64Array(length),
  raise(values, extra, row, units, back, gain, best) {
    for (let s = extra.length - 1; s >= units; s--) {
      const value = values[row + s - back] + gain;
      if (value > values[row + s]) {
        values[row + s] = value;
        if (value + extra[s] > best) best = value + extra[s];
      }
    }
    return best;
  },
};
const BIGINTS = {
  never: -(1n << 256n),
  from: BigInt,
  quotient: (a, b) => a / b,
  array: (length) => Array.from({ length }),
  raise(values, extra, row, units, back, gain, best) {
    for (let s = extra.length - 1; s >= units; s--) {
      const value = values[row + s - back] + gain;
      if (value > values[row + s]) {
        values[row + s] = value;
        if (value + extra[s] > best) best = value + extra[s];
      }
    }
    return best;
  },
};

/**
 * A coil under the prices of one claim, in the names of section 5. range() turns B(low, top) into a knapsack:
 *
 *   items      {units, gain, copies}, most gain per unit of width first; at most `copies` strips of each may be taken
 *   size       m, the units that fit between the edges
 *   maxStrips  the most strips
 *   fullFrom   the least units a pattern of maxStrips strips needs (R4)
 *   bonusTo    the most units that leave a remnant wide and heavy enough, -1 if none do
 *   bonus      bonus(s, N) = bonus - credit * s for s <= bonusTo, because g*s*credit/g is whole
 *
 * All gains are multiplied by `scale`, which is more than any pattern has strips, and every strip costs 1. So of all patterns with
 * the same gain the one with the fewest strips is the best, and its value tells both: gain * scale - strips.
 *
 * Strips with a gain of zero or less are left out. Taking one out of a pattern never lowers the sum, only widens the possible remnant,
 * and leaves fewer than max_strips strips, for which the side condition does not apply.
 */
class PricedCoil {
  constructor(coil, prices, rules, unlimited) {
    this.coil = coil;
    this.rules = rules;
    this.unlimited = unlimited;
    this.usable = coil.width - 2n * coil.edge; // cap
    this.grid = coil.eligible.map((order) => order.width).reduce(gcd);
    if (this.usable / this.grid > GRID_LIMIT) this.grid = ceilDiv(this.usable, GRID_LIMIT);
    this.size = Number(this.usable / this.grid); // m, at most 20000
    this.maxStrips = Number(coil.maxStrips);

    this.fullFrom = 0;
    if (coil.maxEdge !== null) {
      const spill = coil.eligible.map((order) => order.width % this.grid).reduce(max);
      const need = coil.width - 2n * coil.maxEdge - coil.maxStrips * spill;
      if (need > 0n) this.fullFrom = Number(ceilDiv(need, this.grid));
    }

    const strips = coil.eligible
      .map((order) => ({ order, gain: ceilDiv(order.width * (coil.scrapLoss + prices[order.index] - order.fillRate), this.grid) }))
      .filter(({ gain }) => gain > 0n);
    this.uncut = strips.filter(({ order }) => order.width === coil.width);
    this.strips = strips
      .map(({ order, gain }) => ({ order, gain, units: Number(order.width / this.grid) }))
      .filter(({ units }) => units <= this.size);
    for (const strip of this.strips) {
      strip.worth = Number(strip.gain) / strip.units; // Infinity for a strip that takes no width on the coarse grid
      strip.fit = strip.units > 0 ? Math.min(this.maxStrips, Math.floor(this.size / strip.units)) : this.maxStrips;
    }
    this.strips.sort((a, b) => compare(b.worth, a.worth) || compare(b.gain, a.gain));

    const flat = this.strips.filter(({ units }) => units === 0).reduce((total, { fit }) => total + BigInt(fit), 0n);
    const narrowest = this.strips.reduce((least, { units }) => (units > 0 ? Math.min(least, units) : least), Infinity);
    this.scale = flat + BigInt(Math.floor(this.size / narrowest)) + 1n;
    for (const strip of this.strips) strip.gain = strip.gain * this.scale - 1n;
    const bonus = ceilDiv(this.usable * coil.credit, this.grid) * this.scale;

    // No pattern earns more than the best use of every unit of width, plus all the strips that take none.
    const most = this.strips.reduce((total, { units, gain, fit }) => (units > 0 ? total : total + Number(gain) * fit), 0);
    const worth = this.strips.find(({ units }) => units > 0)?.worth ?? 0;
    this.numbers = this.size * worth * Number(this.scale) + most + Number(bonus) < 2 ** 51 ? DOUBLES : BIGINTS;
    this.bonus = this.numbers.from(bonus);
    this.credit = this.numbers.from(coil.credit * this.scale);
    for (const strip of this.strips) strip.gain = this.numbers.from(strip.gain);
  }

  range(low, top) {
    // Strips of equal size are interchangeable, so no more of them are kept than fit, the most valuable first.
    const room = new Map();
    const items = [];
    for (const { order, units, gain, fit } of this.strips) {
      const left = room.get(units) ?? fit;
      const copies = Math.min(left, this.limit(order, low));
      if (copies === 0) continue;
      room.set(units, left - copies);
      items.push({ units, gain, copies });
    }
    const { size, maxStrips, fullFrom, bonus, credit, scale, numbers } = this;
    const uncut = this.uncut.filter(({ order }) => this.limit(order, low) >= 1).map(({ gain }) => gain).reduce(max, 0n);
    return { knapsack: { items, size, maxStrips, fullFrom, bonusTo: this.bonusTo(top), bonus, credit, scale, numbers }, uncut };
  }

  /** limit_o(low): more strips of this order would break R8. */
  limit(order, low) {
    return this.unlimited ? Infinity : Number((order.max * this.coil.width) / (low * order.width));
  }

  bonusTo(top) {
    const { minRemnantWidth, minRemnantWeight } = this.rules;
    if (minRemnantWidth === null || this.coil.credit === 0n) return -1;
    const need = max(minRemnantWidth, ceilDiv(minRemnantWeight * this.coil.width, top));
    return need > this.usable ? -1 : Number((this.usable - need) / this.grid);
  }
}

/**
 * An upper bound for a knapsack: no pattern earns more than `most`, and none that contains an item more than most - loss for every copy.
 *
 * Every unit of width costs a rent r and every strip a fee f, both at least zero. A pattern of s units and N strips earns
 *   sum(n * gain) = r*s + f*N + sum(n * (gain - f - r*units)) <= r*size + f*maxStrips + sum(copies * max(0, gain - f - r*units)),
 * and a strip with gain < f + r*units lowers this by the difference, its loss. If r >= credit, a remnant earns no more than the rent
 * of the width it takes, apart from the rounding in `bonus`. This is true for any r and f, so they only have to be good, not exact.
 */
function bounds({ items, size, maxStrips, bonusTo, bonus, credit, numbers }, fee = numbers.from(0)) {
  const { from, quotient } = numbers;
  const zero = from(0);
  let rent = zero;
  let room = size;
  for (const { units, gain, copies } of fee === zero ? items : byWorth(items, fee)) {
    room -= units * copies;
    if (room < 0) {
      rent = quotient(gain - fee, from(units));
      break;
    }
  }
  let most = fee === zero ? zero : fee * from(maxStrips);
  if (bonusTo >= 0) {
    rent = max(rent, credit);
    most += bonus - credit * from(size);
  }
  most += rent * from(size);
  const losses = items.map((item) => {
    const loss = rent * from(item.units) + fee - item.gain;
    if (loss >= zero) return { item, loss };
    most -= loss * from(item.copies);
    return { item, loss: zero };
  });
  // Doubles are no longer exact up there, and then there is simply no bound.
  if (numbers === DOUBLES && most > Number.MAX_SAFE_INTEGER) most = Infinity;
  return { most, losses: losses.sort((a, b) => compare(a.loss, b.loss)) };
}

/** The items worth more than the fee, best use of the width first. */
function byWorth(items, fee) {
  const left = items.filter(({ gain }) => gain > fee).map((item) => ({ ...item, worth: Number(item.gain - fee) / item.units }));
  return left.sort((a, b) => compare(b.worth, a.worth));
}

/** Solves knapsacks and keeps the answers, because many coils of a stock are alike. */
class Patterns {
  #known = new Map();
  #knownSize = 0;

  constructor(work) {
    this.work = work;
  }

  best(knapsack) {
    const { items, size, maxStrips, fullFrom, bonusTo, bonus, credit, scale } = knapsack;
    const key = [size, maxStrips, fullFrom, bonusTo, bonus, credit, scale, ...items.flatMap(({ units, gain, copies }) => [units, gain, copies])].join();
    let best = this.#known.get(key);
    if (best === undefined) {
      best = ceilDiv(BigInt(this.#solve(knapsack)), scale);
      this.#knownSize += key.length;
      if (this.#knownSize > MAX_REMEMBERED) {
        this.#known.clear();
        this.#knownSize = key.length;
      }
      this.#known.set(key, best);
    }
    return best;
  }

  /**
   * First without any condition on the number of strips. That can only make the best value larger, so if the pattern that reaches it
   * respects the conditions, it is the true best one. Otherwise the strips have to be counted.
   */
  #solve(knapsack) {
    const { items, maxStrips } = knapsack;
    const table = new Table(knapsack, 1, this.work);
    table.fill(items, bounds(knapsack));
    if (table.bestIsAllowed()) return table.best;
    this.work.spend(items.length * FEE_STEPS);
    const rows = 1 + Math.min(maxStrips, items.reduce((total, { copies }) => total + copies, 0));
    const counted = new Table(knapsack, rows, this.work);
    counted.fill(items, bounds(knapsack, stripFee(knapsack)), table.best);
    return counted.best;
  }
}

/** The smallest fee per strip at which filling the width by worth takes no more than maxStrips strips. */
function stripFee({ items, size, maxStrips, bonusTo, credit, numbers }) {
  const { from, quotient } = numbers;
  const tooMany = (fee) => {
    let strips = 0;
    let room = size;
    for (const { units, gain, copies } of byWorth(items, fee)) {
      if (room < units || (bonusTo >= 0 && gain - fee < credit * from(units))) break;
      const taken = units > 0 ? Math.min(copies, Math.floor(room / units)) : copies;
      strips += taken;
      room -= taken * units;
    }
    return strips > maxStrips;
  };
  let low = from(0);
  let high = items.map(({ gain }) => gain).reduce(max);
  while (low < high) {
    const middle = quotient(low + high, from(2));
    if (tooMany(middle)) low = middle + from(1);
    else high = middle;
  }
  return low;
}

/**
 * The dynamic program. values[n * columns + s] is the largest gain of exactly n strips that are together s units wide. With a single
 * row the strips are not counted, and it holds the largest gain of any number of them.
 */
class Table {
  constructor(knapsack, rows, work) {
    const { size, fullFrom, bonusTo, bonus, credit, numbers } = knapsack;
    this.knapsack = knapsack;
    this.work = work;
    this.columns = size + 1;
    this.rows = rows;
    this.filled = 0; // no pattern has more strips than this yet
    work.reserve(rows * this.columns, numbers);
    this.values = numbers.array(rows * this.columns).fill(numbers.never);
    this.values[0] = numbers.from(0);
    // What the width that is left adds to a pattern of s units: a remnant, or with maxStrips strips only the question of R4.
    this.extra = numbers.array(this.columns).fill(numbers.from(0));
    for (let s = 0; s <= bonusTo; s++) this.extra[s] = bonus - credit * numbers.from(s);
    this.extraWhenFull = numbers.array(this.columns).fill(numbers.from(0));
    this.extraWhenFull.fill(numbers.never, 0, Math.min(fullFrom, this.columns));
    this.best = this.extra[0]; // of all patterns in the table; the first one is empty
  }

  /** Adds the items, smallest loss first, until no pattern with one of the others can beat the best one, or it reaches `limit`. */
  fill(items, { most, losses }, limit = Infinity) {
    const { quotient, from } = this.knapsack.numbers;
    for (const { item, loss } of losses) {
      if (this.best >= limit || most - loss <= this.best) break;
      // Every copy costs the loss, so a better pattern has only so many of them.
      this.#add(item, loss > 0 ? Math.min(item.copies, Number(quotient(most - this.best - from(1), loss))) : item.copies);
    }
  }

  /** In blocks of 1, 2, 4, ... strips, so that every number of copies is possible. */
  #add({ units, gain }, copies) {
    const { values, columns, rows } = this;
    const { maxStrips, numbers } = this.knapsack;
    for (let block = 1; copies > 0; block *= 2) {
      const count = Math.min(block, copies);
      copies -= count;
      const up = rows > 1 ? count : 0;
      this.filled = Math.min(rows - 1, this.filled + up);
      this.work.spend((this.filled - up + 1) * columns, numbers);
      const back = up * columns + count * units;
      for (let n = this.filled; n >= up; n--) {
        const extra = rows > 1 && n === maxStrips ? this.extraWhenFull : this.extra;
        this.best = numbers.raise(values, extra, n * columns, count * units, back, numbers.from(count) * gain, this.best);
      }
    }
  }

  /** Without counting: does the pattern that reaches the best value respect the conditions on the number of strips? */
  bestIsAllowed() {
    const { scale, maxStrips } = this.knapsack;
    const strips = ceilDiv(BigInt(this.best), scale) * scale - BigInt(this.best);
    if (strips === BigInt(maxStrips)) return this.values.some((value, s) => value + this.extraWhenFull[s] === this.best);
    return strips < maxStrips;
  }
}

/** Section 7: the file needs more work than the limits at the top allow. */
class TooLarge extends Error {}

class WorkMeter {
  #left = MAX_STEPS;

  /** Every floor has the same allowance, so that one of them may be finished even if the other is not. */
  refill() {
    this.#left = MAX_STEPS;
  }

  spend(steps, numbers = DOUBLES) {
    this.#left -= numbers === BIGINTS ? steps * BIGINT_STEP : steps;
    if (this.#left < 0) throw new TooLarge();
  }

  reserve(cells, numbers) {
    if (cells > (numbers === BIGINTS ? MAX_BIGINT_CELLS : MAX_CELLS)) throw new TooLarge();
  }
}

// ---------------------------------------------------------------------------------------------------------------------
// Exact helpers. BigInt division truncates toward zero; the divisors here are always positive.

function floorDiv(a, b) {
  return a >= 0n ? a / b : -((-a + b - 1n) / b);
}

function ceilDiv(a, b) {
  return -floorDiv(-a, b);
}

function gcd(a, b) {
  while (b > 0n) [a, b] = [b, a % b];
  return a;
}

function min(a, b) {
  return b < a ? b : a;
}

function max(a, b) {
  return b > a ? b : a;
}

function compare(a, b) {
  return a < b ? -1 : a > b ? 1 : 0;
}

function sum(values) {
  return values.reduce((total, value) => total + value, 0n);
}

// ---------------------------------------------------------------------------------------------------------------------
// Section 1: the text

/** A number written with a point or an exponent. It is no whole number for this format, whatever its value. */
class NotWhole {
  constructor(text) {
    this.text = text;
  }
}

/**
 * The value of a JSON text. Two things that JSON.parse hides are kept visible: a key that appears twice in one object is an error,
 * because another reader might take the other value, and numbers such as 1.0 or 1e3 become a NotWhole, which check() refuses.
 */
export function parse(text) {
  JSON.parse(text); // complains about everything that is not JSON, so the scan below can take the grammar for granted
  const root = [];
  const around = [{ value: root }]; // the lists and objects that are open at this place; in an object `key` waits for its value
  const put = (value) => {
    const holder = around.at(-1);
    if (Array.isArray(holder.value)) return holder.value.push(value);
    // Not by assignment, which would treat the key "__proto__" in a special way.
    Object.defineProperty(holder.value, holder.key, { value, configurable: true, enumerable: true, writable: true });
    holder.key = undefined;
  };
  const tokens = /["[\]{}]|true|false|null|-?\d[-+.\deE]*/g;
  for (let token = tokens.exec(text); token; token = tokens.exec(text)) {
    const word = token[0];
    if (word === '"') {
      let end = tokens.lastIndex;
      while (text[end] !== '"') end += text[end] === "\\" ? 2 : 1;
      tokens.lastIndex = end + 1;
      const string = JSON.parse(text.slice(token.index, end + 1));
      const holder = around.at(-1);
      if (Array.isArray(holder.value) || holder.key !== undefined) put(string);
      else if (Object.hasOwn(holder.value, string)) throw new SyntaxError(`the key ${quote(string)} appears twice in one object`);
      else holder.key = string;
    } else if (word === "{" || word === "[") {
      const value = word === "{" ? {} : [];
      put(value);
      around.push({ value });
    } else if (word === "}" || word === "]") around.pop();
    else if (word === "true" || word === "false") put(word === "true");
    else if (word === "null") put(null);
    else if (/[.eE]/.test(word)) put(new NotWhole(word));
    else if (word.length > MAX_DIGITS) throw new SyntaxError(`a number with ${word.length} digits`);
    else put(Number(word));
  }
  return root[0];
}

// ---------------------------------------------------------------------------------------------------------------------
// Command line

/** Exit code of `node coilmin-check.js path`. */
function main(path, readFile) {
  let certificate;
  try {
    if (path === undefined) throw new Error("usage: node coilmin-check.js plan.json");
    certificate = parse(new TextDecoder("utf-8", { fatal: true }).decode(readFile(path)));
  } catch (error) {
    console.error(printable(`Cannot read the certificate: ${error.message}`));
    return 2;
  }
  const result = check(certificate);
  const unfinished = !result.valid && result.problems.every(({ code }) => code === "LIMIT");
  console.log(result.valid ? "VALID" : unfinished ? "NOT FINISHED" : "NOT VALID");
  if (unfinished) {
    console.log("Nothing wrong was found, but the file is too large for this checker to recompute every floor.");
    console.log("The Python checker allows itself more work: python3 checker/python/coilmin_check.py plan.json");
  }
  if (result.total) summarize(certificate, result);
  for (const { code, where, message } of result.problems) console.log(printable(`${code} ${where}: ${message}`));
  return result.valid ? 0 : unfinished ? 3 : 1;
}

function summarize(certificate, result) {
  const scale = BigInt(certificate.units_per_currency);
  const money = (units) => `${toDecimal(BigInt(units), scale)} ${printable(certificate.currency)}`.trim();
  for (const [name, key] of [["total cost", "total"], ["metal loss", "metal"]]) {
    const { cost, floor } = result[key];
    const below = floor === null ? "the floor was not recomputed" : `no plan under the rules in this file can be below ${money(floor)}`;
    console.log(`${name}: this plan ${money(cost)}, ${below}`);
  }
  const locked = certificate.coils.filter((coil) => coil.locked).length;
  if (locked > 0) {
    console.log(`${locked} of ${certificate.coils.length} coils are locked: the floor only covers plans that contain exactly their runs`);
  }
  const short = result.orders.filter((order) => order.short !== "0").length;
  console.log(`setups: ${result.setups}, orders short: ${short} of ${result.orders.length}`);
}

/** Exact decimal text of units / scale, as long as scale is a power of ten; otherwise cut after 6 digits. */
function toDecimal(units, scale) {
  if (units < 0n) return `-${toDecimal(-units, scale)}`;
  const digits = String((units * 1000000n) / scale).padStart(7, "0");
  return `${digits.slice(0, -6)}.${digits.slice(-6)}`.replace(/\.?0+$/, "");
}

/** Text from the file must not be able to steer the reader's terminal. */
function printable(text) {
  return text.replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu, "?");
}

/** Runs main() if Node was started with this file. import.meta.main would tell, but only since Node 22.18 and 24.2. */
async function runAsCommand([, script, path]) {
  const { readFileSync, realpathSync } = await import("node:fs");
  const { fileURLToPath } = await import("node:url");
  try {
    if (realpathSync(script) !== realpathSync(fileURLToPath(import.meta.url))) return;
  } catch {
    return; // the first argument is not a file, so it is not this one: node -e "..." something
  }
  if (Number(process.versions.node.split(".")[0]) < OLDEST_NODE) {
    console.error(`This checker needs Node ${OLDEST_NODE} or newer, this is Node ${process.versions.node}.`);
    process.exitCode = 2;
  } else process.exitCode = main(path, readFileSync);
}

if (globalThis.process?.versions?.node && process.argv[1]) {
  runAsCommand(process.argv).catch((error) => {
    console.error("The checker itself failed:", error);
    process.exitCode = 2;
  });
}
