import type { ReactNode } from 'react'
import { useI18n } from '../i18n'
import { IconButton } from './Button'
import { Icon, type IconName } from './Icon'
import css from './Notice.module.css'

export type Tone = 'info' | 'warning' | 'problem' | 'done'

const MARK: Record<Tone, IconName> = { info: 'info', warning: 'warning', problem: 'problem', done: 'check' }

/** A message that stays on the page. Problems are read out at once by screen readers. */
export function Notice({ tone = 'info', title, children, actions, onDismiss }: {
  tone?: Tone
  title?: string
  children?: ReactNode
  actions?: ReactNode
  onDismiss?: () => void
}) {
  const { t } = useI18n()
  return (
    <div className={`${css.notice} ${tone === 'info' ? '' : css[tone]}`} role={tone === 'problem' ? 'alert' : 'status'}>
      <span className={css.mark}>
        <Icon name={MARK[tone]} />
      </span>
      <div>
        {title && <div className={css.title}>{title}</div>}
        {children}
        {actions && <div className={css.actions}>{actions}</div>}
      </div>
      {onDismiss && <IconButton icon="close" label={t('do.dismiss')} small className="no-print" onClick={onDismiss} />}
    </div>
  )
}
