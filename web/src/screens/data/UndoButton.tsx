import { Button } from '../../components/Button'
import { useI18n } from '../../i18n'
import css from './Data.module.css'
import type { Changes } from './history'

/** Takes back the last change and says which one that is. */
export function UndoButton({ changes }: { changes: Changes }) {
  const { t } = useI18n()
  const { last, undo } = changes
  return (
    <span className={css.undo}>
      <Button icon="undo" disabled={!last} onClick={() => undo()}>
        {t('do.undo')}
      </Button>
      {last && <span className="muted small" title={last.text}>{last.text}</span>}
    </span>
  )
}
