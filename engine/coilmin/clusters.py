"""Structure that makes real instances easy: independent groups of coils, and coils with few possible patterns.

Orders of one grade and gauge only ever meet coils of that grade and gauge, so an instance usually falls apart into groups
that share nothing. A small group can be handed to the integer program with every pattern there is.
"""

from __future__ import annotations

from collections import defaultdict

from .master import Column, make_column
from .model import Instance
from .pricing import Pricer


def clusters(inst: Instance) -> list[list[int]]:
    """Coils grouped so that no two groups share an order, or a setup that costs money. Smallest first."""
    parent = list(range(len(inst.orders)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    tool: dict[str, int] = {}
    seen: set[tuple[int, ...]] = set()
    for c, idx in zip(inst.coils, inst.eligible, strict=True):
        if not idx:
            continue
        if idx not in seen:
            seen.add(idx)
            for o in idx[1:]:
                parent[find(o)] = find(idx[0])
        if inst.rules.setup_cost:
            parent[find(tool.setdefault(c.tooling, idx[0]))] = find(idx[0])
    groups: dict[int, list[int]] = defaultdict(list)
    for i, idx in enumerate(inst.eligible):
        if idx:
            groups[find(idx[0])].append(i)
    return sorted(groups.values(), key=len)


def all_columns(inst: Instance, pricer: Pricer, coil: int, limit: int) -> list[Column] | None:
    """Every pattern the coil can run, or None when there are more than `limit`."""
    c, idx = inst.coils[coil], inst.eligible[coil]
    widths = [inst.orders[o].width_nm for o in idx]
    found: list[tuple[tuple[int, int], ...]] = []

    def walk(first: int, left: int, slots: int, cur: tuple[tuple[int, int], ...]) -> bool:
        """Extend `cur` by orders from position `first` on; as deep as a pattern has strips, however many orders there are."""
        for j in range(first, len(idx)):
            for n in range(min(slots, left // widths[j]), 0, -1):
                longer = (*cur, (idx[j], n))
                found.append(longer)
                if len(found) > limit or not walk(j + 1, left - n * widths[j], slots - n, longer):
                    return False
        return True

    if not walk(0, c.cap, c.max_strips, ()):
        return None
    found += [((o, 1),) for o, w in zip(idx, widths, strict=True) if w == c.width_nm]  # uncut
    out = []
    for strips in found:
        p = pricer.finish(coil, strips)
        forms = [p] if p else []
        # A short run may leave a side strip too light to keep, and coils of slightly different widths only share a setup if
        # their side strips are scrapped.
        if p and p[1] and (inst.rules.min_remnant_g or inst.rules.setup_cost):
            q = pricer.finish(coil, strips, c.width_nm)
            forms += [q] if q else []
        out += [k for k in (make_column(inst, coil, f) for f in forms) if k]
    return out
