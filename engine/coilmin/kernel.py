"""Bounded knapsack kernels, compiled with numba. int64 in, int64 out, so every value is exact.

Items come as binary-split pieces: piece j stands for `mult[j]` copies and uses `units[j]` grid steps in total.
"""

from __future__ import annotations

import numpy as np
from numba import njit

NEG = -(1 << 62)
NONE = NEG // 2


@njit(cache=True, nogil=True)
def _improve(out: np.ndarray, old: np.ndarray, src: np.ndarray, p: int, take: np.ndarray) -> None:
    """out = max(old, src + p), take = where src + p won. No branches, so the compiler can use vector instructions."""
    for s in range(len(out)):
        v = src[s] + p
        w = old[s]
        take[s] = v > w
        out[s] = v if v > w else w


@njit(cache=True, nogil=True)
def knap(units: np.ndarray, gain: np.ndarray, m: int) -> tuple[np.ndarray, np.ndarray]:
    """best[s]: largest gain using exactly s units, strip count ignored. take[j, s]: piece j used there.

    Sums nobody can reach hold values below NONE."""
    n = len(units)
    best = np.full(m + 1, NEG, np.int64)
    other = best.copy()
    take = np.zeros((n, m + 1), np.uint8)
    best[0] = 0
    top = 0
    for j in range(n):
        u = units[j]
        top = min(m, top + u)
        if u > top:
            continue
        other[:u] = best[:u]
        _improve(other[u : top + 1], best[u : top + 1], best[: top + 1 - u], gain[j], take[j, u : top + 1])
        best, other = other, best
    return best, take


@njit(cache=True, nogil=True)
def knap_count(units: np.ndarray, gain: np.ndarray, mult: np.ndarray, m: int, kmax: int) -> tuple[np.ndarray, np.ndarray]:
    """Same with the strip count as a second dimension: best[k, s] uses exactly k strips."""
    n = len(units)
    best = np.full((kmax + 1, m + 1), NEG, np.int64)
    take = np.zeros((n, kmax + 1, m + 1), np.uint8)
    best[0, 0] = 0
    top = 0
    ktop = 0
    for j in range(n):
        u = units[j]
        q = mult[j]
        top = min(m, top + u)
        ktop = min(kmax, ktop + q)
        if u > top:
            continue
        for k in range(ktop, q - 1, -1):
            row = best[k, u : top + 1]
            _improve(row, row, best[k - q, : top + 1 - u], gain[j], take[j, k, u : top + 1])
    return best, take


@njit(cache=True, nogil=True)
def knap_rent(
    units: np.ndarray, gain: np.ndarray, mult: np.ndarray, m: int, bonus: np.ndarray, slots: int, least: int,
    many: int, strips: int, rounds: int,
) -> tuple[int, np.ndarray, np.ndarray]:  # fmt: skip
    """An upper bound for the best set of at most `slots` strips, and real sets close to it, without counting strips.

    Every strip pays a rent instead. A set of at most `slots` strips earns no more than (earnings after rent) +
    rent * slots, whatever the rent, so each round proves a bound; the rent is moved to where the bound is lowest.
    `many` and `strips` are the earnings and the strip count of the best set at rent 0, which has too many strips.
    Returns (bound, earnings of the set found in each round or NEG if the line cannot run it, sets as piece masks).
    """
    n = len(units)
    sets = np.zeros((rounds, n), np.uint8)
    value = np.full(rounds, NEG, np.int64)
    bound = many
    few_v, few_n, many_v, many_n = bonus[0], 0, many, strips
    rent = 0
    for r in range(rounds):
        step = -((few_v - many_v) // (many_n - few_n))
        if r and step == rent:
            break
        rent = step
        idx = np.flatnonzero(gain > rent * mult)  # the bonus never grows with the width used, so the rest cannot help
        best, take = knap(units[idx], gain[idx] - rent * mult[idx], m)
        at, top = 0, bonus[0]
        for s in range(m + 1):
            if best[s] + bonus[s] > top and best[s] > NONE:
                at, top = s, best[s] + bonus[s]
        bound = min(bound, top + rent * slots)
        s, k = at, 0
        for i in range(len(idx) - 1, -1, -1):
            if take[i, s]:
                j = idx[i]
                sets[r, j] = 1
                k += mult[j]
                s -= units[j]
        v = top + rent * k
        if k < slots or (k == slots and bonus[at] == 0 and at >= least):
            value[r] = v
        if k > slots:
            many_v, many_n = v, k
        else:
            few_v, few_n = v, k
            if k == slots:
                break
        if value.max() >= bound - bound // 1000:
            break
    return bound, value, sets


@njit(cache=True, nogil=True)
def top_states(best: np.ndarray, bonus: np.ndarray, count: int) -> np.ndarray:
    """Indices s of the `count` largest best[s] + bonus[s], best first; -1 where there are fewer."""
    vals = np.full(count, NEG, np.int64)
    out = np.full(count, -1, np.int64)
    for s in range(len(best)):
        if best[s] < NONE:
            continue
        v = best[s] + bonus[s]
        if v > vals[count - 1]:
            j = count - 1
            while j > 0 and vals[j - 1] < v:
                vals[j] = vals[j - 1]
                out[j] = out[j - 1]
                j -= 1
            vals[j] = v
            out[j] = s
    return out


@njit(cache=True, nogil=True)
def top_states_count(best: np.ndarray, bonus: np.ndarray, slots: int, least: int, count: int) -> tuple[np.ndarray, np.ndarray]:
    """Same over (k, s), one entry per s. The bonus needs a free strip slot (k < slots); with no slot free, s must be at
    least `least`, or the leftover would be too wide for the scrap winder."""
    vals = np.full(count, NEG, np.int64)
    ks = np.full(count, -1, np.int64)
    ss = np.full(count, -1, np.int64)
    for s in range(best.shape[1]):
        bv = NEG
        bk = -1
        for k in range(best.shape[0]):
            v = best[k, s]
            if v < NONE or (k == slots and s < least):
                continue
            if k < slots:
                v += bonus[s]
            if v > bv:
                bv = v
                bk = k
        if bv > vals[count - 1]:
            j = count - 1
            while j > 0 and vals[j - 1] < bv:
                vals[j] = vals[j - 1]
                ks[j] = ks[j - 1]
                ss[j] = ss[j - 1]
                j -= 1
            vals[j] = bv
            ks[j] = bk
            ss[j] = s
    return ks, ss


@njit(cache=True, nogil=True)
def fill_rest(
    js: np.ndarray, skip: int, wide: np.ndarray, need: np.ndarray, room: np.ndarray, gain: np.ndarray, heavy: np.ndarray,
    light: np.ndarray, per_width: float, cuts: int, left: int, slots: int, serve: float, effort: float, cells: int, others: int,
) -> tuple[np.ndarray, np.ndarray]:  # fmt: skip
    """Which orders of `js`, and how many strips of each, use `left` nm and `slots` strips of a run best.

    A strip of width w carries w * per_width grams. Each gram earns `gain`, plus `serve` as long as the order needs it;
    finishing an order earns `effort`, and leaving one half done costs half of that. Widths are rounded up to a grid of
    `cells` steps, so what is returned always fits."""
    rough = np.full(len(js), np.inf)
    for t in range(len(js)):
        j = js[t]
        e = wide[j] * per_width
        most = min(slots, int(room[j] // e), int(left // wide[j]))
        if j == skip or most < 1 or (need[j] <= 0 and gain[j] <= 0) or e > heavy[j] * cuts or e < light[j] * cuts:
            continue
        v = most * e * gain[j] + min(most * e, need[j]) * serve
        if 0 < need[j] <= most * e:
            v += effort
        if v > 0:
            rough[t] = -v / (most * wide[j])
    order = np.argsort(rough)[:others]
    order = order[rough[order] < np.inf]
    n = len(order)
    step = max(1, -(-left // cells))
    m = left // step
    best = np.zeros((slots + 1, m + 1))
    took = np.zeros((n, slots + 1, m + 1), np.uint8)  # strips of this item
    for i in range(n):
        j = js[order[i]]
        e = wide[j] * per_width
        most = min(slots, int(room[j] // e), int(left // wide[j]), 255)
        for k in range(slots, 0, -1):
            row, mine = best[k], took[i, k]
            for c in range(1, min(k, most) + 1):
                v = c * e * gain[j] + min(c * e, need[j]) * serve
                if need[j] > 0:
                    v += effort if c * e >= need[j] else -0.5 * effort
                if v <= 0:
                    continue
                u = int(-(-c * wide[j] // step))
                # smaller strip counts are untouched so far, so an item never builds on itself
                src = best[k - c]
                for s in range(u, m + 1):
                    x = src[s - u] + v
                    if x > row[s]:
                        row[s] = x
                        mine[s] = c
    out = np.zeros(n, np.int64)
    k, s = slots, m
    for i in range(n - 1, -1, -1):
        c = np.int64(took[i, k, s])  # signed, or the minus below would wrap around
        if c:
            out[i] = c
            k -= c
            s -= int(-(-c * wide[js[order[i]]] // step))
    return js[order], out


@njit(cache=True, nogil=True)
def best_with_each(
    units: np.ndarray, gain: np.ndarray, m: int, bonus: np.ndarray, slots: int, least: int
) -> tuple[np.ndarray, np.ndarray]:
    """For every item the best set that contains it, copies allowed: (value, items of the set with -1 where it is shorter).

    One table answers for all items, and the sets differ, which a column generation needs more than the single best one.
    A set of `slots` strips has to cover `least` steps; a smaller one leaves a strip slot for the leftover and earns
    `bonus[s]` when it covers s steps."""
    n = len(units)
    best = np.full((slots, m + 1), -np.inf)  # at most k strips that cover exactly s steps
    last = np.full((slots, m + 1), -1.0)  # the item added at k, or -1: same set as with k - 1 strips
    best[0, 0] = 0.0
    for k in range(1, slots):
        best[k] = best[k - 1]
        for j in range(n):
            u = units[j]
            old, new, at = best[k - 1, : m + 1 - u], best[k, u:], last[k, u:]
            for s in range(len(old)):
                v = old[s] + gain[j]
                w = new[s]
                at[s] = j if v > w else at[s]
                new[s] = v if v > w else w
    value = np.full(n, -np.inf)
    sets = np.full((n, slots), -1, np.int64)
    for j in range(n):
        u = units[j]
        k, at = -1, 0
        for s in range(m + 1 - u):
            if s + u >= least and best[slots - 1, s] + gain[j] > value[j]:
                value[j], k, at = best[slots - 1, s] + gain[j], slots - 1, s
            if slots > 1 and best[slots - 2, s] + gain[j] + bonus[s + u] > value[j]:
                value[j], k, at = best[slots - 2, s] + gain[j] + bonus[s + u], slots - 2, s
        sets[j, 0] = j
        i = 1
        while k > 0:
            it = int(last[k, at])
            if it >= 0:
                sets[j, i] = it
                at -= units[it]
                i += 1
            k -= 1
    return value, sets
