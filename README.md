# Coilmin

[Tiếng Việt](README.vi.md) · [Introduction with pictures](https://givoxxs.github.io/coilmin-demo/en.html) · [Business use](COMMERCIAL.md)

Coilmin plans the slitting line of a steel or aluminium service centre. Give it the open orders and the master coils in stock. It decides which strips are
cut from which coil so that the least money is lost, and it proves a **floor**: the amount that no plan under the same rules can go below.

![A slitting plan in Coilmin, made from the demo data](docs/img/plan-en.webp)

* **See what a plan really costs.** Edge trim, unsold strips, head and tail, setups, handling and short orders, in money.
* **Compare with the plan you ran.** Enter last week's plan and see what it lost, what Coilmin would have lost, and the floor.
* **Change anything.** Lock runs, forbid a coil for an order, move strips by hand. Price and rule check follow at once.
* **Know what to buy.** Compares master coil widths for the orders you have now.
* **Do not trust, check.** Every plan has a certificate. Two small checkers that share no code with the planner recompute it, one of them
  inside a page that opens without a server.
* **Fits the shop.** Excel and CSV in and out, printed slit tickets with knife positions, millimetres or inches, kilograms, tonnes or pounds,
  English or Vietnamese. Runs on your own computer; no data leaves it.

## Start

Free for noncommercial use. A company may try it for 30 days and then needs a licence, see [COMMERCIAL.md](COMMERCIAL.md).

You need [Docker](https://docs.docker.com/get-started/get-docker/) with Compose. In this folder:

```bash
docker compose up -d --build
```

The first build takes a few minutes and needs the internet. After that Coilmin works without it. Open **http://localhost:8460**, choose *New batch* and
one of the two demos.

Stop it with `docker compose down`. Your data stays in the Docker volume `coilmin_data`.

## A plan in five steps

1. **Lines.** Enter the limits of your slitting line: widths, knives, edge trim by thickness, cost of a setup. The defaults are
   [sourced guesses](docs/DEFAULTS.md), not your numbers.
2. **Data.** Drop in two Excel or CSV files, coils and orders. Coilmin guesses the columns and units; check them before you accept. Orders that no coil can serve
   are listed with the reason.
3. **Plan.** Choose a time limit and start. A first plan appears within seconds and improves while you watch; stop when it is good enough.
4. **Compare.** Enter or import the plan that was run to see the difference in money.
5. **Print or export.** Slit tickets as PDF, the plan as Excel or CSV, the certificate as a page.

## What to believe

* **The floor is proven, the plan is not claimed to be the best.** The gap between them is money that *might* still be on the table. For the metal alone the
  gap is usually small. For the total it is wide, because the floor counts at most one setup per group of coils that can share a setup.
* **Longer runs give better plans.** On the demo a 20-second plan costs up to 4 % more than one that took a minute. All
  [measurements](docs/BENCHMARKS.md) are published, including where we lose.
* **The demo data is made up,** and so is its "plan by hand". It shows how the program works, not what you will save.
* **A side strip that goes back to stock is always the whole leftover.** Coils of different widths that keep one therefore count as separate setups, even if the
  other strips are the same.
* **Not covered:** the order of runs over the day, more than one line in one plan, paper and film rolls.

## Let colleagues use it

By default only this computer can reach Coilmin. To open it to your network, write a file `.env` in this folder:

```
COILMIN_BIND=0.0.0.0
COILMIN_PASSWORD='choose-a-long-one'
COILMIN_HOSTS=localhost,planning-pc,192.168.1.20
```

Keep the single quotes: without them `$` and `#` change the password. `COILMIN_HOSTS` lists the names and addresses colleagues type into the browser. Then run
`docker compose up -d` again. Coilmin must now ask for the password when you open it. There is one password for everybody and no separate accounts. After 8 wrong passwords an address has to wait up to 5 minutes; with Docker Desktop all visitors count as one address.

The connection is plain HTTP: fine inside a trusted network, **not for the internet**. For that, put a reverse proxy with HTTPS in front, add its public name to
`COILMIN_HOSTS`, and tell Coilmin from which address the proxy reaches it:

```
COILMIN_PROXY=172.18.0.1
```

Coilmin then sees who is really there: the wrong passwords of one visitor do not lock out the others, and the login cookie is only sent over HTTPS. A proxy on the
same computer arrives through Docker's own network, and this command shows the address: `docker network inspect coilmin_default -f '{{(index .IPAM.Config 0).Gateway}}'`.
In that case leave out `COILMIN_BIND`, so that nobody gets past the proxy. Do not use `*`: anybody could then invent addresses and go on guessing.
`docker compose down` removes this network, and the address can change. So stop Coilmin with `docker compose stop`, or look the address up again.

If two people change the same batch, Coilmin merges changes to different parts and asks when both changed the same part.

`COILMIN_PORT` changes the port, `COILMIN_WORKERS` the number of cores for one search. All settings: [docs/API.md](docs/API.md), section 4.

## Backup

Save, also while it is running:

```bash
docker compose exec -T coilmin python -m coilmin_server.backup > coilmin.backup.new && mv coilmin.backup.new coilmin.backup
```

The new file replaces the last backup only if everything went well. If the database is damaged, the command says so and your last backup stays.

Put back; the server must be stopped. This also works when the database is damaged. The database from before is kept in the volume:

```bash
docker compose stop && docker compose run --rm -T coilmin python -m coilmin_server.backup --restore < coilmin.backup; docker compose up -d
```

Read the message: it says whether the backup was put back. If it was not, Coilmin starts again with the data it had.

## Check a certificate yourself

Download the certificate of a plan. The HTML page checks itself when you open it. For the JSON file you need Python 3.10 or newer, but no packages:

```bash
python3 checker/python/coilmin_check.py plan.json
```

It ends with exit code 0 if everything is right, 1 if something is wrong, 2 if it cannot read the file, and 3 if it found nothing wrong but the file is too
large to finish.

What a certificate contains and why the floor holds is written in [docs/CERTIFICATE.md](docs/CERTIFICATE.md), in enough detail to write a third checker.

## Limits

Up to 5,000 coils and 5,000 orders per batch, files up to 10 MB, searches up to 10 minutes. With a few hundred orders of one grade and thickness, or more than a
thousand in all, 20 seconds serve the orders and little more: give it several minutes. About 2 GB of memory are enough for the demo.

## For developers

```bash
./dev.sh pytest -q -n 4
```

Everything runs inside containers; nothing is installed on your computer.

| Folder | What |
|---|---|
| `engine/` | the planner: model, column generation, floor, improvement search, purchasing advice |
| `server/` | FastAPI and SQLite: storage, searches as child processes, import, export, tickets |
| `web/` | React screens, see [web/README.md](web/README.md) |
| `checker/` | the independent checkers in Python and JavaScript |
| `tests/`, `benchmarks/`, `samples/` | tests, comparison with published plans, demo data |
| `docs/` | [API](docs/API.md), [certificate](docs/CERTIFICATE.md), [defaults](docs/DEFAULTS.md), [measurements](docs/BENCHMARKS.md) |

## Licence

Copyright (c) 2026 Phan Văn Toàn. The source is open to read, use, change and share for noncommercial purposes under the
[PolyForm Noncommercial License 1.0.0](LICENSE). Business use needs a paid licence: [COMMERCIAL.md](COMMERCIAL.md) says what counts as business use and how to
ask. Because of this limit Coilmin is "source-available", not open source in the strict sense. Third-party software keeps its own licences:
[THIRD_PARTY.md](THIRD_PARTY.md).
