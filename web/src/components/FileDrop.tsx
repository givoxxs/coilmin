import { type DragEvent, useRef, useState } from 'react'
import { useI18n } from '../i18n'
import { Button } from './Button'
import css from './FileDrop.module.css'
import { Notice } from './Notice'

/** Takes one file by button or by dropping it. `types` are extensions like ".xlsx"; wrong or too big files are explained. */
export function FileDrop({ types, maxMb, busy, onFile }: {
  types: readonly string[]
  maxMb: number
  busy?: boolean
  onFile: (file: File) => void
}) {
  const { t } = useI18n()
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  const take = (files: FileList | null) => {
    const file = files?.[0]
    if (!file || busy) return
    const mb = file.size / 1024 / 1024
    const problems = [
      files.length > 1 && t('file.one'),
      !types.some((type) => file.name.toLowerCase().endsWith(type)) &&
        t('file.wrongType', { name: file.name, types: types.join(', ') }),
      mb > maxMb && t('file.tooBig', { name: file.name, size: Math.ceil(mb * 10) / 10, mb: maxMb }),
    ]
    const first = problems.find(Boolean) || null
    setProblem(first)
    if (!first) onFile(file)
  }
  const drag = (inside: boolean) => (e: DragEvent) => {
    e.preventDefault()
    setOver(inside)
  }

  return (
    <div className="stack">
      {/* oxlint-disable-next-line jsx-a11y/no-static-element-interactions -- a drop target; the button does the same by keyboard */}
      <div
        className={`${css.drop} ${over ? css.over : ''}`}
        onDragEnter={drag(true)}
        onDragOver={drag(true)}
        onDragLeave={drag(false)}
        onDrop={(e) => {
          drag(false)(e)
          take(e.dataTransfer.files)
        }}
      >
        <Button icon="upload" busy={busy} onClick={() => input.current?.click()}>
          {t('file.choose')}
        </Button>
        <span>{t('file.drop')}</span>
        <span className={`${css.types} muted small`}>{t('file.types', { types: types.join(', '), mb: maxMb })}</span>
        <input
          ref={input}
          type="file"
          hidden
          accept={types.join(',')}
          onChange={(e) => {
            take(e.target.files)
            e.target.value = '' // so that the same file can be chosen again after it was corrected
          }}
        />
      </div>
      {problem && <Notice tone="problem">{problem}</Notice>}
    </div>
  )
}
