import { useMemo } from 'react'
import type { Settings } from '../../api/types'
import { Table } from '../../components/Table'
import { useI18n } from '../../i18n'
import { useFormat } from '../../lib/useFormat'
import { differences } from './differences'

/** Every rule that would change, with the value now and then. Units are those of the surrounding screen. */
export function DifferencesTable({ now, then }: { now: Settings; then: Settings }) {
  const { t } = useI18n()
  const f = useFormat()
  const rows = useMemo(() => differences(now, then, t, f).map((d, n) => ({ ...d, n })), [now, then, t, f])
  if (rows.length === 0) return <p className="muted">{t('rules.same')}</p>
  return (
    <Table
      label={t('rules.differences')}
      rows={rows}
      rowKey={(r) => String(r.n)}
      height={rows.length > 9 ? 320 : undefined}
      columns={[
        { key: 'label', header: t('rules.rule'), width: 110, cell: (r) => r.label },
        { key: 'before', header: t('rules.now'), width: 90, cell: (r) => <span className="muted">{r.before}</span> },
        { key: 'after', header: t('rules.then'), width: 90, cell: (r) => r.after },
      ]}
    />
  )
}
