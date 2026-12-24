import type { CoilRow, Settings } from '../../api/types'
import { LinkButton } from '../../components/Button'
import { Notice } from '../../components/Notice'
import { useI18n } from '../../i18n'
import { moneyDoubts } from '../../lib/money'
import { useFormat } from '../../lib/useFormat'
import { hourText } from './rules'

const IDS = 5

/** Stands there for as long as the amounts cannot belong together. `rules` is where they are put right, unless this is the place. */
export function MoneyWarning({ settings, coils, rules }: { settings: Settings; coils: readonly CoilRow[]; rules?: string }) {
  const { t } = useI18n()
  const f = useFormat()
  const doubts = moneyDoubts(settings, coils)
  const inRules = doubts.some((d) => d.code !== 'some') // single coils are put right in their own table
  if (doubts.length === 0) return null
  return (
    <Notice
      tone="warning"
      title={t('rules.money.title')}
      actions={rules && inRules && <LinkButton small href={rules}>{t('rules.money.open')}</LinkButton>}
    >
      {doubts.map((d) => {
        const price = f.price(d.price)
        if (d.code === 'coils') return <p key={d.code}>{t('rules.money.coils', { own: f.price(d.own), price })}</p>
        if (d.code === 'hour') return <p key={d.code}>{t('rules.money.hour', { hour: hourText(d.hour, f), price })}</p>
        const [some, more] = [d.ids.slice(0, IDS).join(', '), d.ids.length - IDS]
        const ids = more > 0 ? t('rules.money.moreIds', { ids: some, count: more }) : some
        return <p key={d.code}>{t('rules.money.some', { count: d.ids.length, price, ids })}</p>
      })}
    </Notice>
  )
}
