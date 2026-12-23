# Measurements

Made on 23 December 2026 with version 1.0.0 in Docker on a laptop with 16 cores.

## Against published plans

Data: the 20 public instances of Soto-Sánchez, Sierra-Paradinas, Gallego, Alonso-Ayuso, Martín-Campo and Gortázar
([doi:10.5281/zenodo.14601246](https://doi.org/10.5281/zenodo.14601246), CC BY 4.0): random samples of real orders and real stock of a Spanish
company. For each instance we take the cheapest of the published plans. They come from the authors' mathematical model (Gurobi 9.0.2, at most 12 minutes),
their heuristic, and its first solution.

Coilmin had 25 seconds on 7 cores, one attempt per instance, two instances at a time. In this data a coil may be slit or run uncut, which Coilmin does not know;
where a plan used one coil both ways, the groups concerned were planned again. That is why some instances took longer than 25 seconds.

Both plans are priced by the same evaluator with the cost function of the paper (kilograms, weighted). Lower is better.

| Instance | Orders | Coils | Seconds | Groups compared | Best published | Coilmin | Difference | Better / equal / worse | All groups |
|---|---|---|---|---|---|---|---|---|---|
| SI01 | 15 | 250 | 25 | 10 of 11 | 60,540 | 59,115 | −2.4% | 2 / 7 / 1 | −2.3% |
| SI04 | 15 | 250 | 34 | 11 of 12 | 45,346 | 45,875 | +1.2% | 1 / 9 / 1 | +1.1% |
| SI22 | 15 | 500 | 8 | 15 of 15 | 38,855 | 38,705 | −0.4% | 1 / 14 / 0 | −0.4% |
| SI25 | 15 | 500 | 25 | 13 of 13 | 40,743 | 39,307 | −3.5% | 1 / 12 / 0 | −3.5% |
| SI07 | 30 | 500 | 32 | 19 of 22 | 74,518 | 72,582 | −2.6% | 1 / 18 / 0 | −0.4% |
| SI08 | 30 | 500 | 25 | 23 of 23 | 124,309 | 123,598 | −0.6% | 1 / 21 / 1 | −0.6% |
| SI26 | 30 | 750 | 25 | 21 of 24 | 67,249 | 67,367 | +0.2% | 0 / 20 / 1 | +3.0% |
| SI28 | 30 | 750 | 25 | 22 of 23 | 133,707 | 132,328 | −1.0% | 2 / 20 / 0 | −0.7% |
| SI32 | 60 | 750 | 55 | 39 of 42 | 204,726 | 207,085 | +1.2% | 3 / 35 / 1 | +7.3% |
| SI35 | 60 | 750 | 37 | 36 of 38 | 205,639 | 206,314 | +0.3% | 5 / 27 / 4 | +3.4% |
| SI13 | 60 | 1000 | 43 | 31 of 36 | 136,282 | 131,961 | −3.2% | 5 / 26 / 0 | +11.8% |
| SI14 | 60 | 1000 | 25 | 36 of 41 | 201,940 | 199,808 | −1.1% | 2 / 31 / 3 | +7.9% |
| SI19 | 90 | 1000 | 56 | 40 of 49 | 246,557 | 249,242 | +1.1% | 5 / 31 / 4 | +12.5% |
| SI20 | 90 | 1000 | 37 | 45 of 48 | 215,348 | 215,032 | −0.1% | 5 / 37 / 3 | +3.2% |
| SI39 | 90 | 1500 | 43 | 46 of 49 | 217,649 | 214,342 | −1.5% | 4 / 39 / 3 | +7.6% |
| SI40 | 90 | 1500 | 48 | 40 of 49 | 190,574 | 187,025 | −1.9% | 8 / 30 / 2 | +13.2% |
| SI43 | 120 | 1500 | 55 | 47 of 56 | 352,137 | 339,495 | −3.6% | 10 / 33 / 4 | +2.2% |
| SI44 | 120 | 1500 | 73 | 55 of 59 | 434,947 | 337,755 | −22.3% | 23 / 31 / 1 | −18.4% |
| SI46 | 120 | 2000 | 55 | 46 of 58 | 364,552 | 234,557 | −35.7% | 23 / 23 / 0 | −26.5% |
| SI47 | 120 | 2000 | 45 | 44 of 56 | 388,972 | 244,710 | −37.1% | 22 / 21 / 1 | −24.5% |

What it says:

* **Up to 90 orders both are equally good.** Over these 16 instances Coilmin is 0.6 % cheaper, and single instances go both ways by up to 4 %.
* **With 120 orders Coilmin is clearly cheaper** on three of four instances, by 22 to 37 %. So the published plans for them are far from what is possible;
  we guess that 12 minutes were not enough for a model of that size.

What it does not say:

* **"Groups compared" leaves something out, and in our favour.** Orders and coils fall into groups that share nothing. The authors' model does not count a kept side strip
  as a strip at the knives, ours does. Where a published plan uses this, it breaks our rules, and we leave that group out: 85 of 724 groups. The last
  column is the difference over *all* groups. There Coilmin is dearer on 11 of the 20 instances, by up to 13 %: in the groups we left out it keeps a rule that the
  published plan breaks.
* **Our floor is weak on this data:** 37,003 for SI01 and 23,602 for SI22, both about 40 % below the plans. The cost function is dominated by whole coils, which our floor
  relaxes. The floor is much closer under the rules Coilmin is made for, see below.
* The published times come from another computer and another year. Do not compare the seconds.

Repeat it: download the data, unpack it into `data/` inside this project (the container sees nothing else) and see [benchmarks/public.py](../benchmarks/public.py).

## On the demo data

51 coils and 67 orders, made up by us. Three searches each on 7 cores; the row shows the middle one by total cost, in brackets the least and the most metal lost.

| Demo | Seconds | Metal lost, with charge for short orders | Proven floor | Total cost | Orders short | Setups |
|---|---|---|---|---|---|---|
| metric | by hand (made up) | 7.31% |  | 63,637 | 8 | 42 |
| metric | 5 | 2.58% (2.57 to 2.61) | 2.00% | 33,684 | 0 | 35 |
| metric | 20 | 2.75% (2.65 to 2.87) | 2.02% | 32,912 | 3 | 32 |
| metric | 60 | 2.67% (2.49 to 2.67) | 2.03% | 31,837 | 2 | 31 |
| inch | by hand (made up) | 9.38% |  | 75,556 | 6 | 44 |
| inch | 5 | 2.80% (2.69 to 2.83) | 2.00% | 35,998 | 1 | 36 |
| inch | 20 | 2.85% (2.73 to 2.85) | 2.03% | 34,314 | 1 | 34 |
| inch | 60 | 2.64% (2.64 to 2.69) | 2.06% | 33,118 | 0 | 34 |

* **Not all of it is metal.** An order that gets too little is charged with 5 times the metal price of what is missing ([why](DEFAULTS.md)), and this is part of the
  column. By hand it is 3.71 of the 7.31 points on metric and 5.80 of the 9.38 points on inch: the metal itself is 3.60 % and 3.58 %. In the plans of Coilmin it is
  less than 0.1 point as a rule.
* The search minimises the **total cost**. So a longer search can lose a little more metal, or leave an order slightly short, if it saves more in setups.
* 5 seconds are within 9 % and 20 seconds within 4 % of the total cost after a minute.
* The floor belongs to this sum of metal and charge. No plan under these rules can get below it.
* The plan "by hand" is ours too. The difference shows how the program works, not what a real shop would save.

Repeat it: `CPUS=7 ./dev.sh python benchmarks/demo.py`

## Large batches

Random orders and coils, spread evenly over the materials, 20 seconds on 5 cores while other programs were running:

| Coils | Orders | Materials | First plan after | Orders short at the end | Total cost at 10 s | at 20 s |
|---|---|---|---|---|---|---|
| 300 | 300 | 1 | 1.1 s | 0 | 129,773 | 128,649 |
| 1,224 | 1,224 | 12 | 0.8 s | 0 | 667,358 | 583,694 |
| 5,000 | 5,000 | 25 | 1.5 s | 1 | 62,006,270 | 2,340,260 |

At this size 20 seconds serve the orders and little more: no floor above zero was ready yet. Take several minutes, or plan fewer materials at a time.
