import type { Lang } from '../api/types'
import { Select } from '../components/Field'
import { useI18n } from '../i18n'
import css from './App.module.css'

const LANGUAGES: { value: Lang; label: string }[] = [
  { value: 'en', label: 'English' },
  { value: 'vi', label: 'Tiếng Việt' },
]

export function LanguageSwitch() {
  const { t, lang, setLang } = useI18n()
  return (
    <Select className={css.language} aria-label={t('nav.language')} value={lang} options={LANGUAGES} onChange={setLang} />
  )
}
