import type { CoilRow, Settings } from '../../api/types'
import { ConfirmDialog } from '../../components/Dialog'
import { useI18n } from '../../i18n'
import { ownPrices } from '../../lib/money'
import { useFormat } from '../../lib/useFormat'
import { type NewPrices, usePriceFields } from './PriceFields'
import { hourText } from './rules'

/** Asks for the two prices of the rules in the new currency, so that no number stays behind that belongs to the old one. */
export function CurrencyDialog({ settings, coils, currency, onChange, onClose }: {
  settings: Settings
  coils: readonly CoilRow[]
  currency: string
  onChange: (change: NewPrices & { currency: string }) => void
  onClose: () => void
}) {
  const { t } = useI18n()
  const f = useFormat() // still the old currency
  const { fields, take } = usePriceFields({ ...settings, currency })
  const priced = ownPrices(coils).length
  return (
    <ConfirmDialog
      open
      width={560}
      title={t('rules.currencyTitle', { currency })}
      confirm={t('rules.currencyNow', { currency })}
      onClose={onClose}
      onConfirm={() => {
        const prices = take()
        if (prices) onChange({ currency, ...prices })
      }}
    >
      <p>
        {t('rules.currencyText', {
          currency,
          price: f.price(settings.price_per_kg),
          hour: hourText(settings.line_cost_per_hour, f),
        })}
      </p>
      {fields}
      {priced > 0 && <p className="muted">{t('rules.currencyCoils', { count: priced })}</p>}
    </ConfirmDialog>
  )
}
