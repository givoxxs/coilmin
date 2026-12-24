import type { ImportKind } from '../../api/types'
import { Button } from '../../components/Button'
import { Notice } from '../../components/Notice'
import { useI18n } from '../../i18n'
import type { Changes } from './history'
import css from './LeftOutRows.module.css'

/**
 * Which rows of an imported file are still missing, until somebody closes it, takes the import back or repeats it.
 * `kind`: only of this list. On paper it stands without its buttons.
 */
export function LeftOutRows({ changes, kind }: { changes: Changes; kind?: ImportKind }) {
  const { t } = useI18n()
  const { leftOut, has, undo, close } = changes
  return leftOut.filter((note) => kind === undefined || note.kind === kind).map((note) => (
    <Notice key={note.id} tone="warning" onDismiss={() => close(note)}>
      <div className={css.line}>
        <span>{note.text}</span>
        {has(note.step) && (
          <Button small className="no-print" onClick={() => undo(note.step)}>
            {t('do.undo')}
          </Button>
        )}
      </div>
    </Notice>
  ))
}
