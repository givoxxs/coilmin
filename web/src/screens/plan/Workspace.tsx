import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Batch, Issue } from '../../api/types'
import { Button } from '../../components/Button'
import { useI18n } from '../../i18n'
import { assignStripColors } from '../../lib/stripColors'
import { useFormat } from '../../lib/useFormat'
import { isFlag, usePreference } from '../../lib/usePreference'
import { AddRunDialog } from './AddRunDialog'
import { DraftBar } from './DraftBar'
import { addRun, reuse } from './edits'
import { type InRun, OrderPanel } from './OrderPanel'
import { type RunActions, runAnchor, RunCard } from './RunCard'
import { RunDetail } from './RunDetail'
import { groupRuns, runItems } from './runGroups'
import type { Draft, Priced } from './useDraft'
import css from './Workspace.module.css'

export type Locks = { coils: ReadonlySet<string>; toggle: (coil: string, locked: boolean) => void }

/**
 * The runs as coils drawn to scale beside the orders they serve. Choosing an order shows its strips, opening a run shows
 * its orders and lets it be changed; every change is priced by the server.
 */
export function Workspace({ batch, saved, draft, children, left = [], locks, onForbid, saveLabel, onSave, saveUnknown = false, tools }: {
  batch: Batch
  saved: Priced // the runs without changes
  draft: Draft
  children?: ReactNode
  left?: readonly Issue[]
  locks?: Locks
  onForbid?: (coil: string, order: string) => void
  saveLabel: string
  onSave: () => void
  saveUnknown?: boolean // runs whose coil or orders are not in the data may be saved as well
  tools?: ReactNode
}) {
  const { t, lang } = useI18n()
  const [zoom, setZoom] = usePreference('zoomStrips', false, isFlag)
  const f = useFormat()
  const [picked, setPicked] = useState<string | null>(null)
  const [opened, setOpened] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const jumpTo = useRef<string | null>(null)

  // the same objects as before for all runs a change has not touched: only the others are drawn again
  const priced = useMemo(
    () => (draft.priced ? { ...draft.priced, runs: reuse(saved.runs, draft.priced.runs) } : saved),
    [draft.priced, saved],
  )
  // from the unchanged plan: an order keeps its colour while the plan is being changed. Orders without a strip get one
  // too, for the moment somebody adds them by hand
  const colors = useMemo(
    () => assignStripColors([...saved.runs.values(), ...batch.orders.map(({ id }) => ({ strips: [{ order: id, count: 1 }] }))]),
    [saved.runs, batch.orders],
  )
  const coils = useMemo(() => new Map(batch.coils.map((c) => [c.id, c])), [batch.coils])
  const orders = useMemo(() => new Map(priced.orders.map((o) => [o.id, o])), [priced.orders])
  // from the unchanged plan, so that a change does not hand every card a new list
  const customers = useMemo(
    () => new Map([...saved.orders, ...batch.orders].map((o) => [o.id, o] as const)),
    [saved.orders, batch.orders],
  )
  const items = useMemo(() => runItems(draft.runs, priced, coils, draft.changed), [draft.runs, priced, coils, draft.changed])
  const groups = useMemo(() => groupRuns(items), [items])
  const scaleMm = Math.max(1, ...items.map((i) => i.run?.width_mm ?? i.coil?.width_mm ?? 0))

  const toggleLock = locks?.toggle
  const actions = useMemo<RunActions>(
    () => ({
      open: (key) => setOpened((old) => (old === key ? null : key)),
      pick: (order) => setPicked((old) => (old === order ? null : order)),
      lock: toggleLock,
    }),
    [toggleLock],
  )

  const openItem = items.find((i) => i.row.key === opened)
  const inRun = useMemo<InRun | null>(
    () =>
      openItem
        ? {
            name: openItem.run ? String(openItem.run.n) : openItem.row.coil,
            orders: new Set(openItem.row.strips.map((s) => s.order)),
          }
        : null,
    [openItem],
  )

  useEffect(() => {
    if (jumpTo.current === null) return
    document.getElementById(runAnchor(jumpTo.current))?.scrollIntoView({ block: 'center' })
    jumpTo.current = null
  })
  const jump = useCallback(
    (n: number) => {
      const key = [...priced.runs].find(([, run]) => run.n === n)?.[0]
      if (!key) return
      document.getElementById(runAnchor(key))?.scrollIntoView({ block: 'center' })
    },
    [priced.runs],
  )

  return (
    <>
      <div className={css.columns} data-zoom={zoom}>
        <section className={css.runs} aria-label={t('plan.runs.title')}>
          <div className={css.head}>
            <h2>{t('plan.runs.title')}</h2>
            <span className="muted">
              {t('count.runs', { count: items.length })}, {t('count.setups', { count: priced.totals.setups })}
            </span>
            <div className={css.tools}>
              <details className="termHelp">
                <summary>{lang === 'vi' ? 'Thuật ngữ' : 'Glossary'}</summary>
                <div>
                  <p><strong>{t('plan.runs.setup')}</strong>: {lang === 'vi' ? 'cách bố trí dao để cắt ra các khổ băng cần có.' : 'knife layout for the required strip widths.'}</p>
                  <p><strong>{t('data.col.run')}</strong>: {lang === 'vi' ? 'một lần đưa cuộn qua máy. Nhiều lần xả có thể dùng chung một bộ dao.' : 'one pass of a coil. Several runs can share a setup.'}</p>
                </div>
              </details>
              <Button small aria-pressed={zoom} onClick={() => setZoom(!zoom)}>{zoom ? (lang === 'vi' ? 'Thu gọn' : 'Collapse') : (lang === 'vi' ? 'Phóng to sơ đồ' : 'Zoom strips')}</Button>
              {tools}
              <Button small icon="plus" onClick={() => setAdding(true)}>
                {t('plan.runs.add')}
              </Button>
            </div>
          </div>
          {items.length === 0 && <p className={`panel muted ${css.none}`}>{t('plan.runs.none')}</p>}
          <div>
            {groups.map((group) => (
              <section key={group.key} className={css.group}>
                <h3>
                  {group.grade} {group.thickness_mm !== null && f.thickness(group.thickness_mm)}
                  <span className="muted small">
                    {[
                      t('count.runs', { count: group.runs }),
                      t('count.setups', { count: group.setups.length }),
                      f.weight(group.kg),
                      group.loss !== null && t('plan.runs.loss', { money: f.money(group.loss) }),
                    ]
                      .filter(Boolean)
                      .join(', ')}
                  </span>
                </h3>
                <div className={`panel ${css.setups}`}>
                  {group.setups.map((setup) => (
                    <div key={setup[0]?.row.key} className={css.setup}>
                      <div className={css.setupName} title={lang === 'vi' ? 'Các lần xả trong nhóm này dùng chung một bộ dao.' : 'Runs in this group share a knife layout.'}>
                        {setup[0]?.run && (
                          <>
                            <span className="small">{t('plan.runs.setup')}</span>
                            <strong>{setup[0].run.setup}</strong>
                          </>
                        )}
                      </div>
                      <div className={css.cards}>
                        {setup.map(({ row, run, coil, changed, problems }) => (
                          <RunCard
                            key={row.key}
                            {...{ row, run, coil, changed, problems, colors, scaleMm, customers, actions }}
                            settings={batch.settings}
                            locked={locks?.coils.has(row.coil) ?? false}
                            picked={picked !== null && row.strips.some((s) => s.order === picked) ? picked : null}
                          >
                            {row.key === opened && (
                              <RunDetail
                                {...{ row, run, coil, batch, orders, colors, onForbid }}
                                edit={draft.edit}
                              />
                            )}
                          </RunCard>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            ))}
          </div>
        </section>
        <OrderPanel
          orders={priced.orders}
          colors={colors}
          settings={batch.settings}
          picked={picked}
          onPick={setPicked}
          onJump={jump}
          inRun={inRun}
          onAll={() => setOpened(null)}
          broken={priced.broken.byOrder}
          left={left}
        />
      </div>
      {children}
      {draft.active && <DraftBar {...{ draft, saveLabel, onSave, saveUnknown }} settings={batch.settings} />}
      {adding && (
        <AddRunDialog
          batch={batch}
          runs={draft.runs}
          onClose={() => setAdding(false)}
          onChoose={(coil) => {
            const { key } = addRun(draft.runs, coil)
            draft.edit((runs) => addRun(runs, coil).runs)
            setAdding(false)
            setOpened(key)
            jumpTo.current = key
          }}
        />
      )}
    </>
  )
}
