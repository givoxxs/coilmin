import type { Lang } from '../api/types'
import { Select } from '../components/Field'
import { useI18n } from '../i18n'
import css from './App.module.css'

const LANGUAGES: { value: Lang | 'dual'; label: string }[] = [
  { value: 'en', label: 'English' },
  { value: 'vi', label: 'Tiếng Việt' },
  { value: 'dual', label: 'Tiếng Việt + EN' },
]

export function LanguageSwitch() {
  const { t, mode, setLang } = useI18n()
  return (
    <Select className={css.language} aria-label={t('nav.language')} value={mode} options={LANGUAGES} onChange={setLang} />
  )
}
