# Coilmin web UI

React 19, TypeScript, Vite. No UI kit, router or state library. Built into `dist/`, which the server hands out. The build
needs no network and works under a strict CSP: no inline scripts, fonts are separate files.

## Run

```sh
docker/dev-app.sh 8080                     # real server and Vite together: http://127.0.0.1:8080
COILMIN_PASSWORD=x docker/dev-app.sh 8080  # the same with a login
./dev.sh sh -c 'cd web && npm ci'          # once, and again when package-lock.json has changed
./dev.sh sh -c 'cd web && npm test'        # also: npm run typecheck | lint | build
```

`dev-app.sh` starts with an empty data folder and throws it away at the end. Changes in `web/src` show at once; after
changes in `server/` or `engine/` start it again. It installs packages only when `package-lock.json` is newer.

**`http://127.0.0.1:8080/gallery.html` shows every component below with real data**, in metric and inch units
(`src/gallery/Gallery.tsx`, not part of the build). It is the quickest way to see how something is used.

## Where things are

| Folder | What |
|---|---|
| `src/screens/{data,rules,plan,compare,buying}/` | the five tabs |
| `src/app/` | shell, session, batch header, saving (`batchStore.ts`) |
| `src/api/` | `types.ts` (the contract), `client.ts`, `jobEvents.ts` |
| `src/components/` | shared components |
| `src/lib/` | units, formatting, parsing, routing, colours, layout helpers |
| `src/i18n/` | texts |
| `src/fixtures/demo.ts` | real planner output for the metric demo: its plan, the plan by hand, issues |
| `src/testing/` | `show(ui, {lang, units})`, `fakeServer({'GET /batches': () => []})`, `someBatch()` |

## A tab

Every tab gets `TabProps` from `app/BatchScreen.tsx`: `{batch, save, reload, query}`.

```tsx
save({ name: 'Week 52' })
save((b) => ({ orders: b.orders.filter((o) => o.id !== id) }))   // new value builds on the old one: pass a function
```

- `batch` already contains changes that are still on their way, so do not keep a copy of it in state.
- `save` sends one change after the other, looks after `rev`, tries again while the server is away, merges changes other
  people made to other fields and asks the user when both changed the same one. It tells the user about failures by itself.
  It resolves to `{ok, batch}` or `{ok: false, error}`; use `error.fields` (`coils.3.width_mm`) to mark refused cells.
- `reload()` after something else changed the batch, e.g. a finished planning run.
- `query` is what stands behind `?` in the address. Links: `to.batch(id, 'plan', {plan: '7'})`. `navigate(href, {replace: true})`
  for a mere selection.
- `rules/SettingsForm.tsx` is used twice, by the Rules tab and by the slitting lines screen. `onChange` gets the complete new
  settings after every change; the tab saves only what differs. A new rule needs a row in `rules/rules.ts` (limits, unit, what is
  usual), its texts and a place in the form; the comparison of two sets of rules then knows it too.
- `<ImportDialog kind="coils | orders | actual" {...{batch, save}} onClose={...} />` from `data/` reads files and copied cells
  anywhere. Draw it only while it is open.
- `useKept(key, first)` is a `useState` that survives a change of tab, for half-finished input; `useLeaveWarning(active)` asks
  before the page is closed.

A planning run: `followJob(job, {onEvent, onConnection})` returns a stop function. Every event comes once, also after a lost
connection, and the last one is always `result` or `error`. `errorText(e, lang)` turns that error, `Job.error` or anything a
call throws into a sentence. Limits of the server (`max_seconds`, `rows`, `upload_mb`): `useSession().limits`.
Loading: `useRemote(api.lines)`. Files to download: `<LinkButton href={downloads.ticketsPdf(...)} download>`.

## Numbers and units

Everything stored or sent is in mm, kg and money per kg. Only the edges convert:

- show: `const f = useFormat()`, then `f.width(mm)`, `f.thickness`, `f.weight(kg)`, `f.price(perKg)`, `f.money`, `f.percent`,
  `f.number`, `f.dateTime`, `f.duration`, `f.issue(issue)`, `f.problem(problem)`. In table cells `f.width(mm, {unit: false})`
  and the unit once in the heading: `unit: f.units.width`.
- type in: `NumberField`, or `NumberInput bare` in a table cell, with `kind="width" | "thickness" | "weight" | "price" | "money" |
  "percent" | "number" | "integer"`. `value`, `min`, `max` and `above` are in mm and kg too. It reads `1,234.5`, `1.234,5`,
  `5 1/4` and `60 in`. A text it cannot read stays in the box with an explanation and commits nothing. Only `1,234` and `1.234`
  are ambiguous; there the language decides.

## Texts

No text in components. `const { t, lang } = useI18n()`, `t('batches.deleted', {name})`. Put new ones into

- `data.{en,vi}.ts`: keys starting with `data.` `import.` `rules.` `lines.`
- `plan.{en,vi}.ts`: keys starting with `plan.` `compare.` `buying.`
- `common.{en,vi}.ts`: used by several screens. Already there: `do.*`, `count.*` (with plural), `issue.*`, `rule.*`, `error.*`,
  `phase.*`, `stopped.*`, `cost.*`, `priority.*`, `kind.*`, `orderState.*`.

For a list of labels use the type `PlainKey`: keys whose text has no placeholders. A key missing in one language does not compile; a test compares the placeholders. Plural: `{one: '{count} coil', other: '{count}
coils'}`, in Vietnamese only `{other}`. Numbers among the values are formatted; pass ids and years as strings.

Tone: plain shop language, sentence case, no exclamation marks, no praise. Write the Vietnamese from the meaning, as a planner in
a slitting shop would say it, never sentence by sentence from the English. One word for one thing, in the app, the slit
ticket, the certificate, the Excel files and the contract alike:

| English | Vietnamese | Not |
|---|---|---|
| batch | đợt (đợt cắt in titles) | lô |
| coil, master coil | cuộn | cuộn mẹ |
| strip, strip width | băng, khổ băng | dải |
| strip coil | cuộn băng | cuộn dải |
| run | lần xả | lần chạy |
| setup (the work), set of knives | canh dao, bộ dao | gá dao |
| edge trim | biên xén, xén biên | phế biên |
| scrap strip | băng phế | dải phế |
| leftover, side remnant | băng dư | phần dư |
| stock strip | băng cắt sẵn, cắt sẵn để kho | dải trữ kho |
| rest of a coil, back to stock | phần cuộn còn lại, nhập lại kho | trả về kho, quấn lại |
| floor | mức tối thiểu | mức sàn |
| metal loss, all costs | hao hụt thép, tổng chi phí | hao hụt kim loại |
| short, charge for a shortage | giao thiếu, tiền phạt giao thiếu | |
| coil handling, head and tail | lên xuống cuộn, đầu và đuôi cuộn cắt bỏ | thao tác cuộn |
| plan that was run | thực tế đã cắt | kế hoạch đã chạy |
| find a plan, plan again | lập kế hoạch, lập lại kế hoạch | tìm kế hoạch |
| must ship, normal, can wait | phải giao, bình thường, giao sau | bắt buộc, thấp |
| independent checker | chương trình kiểm tra độc lập | bộ kiểm tra |
| slitting line, rules, lock | dây chuyền xả băng, quy tắc, khóa | |
| set aside | loại ra khỏi kế hoạch | bỏ ra (reads as "to spend") |
| still possible (gap to the floor) | còn giảm được tối đa | nhiều nhất chỉ còn giảm được |
| "X of Y" for amounts | cắt X, khách đặt Y | X trên Y (reads as "more than Y") |
| loss "gets down to" X | hao hụt xuống còn X | xuống được X (reads as "falls by X") |
| the checker rejected it | phát hiện sai sót, không qua kiểm tra | báo sai (reads as a false alarm) |
| least and most an order may get | mức giao ít nhất, mức cho phép | mức tối thiểu (only for the floor) |

## Look

Tokens are in `src/styles/tokens.css`; use them instead of raw values. Styles are CSS modules beside the component. Global
helpers: `.panel .row .stack .muted .small .figure .nowrap .sr-only`.

| Token | For |
|---|---|
| `--page` `--surface` `--sunken` `--hover` `--selected` | areas |
| `--ink` `--ink-2` | text, secondary text |
| `--line` / `--control` | hairlines / borders of inputs (3:1) |
| `--action` | the one action colour: buttons, links, focus |
| `--floor` `--gap` `--problem` | floor line, still on the table, problem |
| `--gap-ink` | amber **text**; `--gap` itself is too light for small text on white (3.4:1) |
| `--sans` `--cond` | text / headings, figures and table heads |
| `--t-small` … `--t-figure` | 12, 13 (tables), 14 (body), 16, 20, 24 px |
| `--s1` … `--s10` | spacing, multiples of 4 px |

Hairlines instead of shadows, 3 px corners, one primary button per view, no decoration. Figures are tabular everywhere.
Colour never stands alone: add a word, a number or a pattern.

## Components

| Component | Notes |
|---|---|
| `Button` `LinkButton` `IconButton` | `look="primary\|plain\|quiet\|danger"`, `icon`, `small`, `busy`; `IconButton` needs a `label` |
| `Field` `TextField` `SelectField` `Checkbox` `RadioGroup` `NumberField` | label, `hint`, `error`; text and numbers commit on Enter or when left; Escape restores |
| `TextInput` `NumberInput` with `bare` | for table cells, together with `control: true` on the column |
| `Table` | give it a stable, unique `rowKey` and memoised `columns`. Above 100 rows only those in view are drawn, all 32 px high. Enter and arrow keys in inputs move as in Excel. Editing a sorted column does not move the row away. `tone(row)` marks rows; `goTo={{row, column}}` scrolls to a cell and puts the cursor there |
| `Dialog` `ConfirmDialog` | native `<dialog>`; a click beside it does not close it. In `ConfirmDialog` say what is lost; if `onConfirm` throws, the reason shows inside; `disabled` while there is nothing to confirm |
| `Menu` `Tabs` `TabLinks` `Tooltip` | a disabled menu entry takes the reason as its value |
| `Notice` `useToast()` `Progress` `EmptyState` `FileDrop` | Notice: stays, belongs to the page. Toast: something just happened, may offer Undo |
| `CoilBar` `OrderMark` | see below |
| `FloorGauge` | see below |

**CoilBar** draws one run of a `View`. Call `assignStripColors(view.runs)` once per plan and pass the result to all bars; to
compare two plans pass the runs of both together, so that an order keeps its colour. `scaleMm` = widest coil of the list
makes widths comparable. `dense` for long lists. Twelve colours, checked for colour-blindness; orders in one coil share one only
when no other is left. Labels, captions and knife lines say the same without colour.

**FloorGauge** takes `plan`, `floor` and optionally `other`. Use money: `totals.metal_cost` and `totals.metal_floor`. Do not
put `metal_pct` of two plans on one scale: each is a percentage of the metal that plan uses. Add the percentage to the text with
`format` instead, as the gallery does. `floor={null}` when nothing is proven.
