import { useState } from 'react'
import type { Batch, Issue } from '../../api/types'
import { Button } from '../../components/Button'
import { Icon, type IconName } from '../../components/Icon'
import { useI18n } from '../../i18n'
import { scopeOf } from '../plan/scope'
import { groupBy } from '../../lib/groupBy'
import { useFormat } from '../../lib/useFormat'
import css from './Data.module.css'
import type { Sheet } from './fields'

const REASONS = 4
const IDS = 10

type Reason = { text: string; ids: string[] }
type Section = {
  scope: Issue['scope']
  level: Issue['level']
  title: 'data.issues.ordersOut' | 'data.issues.coilsOut' | 'data.issues.ordersWatch' | 'data.issues.coilsWatch' | 'data.issues.coilsIdle'
  icon: IconName
}

const SECTIONS: readonly Section[] = [
  { scope: 'order', level: 'error', title: 'data.issues.ordersOut', icon: 'problem' },
  { scope: 'coil', level: 'error', title: 'data.issues.coilsOut', icon: 'problem' },
  { scope: 'order', level: 'warning', title: 'data.issues.ordersWatch', icon: 'warning' },
  { scope: 'coil', level: 'warning', title: 'data.issues.coilsWatch', icon: 'warning' },
  { scope: 'coil', level: 'info', title: 'data.issues.coilsIdle', icon: 'info' },
]

/** What is wrong with the data, by reason. Every id leads to its row. */
export function IssueSummary({ batch, onJump }: { batch: Batch; onJump: (sheet: Sheet, id: string) => void }) {
  const { t } = useI18n()
  const f = useFormat()
  const [compact] = useState(() => window.matchMedia?.('(max-width: 720px)').matches ?? false)
  const { issues, orders, coils } = batch
  if (orders.length === 0 || coils.length === 0) return null

  const sections = SECTIONS.map((section) => {
    const own = issues.filter((i) => i.scope === section.scope && i.level === section.level)
    const reasons = [...groupBy(own, f.issue)].map(([text, same]): Reason => ({ text, ids: same.map((i) => i.id) }))
    return { ...section, reasons: reasons.toSorted((a, b) => b.ids.length - a.ids.length), ids: new Set(own.map((i) => i.id)) }
  }).filter((section) => section.reasons.length > 0)

  const stopped = sections.some((s) => s.scope === 'order' && s.level === 'error')
  const available = scopeOf(batch)
  const blocked = !available.coils.count || !(available.orders.count + available.stock.count)
  const watched = sections.some((s) => s.level !== 'info')
  return (
    <section className={`panel ${css.issues} ${blocked ? css.stop : watched ? css.watch : ''}`} aria-label={t('data.issues.title')}>
      {!stopped && (
        <p className={css.allGood}>
          <Icon name="check" />
          {t('data.issues.none')}
        </p>
      )}
      {sections.map(({ scope, level, title, icon, reasons, ids }) => {
        const rows = scope === 'order' ? orders : coils
        const kg = rows.reduce((sum, r) => (ids.has(r.id) ? sum + r.weight_kg : sum), 0)
        return (
          <details key={title} open={level !== 'info' && (blocked || !compact)}>
            <summary>
              <span className={level === 'error' && blocked ? css.problem : level !== 'info' ? css.warning : css.quiet}>
                <Icon name={level === 'error' && !blocked ? 'warning' : icon} />
              </span>
              <strong>{t(title, { count: ids.size, all: rows.length })}</strong>
              <span className="muted">{f.weight(kg)}</span>
              <Icon name="down" />
            </summary>
            <Reasons reasons={reasons} onJump={(id) => onJump(scope === 'order' ? 'orders' : 'coils', id)} />
          </details>
        )
      })}
    </section>
  )
}

function Reasons({ reasons, onJump }: { reasons: readonly Reason[]; onJump: (id: string) => void }) {
  const { t } = useI18n()
  const [all, setAll] = useState(false)
  const more = reasons.length - REASONS
  return (
    <ul className={css.reasons}>
      {(all ? reasons : reasons.slice(0, REASONS)).map((reason) => (
        <li key={reason.text}>
          {reason.text} <Ids ids={reason.ids} onJump={onJump} />
        </li>
      ))}
      {more > 0 && !all && (
        <li>
          <Button small look="quiet" onClick={() => setAll(true)}>
            {t('data.issues.moreReasons', { count: more })}
          </Button>
        </li>
      )}
    </ul>
  )
}

function Ids({ ids, onJump }: { ids: readonly string[]; onJump: (id: string) => void }) {
  const { t } = useI18n()
  const [all, setAll] = useState(false)
  const more = ids.length - IDS
  return (
    <span className={css.ids}>
      {(all ? ids : ids.slice(0, IDS)).map((id) => (
        <button key={id} type="button" className={css.link} onClick={() => onJump(id)}>
          {id}
        </button>
      ))}
      {more > 0 && !all && (
        <button type="button" className={css.link} onClick={() => setAll(true)}>
          {t('data.issues.moreIds', { count: more })}
        </button>
      )}
    </span>
  )
}
