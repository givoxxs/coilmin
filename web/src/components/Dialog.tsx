import { type ReactNode, useId, useLayoutEffect, useRef, useState } from 'react'
import { useI18n } from '../i18n'
import { errorText } from '../i18n/describe'
import { Button, IconButton } from './Button'
import css from './Dialog.module.css'
import { Notice } from './Notice'

const FOCUSABLE = 'input, select, textarea, button, a[href]'

export type DialogProps = {
  open: boolean
  title: string
  /** Leave it out only when there is no way around the dialog; then it has no close button either. */
  onClose?: () => void
  children: ReactNode
  /** Buttons, the main one last. */
  footer?: ReactNode
  width?: number
}

/**
 * A native modal dialog. The first control in it gets the focus (or the one marked `data-autofocus`), Escape and the
 * close button call `onClose`, and closing puts the focus back where it was. A click beside it does nothing, so a
 * half-filled form is not lost by accident.
 */
export function Dialog({ open, ...rest }: DialogProps) {
  return open ? <OpenDialog {...rest} /> : null
}

function OpenDialog({ title, onClose, children, footer, width = 480 }: Omit<DialogProps, 'open'>) {
  const { t } = useI18n()
  const id = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const body = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const element = dialog.current
    if (!element) return undefined
    const before = document.activeElement
    element.showModal()
    const first =
      element.querySelector<HTMLElement>('[data-autofocus]') ?? body.current?.querySelector<HTMLElement>(FOCUSABLE)
    first?.focus()
    return () => {
      element.close()
      if (before instanceof HTMLElement && before.isConnected) before.focus()
    }
  }, [])

  return (
    <dialog
      ref={dialog}
      className={css.dialog}
      style={{ ['--dialog-width' as string]: `${width}px` }}
      aria-labelledby={id}
      onCancel={(e) => {
        if (e.target !== dialog.current) return // a file picker inside also fires "cancel"
        e.preventDefault()
        onClose?.()
      }}
    >
      <div className={css.layout}>
        <div className={css.head}>
          <h2 id={id}>{title}</h2>
          {onClose && <IconButton icon="close" label={t('do.close')} small onClick={onClose} />}
        </div>
        <div ref={body} className={css.body}>
          {children}
        </div>
        {footer && <div className={css.foot}>{footer}</div>}
      </div>
    </dialog>
  )
}

/**
 * Asks before something that cannot be undone. Say in `children` what exactly will be lost and name the action in
 * `confirm` ("Delete batch", never "OK"). If `onConfirm` fails, the reason shows here and the dialog stays open.
 */
export function ConfirmDialog({ open, title, confirm, danger, disabled, width, onConfirm, onClose, children }: {
  open: boolean
  title: string
  confirm: string
  danger?: boolean
  disabled?: boolean // as long as there is nothing to confirm; `children` must say why
  width?: number
  onConfirm: () => void | Promise<unknown>
  onClose: () => void
  children: ReactNode
}) {
  const { t, lang } = useI18n()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)

  const close = () => {
    setError(null)
    onClose()
  }
  const run = async () => {
    setBusy(true)
    setError(null)
    try {
      await onConfirm()
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      open={open}
      title={title}
      width={width}
      onClose={close}
      footer={
        <>
          <Button onClick={close} data-autofocus={danger}>
            {t('do.cancel')}
          </Button>
          <Button look={danger ? 'danger' : 'primary'} className={danger ? css.delete : undefined} busy={busy} disabled={disabled} onClick={run} data-autofocus={!danger}>
            {confirm}
          </Button>
        </>
      }
    >
      <div className="stack">
        {children}
        {error !== null && <Notice tone="problem">{errorText(error, lang)}</Notice>}
      </div>
    </Dialog>
  )
}
