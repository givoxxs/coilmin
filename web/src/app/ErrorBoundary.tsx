import { Component, type ReactNode } from 'react'
import { Button } from '../components/Button'
import { Notice } from '../components/Notice'
import { useI18n } from '../i18n'

/** A bug in one screen shows a message instead of an empty window. `key` it by address so that leaving the screen helps. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false }

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true }
  }

  override render(): ReactNode {
    return this.state.failed ? <Failed /> : this.props.children
  }
}

function Failed() {
  const { t } = useI18n()
  return (
    <Notice
      tone="problem"
      title={t('error.screen')}
      actions={<Button onClick={() => location.reload()}>{t('error.reload')}</Button>}
    >
      {t('error.screenText')}
    </Notice>
  )
}
