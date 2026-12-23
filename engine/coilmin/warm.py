"""Compile the numeric kernels into the cache, so that the first search does not spend its time on it.

Compiled code only fits the kind of processor it was made on. The image does this while it is built and again at every
start, which takes a second when nothing is missing.
"""

from __future__ import annotations

from .advisor import _loss
from .complete import complete
from .domain import Settings
from .model import Coil, Instance, Order, Rules
from .pricing import Pricer

MM = 1_000_000


def warm() -> None:
    """Price a small coil in every way there is. More strips fit on it than it may have, so every kernel gets its turn."""
    coil = Coil("C", "t", 1000 * MM, 10_000_000, 5 * MM, 3, 1_000_000, 200_000, 700_000)
    orders = tuple(
        Order(f"O{i}", w * MM // 10, 2_000_000, 1_000_000, 9_000_000, ((0, 9_000_000), (1_000_000, 0), (9_000_000, 0)))
        for i, w in enumerate((613, 871, 1409))
    )
    inst = Instance((coil,), orders, ((0, 1, 2),), Rules(min_remnant_nm=100 * MM))
    pricer = Pricer(inst, 1)
    for prices in ([0, 0, 0], [2_000_000, 1_500_000, 1_000_000]):
        pricer.price(prices, [0])
        pricer.price(prices, [0], quick=True)
        pricer.draft(prices, [0])
    complete(inst, [], [], [0], [0, 1, 2], 0.05)
    _loss(Settings(), orders, 1000 * MM, 5 * MM, 3, [], float("inf"))


if __name__ == "__main__":
    warm()
