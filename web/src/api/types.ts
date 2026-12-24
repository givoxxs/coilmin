// The HTTP contract of docs/API.md section 2 and engine/coilmin/{domain,view,advisor}.py, field for field.
// Widths are millimetres, weights kilograms, money the plain currency of the batch.

export type WidthUnit = 'mm' | 'in'
export type WeightUnit = 'kg' | 't' | 'lb'
export type Lang = 'en' | 'vi'

export type Band = {
  max_thickness_mm: number | null // null only in the last band: everything thicker
  edge_trim_mm: number
  max_cuts: number
  min_strip_mm: number
}

export type Substitution = { order_grade: string; coil_grade: string }

export type Settings = {
  name: string
  currency: string
  width_unit: WidthUnit
  weight_unit: WeightUnit
  bands: Band[]
  max_coil_width_mm: number
  max_edge_mm: number | null
  max_runs_per_coil: number
  thickness_tolerance_mm: number
  substitutions: Substitution[]
  density_g_cm3: number
  head_tail_m: number
  price_per_kg: number
  scrap_value_pct: number
  keep_remnants: boolean
  remnant_min_mm: number
  remnant_min_kg: number
  remnant_value_pct: number
  allow_partial: boolean
  partial_min_run_kg: number
  partial_min_return_kg: number
  return_cost_pct: number
  setup_minutes: number
  handling_minutes: number
  line_cost_per_hour: number
  under_pct: number
  over_pct: number
  small_order_kg: number
  small_under_pct: number
  small_over_pct: number
  shortage_factor: number
  stock_strip_cost_pct: number
}

export type CoilRow = {
  id: string
  grade: string
  thickness_mm: number
  width_mm: number
  weight_kg: number
  price_per_kg: number | null
  edge_trim_mm: number | null
  finish: string
  location: string
}

export type OrderKind = 'order' | 'stock'
export type Priority = 'must' | 'normal' | 'low'

export type OrderRow = {
  id: string
  customer: string
  grade: string
  thickness_mm: number
  width_mm: number
  weight_kg: number
  under_pct: number | null
  over_pct: number | null
  min_strip_kg: number | null
  max_strip_kg: number | null
  finish: string
  due: string | null // yyyy-mm-dd
  kind: OrderKind
  priority: Priority
}

export type StripCount = { order: string; count: number }

export type RunRow = {
  coil: string
  strips: StripCount[]
  consumed_kg: number | null // null: the whole coil
  keep_remnant: boolean
}

export type Constraints = {
  forbidden: { coil: string; order: string }[]
  skip_coils: string[]
  skip_orders: string[]
}

export type IssueCode =
  | 'coil_too_thick'
  | 'coil_too_wide'
  | 'coil_all_edge'
  | 'coil_all_head'
  | 'coil_no_order'
  | 'order_no_grade'
  | 'order_no_gauge'
  | 'order_no_finish'
  | 'order_too_narrow'
  | 'order_too_wide'
  | 'order_strip_too_heavy'
  | 'order_all_forbidden'
  | 'order_coils_aside'
  | 'order_short_metal'

export type Params = Record<string, string | number>

export type Issue = {
  level: 'error' | 'warning' | 'info'
  scope: 'coil' | 'order'
  id: string
  code: IssueCode
  message: string
  params: Params
}

// --- the picture of a plan, engine/coilmin/view.py ---

export type PieceKind = 'edge' | 'strip' | 'remnant' | 'scrap'

export type Piece = {
  kind: PieceKind
  width_mm: number
  from_mm: number
  to_mm: number
  kg: number // over the whole consumed length
  order?: string // strips only
  coil_kg?: number // strips only: weight of one finished strip coil
}

export type ViewRun = {
  n: number
  coil: string
  grade: string
  thickness_mm: number
  width_mm: number
  location: string
  gross_kg: number
  coil_kg: number // without head and tail
  consumed_kg: number
  rest_kg: number
  whole: boolean
  keep_remnant: boolean
  segments: number // cut across into this many equal lengths
  setup: number
  strips: StripCount[]
  slots: number
  max_strips: number
  pieces: Piece[]
  metal_cost: number
  handling_cost: number
  head_tail_cost?: number // missing in plans stored before it was counted on its own
}

export type OrderState = 'stock' | 'none' | 'short' | 'over' | 'ok'

export type ViewOrder = {
  id: string
  customer: string
  grade: string
  thickness_mm: number
  width_mm: number
  due: string | null
  kind: OrderKind
  priority: Priority
  target_kg: number
  min_kg: number
  max_kg: number
  delivered_kg: number
  short_kg: number
  strip_coils: number
  runs: number[]
  state: OrderState
  cost: number
}

export type CostPart = 'trim' | 'remnant' | 'stock_strips' | 'returned' | 'shortage' | 'head_tail' | 'handling' | 'setup'

export type Totals = {
  metal_cost: number
  total_cost: number
  metal_value: number
  metal_pct: number | null // null: the plan uses no metal
  /** In plans stored earlier `head_tail` is missing and `handling` contains it. It is never part of `metal_cost`. */
  breakdown: Record<Exclude<CostPart, 'head_tail'>, number> & { head_tail?: number }
  // the floors are missing when nothing has been proven for this data yet
  metal_floor?: number
  metal_floor_pct?: number | null
  total_floor?: number
  coils: number
  setups: number
  consumed_kg: number
  delivered_kg: number
  stock_strips_kg: number
  trim_kg: number
  remnant_kg: number
  returned_kg: number
  head_tail_kg?: number // cut off and scrapped once per run; missing like `head_tail`
  orders_short: number
  short_kg: number
}

export type RuleCode = 'R1' | 'R2' | 'R3' | 'R4' | 'R5' | 'R6' | 'R7' | 'R8' | 'R9'

export type Problem = { code: RuleCode; where: string; message: string }

export type View = {
  currency: string
  runs: ViewRun[]
  orders: ViewOrder[]
  problems: Problem[]
  totals: Totals
}

// --- HTTP ---

export type Limits = { upload_mb: number; rows: number; max_seconds: number }
export type Session = { auth_required: boolean; signed_in: boolean; version: string; limits: Limits }

export type Line = { id: string; settings: Settings }

export type BatchSummary = {
  id: string
  name: string
  created_at: string
  updated_at: string
  sample: boolean
  coils: number
  orders: number
  grades: string[]
  running_job: string | null
  plans: number
  /** The newest plan that breaks no rule. Only when all break some it is one of those: `feasible` is false and the loss means nothing. */
  latest: { plan_id: string; feasible: boolean; metal_pct: number | null; metal_floor_pct: number | null; orders_short: number } | null
}

export type StopReason = 'time' | 'user' | 'proven' | 'settled' | 'stalled' | 'broken'

export type PlanSummary = {
  id: string
  name: string
  kind: 'search' | 'edited'
  created_at: string
  stale: boolean // data or rules changed since
  stopped: StopReason | null
  seconds: number | null
  feasible: boolean
  /** What the independent checker said: true or false; null when it was not asked (broken rules) or could not run. */
  verified: boolean | null
  totals: Totals
}

export type Batch = {
  id: string
  name: string
  rev: number
  created_at: string
  updated_at: string
  sample: boolean
  settings: Settings
  coils: CoilRow[]
  orders: OrderRow[]
  constraints: Constraints
  actual: RunRow[]
  issues: Issue[]
  plans: PlanSummary[]
  running_job: string | null
}

/** The fields a user may change; each one is replaced as a whole. */
export type BatchPatch = Partial<Pick<Batch, 'name' | 'settings' | 'coils' | 'orders' | 'constraints' | 'actual'>>

/** An order without a usable coil is not in the view; `order` is what it was when the plan was made. */
export type PlanIssue = Issue & { order?: OrderRow }

export type Plan = PlanSummary & {
  batch_id: string
  runs: RunRow[]
  view: View
  issues: PlanIssue[]
  groups: { all: number; settled: number } | null
  width_unit: WidthUnit
  weight_unit: WeightUnit
}

export type RunProblem = { run: number; code: string; message: string; params: Params }

export type Check = { feasible: boolean; view: View; run_problems: RunProblem[]; issues: Issue[] }

export type Job = {
  id: string
  batch_id: string
  state: 'queued' | 'running' | 'done' | 'failed'
  seconds: number
  started_at: string | null
  plan_id: string | null
  error: { code: string; message: string } | null
}

export type JobPhase = 'start' | 'floor' | 'build' | 'improve' | 'done'

export type JobEvent =
  | { type: 'queued'; position: number }
  | { type: 'started'; seconds: number }
  | { type: 'progress'; seconds: number; phase: JobPhase; cost: number | null; floor: number } // total cost, currency
  | { type: 'result'; plan_id: string; stopped: StopReason }
  | { type: 'error'; code: string; message: string }

export type AdviceWidth = { width_mm: number; loss_pct: number; in_stock: boolean }

export type Advice = {
  grade: string
  thickness_mm: number
  orders: number
  weight_kg: number
  // the part of these orders that no coil in stock fits today
  unserved_orders: number
  unserved_kg: number
  // more orders of this material, which the line cannot make at any coil width
  left_out_orders: number
  left_out_kg: number
  stock_widths_mm: number[] // empty: nothing of this material is in stock
  widths: AdviceWidth[]
  skipped: number // widths not worked out because time was short
  best: AdviceWidth[]
}

// --- import ---

export type ImportKind = 'coils' | 'orders' | 'actual'
export type PriceUnit = WeightUnit | 'cwt'
export type DateOrder = 'ymd' | 'dmy' | 'mdy'

type FileUnits = {
  width_unit: WidthUnit
  thickness_unit: WidthUnit
  weight_unit: WeightUnit
  price_unit: PriceUnit
  decimal: '.' | ','
  date_order: DateOrder
}

export type Inspection = FileUnits & {
  sheets: string[]
  sheet: string | null
  header_row: number // 1-based
  /** `currency` is a code or "$" and only means something for the price. */
  columns: { index: number; name: string; samples: string[]; currency: string | null }[]
  rows: number
  mapping: Record<string, number | null>
  fields: { name: string; required: boolean }[]
  guessed_from: 'header' | 'samples' | 'default'
  /** What is not certain and should be checked, each with the names of the columns concerned. */
  doubts: { code: 'columns' | 'units' | 'decimal' | 'dates' | 'short_ton' | 'not_used'; columns: string[] }[]
}

export type ReadOptions<K extends ImportKind = ImportKind> = FileUnits & {
  kind: K
  sheet: string | null
  header_row: number
  mapping: Record<string, number | null>
}

export type ImportRow = { coils: CoilRow; orders: OrderRow; actual: RunRow }

export type ReadError = {
  row: number
  column: string
  code: string
  message: string
  value: string
  params: Params
}

export type ReadResult<K extends ImportKind = ImportKind> = {
  rows: ImportRow[K][]
  count: number
  skipped_blank: number
  skipped_totals: { row: number; text: string }[]
  hidden_rows: number // imported although a filter hides them in the file
  errors: ReadError[]
}
