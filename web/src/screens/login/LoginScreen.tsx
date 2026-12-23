import { type FormEvent, useState } from 'react'
import { api } from '../../api/client'
import { LanguageSwitch } from '../../app/LanguageSwitch'
import { Button } from '../../components/Button'
import { Field, Input } from '../../components/Field'
import { useI18n } from '../../i18n'
import { errorText } from '../../i18n/describe'
import { useTitle } from '../../lib/useTitle'
import css from './LoginScreen.module.css'

export function LoginScreen({ onSignedIn }: { onSignedIn: () => void }) {
  const { t } = useI18n()
  useTitle('')
  return (
    <div className={`panel ${css.box}`}>
      <div className={css.top}>
        <h1>{t('login.title')}</h1>
        <LanguageSwitch />
      </div>
      <LoginForm onSignedIn={onSignedIn} />
    </div>
  )
}

export function LoginForm({ onSignedIn }: { onSignedIn: () => void }) {
  const { t, lang } = useI18n()
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (busy) return
    if (!password) {
      setError(t('input.required'))
      return
    }
    setBusy(true)
    try {
      await api.login(password)
      onSignedIn()
    } catch (failure) {
      setError(errorText(failure, lang))
      setPassword('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="stack" onSubmit={submit} noValidate>
      <Field label={t('login.password')} hint={t('login.hint')} error={error}>
        {(control) => (
          <Input
            {...control}
            type="password"
            autoComplete="current-password"
            // oxlint-disable-next-line jsx-a11y/no-autofocus -- the only thing to do on this page
            autoFocus
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        )}
      </Field>
      <div>
        <Button type="submit" look="primary" busy={busy}>
          {t('login.submit')}
        </Button>
      </div>
    </form>
  )
}
