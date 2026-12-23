# Coilmin certificate: format and checking rules (version 1)

This document is the only contract between the planner and the checkers. A checker must be
writable from this page alone, without reading any planner code. Two independent
implementations (Python and JavaScript) must return the same verdict and the same integers for the same file.

A certificate makes two kinds of statement about one slitting plan:

1. **The plan is feasible** under the rules written in the file, and costs exactly `C`.
2. **No plan under those rules can cost less than `F`** (the *floor*).

`C - F` is the most money anyone could still save. The solver is never trusted: both numbers are
recomputed from the file.

What it does **not** prove: that the input data is true, or that a rule nobody typed in is respected.

## 1. Conventions

* The file is UTF-8 JSON, with or without a byte order mark. Two things that some JSON readers let pass make it **unreadable** (section 7), because
  another reader could see a different file: a key that appears twice in one object, and a number of more than 4,300 characters.
  A checker may also refuse to read files above 64 MiB, or with lists and objects nested more than 100 deep.
* Every number that takes part in checking is an **integer** from -(2^53 - 1) to 2^53 - 1, written without a point and without an
  exponent, so that every JSON reader sees the same value. Anything else is a DATA problem, also `1.0` and `1e3`.
* Widths are nanometres (`_nm`), weights are grams (`_g`).
* Money is counted in *units*; `units_per_currency` says how many units make one unit of currency
  (for example 1,000,000 for USD). Rates (`_rate`) are units per **kilogram**.
* `floor(a/b)` rounds toward minus infinity, `ceil(a/b)` toward plus infinity, both on exact integers.
  Intermediate products exceed 2^53, so use arbitrary-precision integers there.
* Indices (coil index, order index) are 0-based positions in the `coils` and `orders` arrays.
* Keys that this document does not mention are for people. A checker ignores them, whatever they hold.

## 2. File layout

```jsonc
{
  "format": "coilmin-certificate",
  "version": 1,
  "title": "free text",
  "created_at": "2026-12-23T10:00:00Z",
  "currency": "USD",
  "units_per_currency": 1000000,
  "display": {"width": "in", "weight": "lb"},        // presentation only: width mm|in, weight kg|lb|t
  "rules": {
    "min_remnant_nm": 100000000,    // narrowest side strip that may go back to stock; null = no remnants
    "min_remnant_g": 500000,        // lightest side strip that may go back to stock (0 = no limit)
    "setup_cost": 90000000,         // units per distinct tooling setup
    "max_runs_per_coil": 1
  },
  "coils": [{
    "id": "C-1001",
    "tooling": "HR S235 | 3.00 mm", // coils with different tooling can never share a setup
    "width_nm": 1250000000,
    "weight_g": 18500000,
    "edge_nm": 5000000,             // minimum scrap on EACH side
    "max_edge_nm": 65000000,        // widest scrap edge the line can wind or chop, EACH side; null = no limit
    "max_strips": 20,               // everything wound between the two edges counts (see R4)
    "cost_rate": 1540000,           // value of the metal
    "scrap_rate": 450000,           // what trim is sold for
    "remnant_rate": 1000000,        // value kept by a side remnant
    "handling_cost": 60000000,      // units per run on this coil: handling, and the metal lost at its head and tail
    "return_rate": 0,               // units per kg of the unused rest that is rewound to stock
    "allow_partial": true,          // may this coil be run in part and the rest rewound to stock?
    "min_run_g": 1000000,           // smallest weight consumed by a run that leaves a rest
    "min_return_g": 2000000,        // smallest rest that may go back to stock
    "locked": false                 // see section 6
  }],
  "orders": [{
    "id": "SO-7781/1",
    "width_nm": 149000000,
    "target_g": 7000000,            // what the customer asked for (information only)
    "min_g": 5600000,               // below this the order counts as short (information only, the cost is in "curve")
    "max_g": 8400000,               // never deliver more
    "curve": [[0, 43120000000], [5600000, 0], [8400000, 0]],   // cost of delivering that many grams, see section 4
    "fill_rate": 0,                 // units lost per kg placed on this order (used for make-to-stock strips)
    "min_strip_g": 100000,          // weight limits of ONE finished strip coil; null = no limit
    "max_strip_g": 2114652
  }],
  "eligible": [[0, 3, 4]],          // one sorted list of order indices per coil
  "plan": {
    "runs": [{
      "coil": 0,
      "consumed_g": 18500000,
      "strips": [[0, 5], [3, 2]],   // [order index, number of strips side by side], order index ascending, count >= 1
      "remnant_nm": 0,
      "segments": 2                 // the run is cut across into this many equal lengths
    }]
  },
  "claims": {
    // prices: one integer per order. levels: one ascending list of grams per coil, usually empty (section 5)
    "total": {"cost": 123, "floor": 100, "prices": [0], "levels": [[6000000]]},
    "metal": {"cost": 100, "floor": 90,  "prices": [0], "levels": [[]]}
  }
}
```

Every key shown above is required, also those that only serve the presentation: without `title`, `created_at`, `currency` (texts) and `display` a
reader could not say what the numbers mean.

The planner adds three keys for people, which a checker does not judge: `info` (grade, thickness), `left_out` and `forbidden_pairs`.
They matter for reading the floor, because it only speaks about the coils, orders and combinations that are in the file:

* `left_out`: input rows that are not in the file, `{"scope": "coil"|"order", "id", "code", "reason"}`. The code `set_aside` means that the user took the row
  out; every other code says why the planner could not use it, and `reason` says it in English.
* `forbidden_pairs`: how many coil and order pairs the user forbade. They are missing from `eligible`. 0 or no such key: none.

Preconditions on the data (a violation makes the file **invalid**, not merely the plan):
widths, weights, `max_strips`, `units_per_currency` > 0; `0 <= edge_nm`; `2*edge_nm < width_nm`;
`max_edge_nm` null or `>= edge_nm`; `0 <= scrap_rate <= cost_rate`; `0 <= remnant_rate <= cost_rate`; all other costs,
rates and minimum weights >= 0; `0 <= min_g <= max_g`, `0 <= target_g`, `max_g >= 1`; `curve` has at least two points `[grams, cost]`,
grams strictly ascending, first grams = 0, last grams = `max_g`, every cost >= 0; `max_runs_per_coil >= 1`; ids unique; `eligible` has one list per coil, strictly
ascending, in range; in each claim `prices` has one entry per order and `levels` one list per coil, strictly ascending,
every entry with `1 <= entry < weight_g`; a non-null `min_remnant_nm` is > 0;
strip limits, when given, are > 0 and min <= max.

## 3. When is a plan feasible?

For a run on coil `c` with strips `n_o`: `used = sum(n_o * width_o)`, `X = remnant_nm`,
`trim = width_c - used - X`, `yield_o = consumed_g * n_o * width_o / width_c` (exact rational).

| code | rule |
|---|---|
| `R1` | coil index valid; a run has at least one strip; `1 <= consumed_g`; counts >= 1; order indices strictly ascending; `segments >= 1` |
| `R2` | every order in the run is listed in `eligible[c]` |
| `R3` | `trim >= 2 * edge_nm`, except for an **uncut** run: exactly one strip, `X = 0` and `width_o = width_c` (the coil already has the ordered width, so nothing is trimmed) |
| `R4` | `sum(n_o) + a + b <= max_strips`, where `a = 1` if `X > 0`, and `b = 1` if `max_edge_nm` is set and `trim > 2 * max_edge_nm` (the surplus is too wide for the scrap winder and must be wound as a scrap strip) |
| `R5` | `X = 0`, or `min_remnant_nm` is not null, `X >= min_remnant_nm`, and `consumed_g * X >= min_remnant_g * width_c * segments` |
| `R6` | runs on one coil: count <= `max_runs_per_coil` and `sum(consumed_g) <= weight_g` |
| `R7` | let `rest = weight_g - sum(consumed_g)` for a coil with runs. If `rest > 0`: the coil's `allow_partial` must be true, `rest >= min_return_g`, and every run on that coil has `consumed_g >= min_run_g` |
| `R8` | for every order: `sum over runs of ceil(yield_o) <= max_g` |
| `R9` | one finished strip weighs `s = consumed_g * width_o / (width_c * segments)`. If `max_strip_g` is set, `s <= max_strip_g`; if `min_strip_g` is set, `s >= min_strip_g` (exact comparison, no rounding) |

Being short of `min_g` is allowed but usually costs money (section 4).

## 4. What does a plan cost?

For each run, with `K = cost_rate - scrap_rate` and `R = cost_rate - remnant_rate` of its coil:

```
loss_num = trim*K + X*R + sum(n_o * width_o * fill_rate_o)
run_metal = ceil( consumed_g * loss_num / (1000 * width_c) )
```

If the coil keeps a `rest > 0` (R7), it also costs `rest_cost = ceil(rest * return_rate / 1000)`, once per coil.

For each order, let `lo = sum over runs of floor(yield_o)` and `hi = sum over runs of ceil(yield_o)`. The `curve` is a
piecewise linear function `f`: between neighbouring points `[g0, c0]`, `[g1, c1]`, `f(d) = c0 + ceil((c1 - c0) * (d - g0) / (g1 - g0))`.
The order costs `order_cost = max( f(lo), f(hi), c_i for every curve point with lo < g_i < hi )`. If `hi > max_g` the plan breaks R8; use
`hi = max_g` (and `lo = min(lo, max_g)`) here so that a cost can still be reported. Also report `short = max(0, min_g - lo)`.

A *setup* is identified by `(tooling, multiset of strip widths with their counts, remnant_nm)`: orders with the
same width are interchangeable, and a scrap strip beside the others does not make another setup. `S` is the number of distinct setups in the plan.

```
metal cost = sum(run_metal) + sum(rest_cost) + sum(order_cost)
total cost = metal cost + sum(handling_cost of the run's coil, once per run) + S * setup_cost
```

The claimed `cost` must equal the recomputed number exactly.

## 5. The floor

This is Lagrangian duality: put any price `p_o` on a kilogram of each order. Whatever the prices are, the
result below is a valid lower bound, so bad prices can only weaken the claim, never falsify it.

Input: `prices[o] = p_o`, integer units per kg, any sign.

**Order part**

```
D = sum over o of min over the curve points [g, c] of  c + floor( p_o * g / 1000 )
```

**Best pattern on a coil, for a given consumption.** For each coil `c` not locked, let `cap = width_c - 2*edge_nm`,
`K = cost_rate - scrap_rate`, `credit = max(0, remnant_rate - scrap_rate)`.
The *grid* `g` is the greatest common divisor of the widths of **all** the eligible orders of the coil. If `floor(cap/g) > 20000`,
use `g = ceil(cap/20000)` instead. (With no eligible order the coil's term is 0.)

```
units_o = floor(width_o / g)
gain_o  = ceil( width_o * (K + p_o - fill_rate_o) / g )
m       = floor(cap / g)
spill   = max over the eligible orders of ( width_o mod g )      // 0 whenever g is the exact divisor
```

`B(low, top)` is the most a pattern can earn when the run consumes between `low` and `top` grams. Such a run cannot carry more than
`limit_o(low) = floor( max_g_o * width_c / (low * width_o) )` strips of order `o`, or it would break R8. So `B(low, top)` is the
maximum, over all integer counts `0 <= n_o <= limit_o(low)`, with `s = sum(n_o*units_o)` and `N = sum(n_o)`, that satisfy

* `s <= m` and `N <= max_strips`;
* if `N = max_strips` and `max_edge_nm` is set: `g*s + N*spill >= width_c - 2*max_edge_nm` (otherwise the leftover needs a strip place
  that is not there, see R4);

of

```
sum(n_o * gain_o) + bonus(s, N)

bonus(s, N) = ceil( x * credit / g )  where x = cap - g*s,
              if min_remnant_nm is not null, N < max_strips, x >= min_remnant_nm and x * top >= min_remnant_g * width_c;
              otherwise 0
```

(The empty pattern is allowed here; it only makes the bound safer.) For every eligible order with `width_o = width_c` and
`limit_o(low) >= 1` also consider the uncut run: `B(low, top) = max(B(low, top), gain_o)`, without any further condition. This is a
definition, not an algorithm: any exact method is fine, for example dynamic programming over `(N, s)`.

Two notes for implementers. An order with `gain_o <= 0` never helps and may be skipped. With the coarse grid an order
narrower than `g` has `units_o = 0`: it takes no width, and only `max_strips` and `limit_o` limit its count. With the exact grid
every `units_o` is at least 1. (An order with `gain_o <= 0` still counts for `g` and `spill`.)

**Value of a consumption range.** For a run that consumes between `low` and `top` grams, define

```
value(low, top) = H + floor( ( top*(width_c*K - g*B(low, top)) + (weight_g - top)*return_rate*width_c ) / (1000*width_c) )
```

with `H = handling_cost` for the `total` claim and `H = 0` for `metal`.

**Coil term, `max_runs_per_coil = 1`.** A run either consumes the whole coil or leaves a rest that R7 allows. So the coil term is
the smallest of:

* `0` (the coil is not run);
* `value(weight_g, weight_g)`;
* if `allow_partial`, with `first = max(1, min_run_g)`, `last = weight_g - max(1, min_return_g)` and `first <= last`: the values of the
  ranges that cut `[first, last]` after each level. Take the entries `l_1 < l_2 < ...` of this coil's `levels` with
  `first <= l_i < last` (ignore the others); the ranges are `[first, l_1], [l_1 + 1, l_2], ..., [l_k + 1, last]`. Without
  such entries there is the single range `[first, last]`.

**Coil term, `max_runs_per_coil > 1`.** No strip limits and no return cost: `limit_o` is unlimited, `levels` are ignored, and with
`B = B(weight_g, weight_g)`

```
term_c = min(0, H + floor( weight_g * (width_c*K - g*B) / (1000*width_c) ))
```

`B` depends on the prices, so it is computed separately for `total` and `metal`, each with its own `prices` and `levels`.

**Setups.** Group the coils by `tooling`. For the `total` claim a group without locked coils contributes
`min(0, setup_cost + sum(term_c))`. For the `metal` claim it contributes `sum(term_c)`.

```
floor = max(0, D + sum over tooling groups of their contribution)
```

The claimed `floor` must be `<=` the recomputed floor (a planner may claim less than it proved, never more).

### Why it is valid

Take any feasible plan and let `d_o` be the weight it delivers. Add and subtract `sum p_o * d_o`. The order part becomes
`f_o(d_o) + p_o * d_o`, a piecewise linear function on `[0, max_g]`, whose smallest value sits on a curve point: that is `D`.
What remains splits by coil. Take a coil with one run that consumes `q` grams, `low <= q <= top`. Its pattern respects `limit_o(q)`, and so
also the looser `limit_o(low)`; a remnant that is heavy enough at `q` is heavy enough at `top`; and strips that together cover `used` satisfy
`used <= g*s + N*spill`. Per kilogram the run therefore costs at least `(width_c*K - g*B(low, top)) / width_c`, so the coil
costs at least `H + q*a + (weight_g - q)*b` for two constants `a` and `b`. That is linear in `q`. If `a <= b` it is smallest at `q = top`, which is
`value(low, top)`. If `a > b` then, since `b >= 0`, it is never negative, so "do not run" is at least as good. Either way the smallest of `0`
and `value(low, top)` is a lower bound for the whole range. The full coil and the partial ranges together cover every consumption R7 allows.
Whatever levels the file lists, they only decide how finely a range is cut, so a bad choice gives a weaker floor, never a wrong one.

With several runs allowed on a coil, each run costs `H` plus something linear in its weight, the weights add up to at most `weight_g`, and a return cost
is never negative; so the runs together are no better than "do not run" or one full run with the best pattern.

Flooring widths to the grid only admits more patterns, and rounding gains up only makes patterns look better. If any coil of a tooling group runs,
at least one setup of that group is paid. Everything the floor ignores (the weight limits of strip coils) only removes
plans, so it cannot push the true optimum below the floor.

## 6. Locked coils

A planner may lock a coil: its runs are then part of the rules, and the floor speaks about plans that contain
exactly those runs on that coil. A locked coil must have at least one run in `plan`. Its term is exact instead of a maximum:

```
term_c = rest_cost + sum over its runs of ( H + floor( consumed_g * (loss_num - sum(n_o*width_o*p_o)) / (1000*width_c) ) )
```

with `H = handling_cost` for `total` and `0` for `metal`; the term may be positive. A tooling group that contains locked coils
contributes, for the `total` claim, `setup_cost * (number of distinct setups among its locked runs) + sum(term_c)` over **all**
its coils, with no outer `min(0, ...)`.

With locked coils the floor is no statement about plans that use those coils differently, and such a plan may well cost less. So a checker that
shows a floor to a person also says how many coils are locked, and that the floor only covers plans that contain exactly their runs.

## 7. Verdict

A checker returns:

* `valid` - true when the preconditions hold, no rule R1-R9 is broken, both claimed costs are exact, and both claimed
  floors are proven;
* `problems` - list of `{code, where, message}`; codes are `DATA`, `R1`..`R9`, `COST`, `FLOOR`, `LIMIT`;
* recomputed `total.cost`, `total.floor`, `metal.cost`, `metal.floor`, number of setups, and per order the delivered and short grams.

If the preconditions fail, stop there and report only `DATA` problems.

**Too large to finish.** Costs and rules are quick to check, but recomputing a floor can take very long, and a file may be made to never end. So
a checker may give up on a floor after an amount of work of its own choice. It then reports the problem `LIMIT` for that floor, with a message that starts with
"cannot be checked", and the recomputed floor is null. Everything else is reported as usual, also the other floor if that one was finished. If
there is no problem except `LIMIT`, then **nothing wrong was found**: `valid` is false, because the floor is not confirmed, but a checker
must not call the file wrong. It says that it did not finish. Next to any other problem the file is not valid, however large it is. One checker may finish a
file that is too large for another; what both have recomputed is the same.

A checker with a command line ends with one of these exit codes:

| exit code | meaning |
|---|---|
| 0 | valid |
| 1 | not valid: at least one problem other than `LIMIT` |
| 2 | no verdict: the file cannot be read, or the checker cannot run here |
| 3 | not finished: no problem except `LIMIT` |
