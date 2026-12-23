import { render, type RenderResult } from '@testing-library/react'
import type { ReactNode } from 'react'
import type { Lang, Settings } from '../api/types'
import { ToastProvider } from '../components/Toast'
import { I18nProvider } from '../i18n'
import { UnitsProvider } from '../lib/useFormat'

type UnitSettings = Pick<Settings, 'width_unit' | 'weight_unit' | 'currency'>

export const METRIC: UnitSettings = { width_unit: 'mm', weight_unit: 'kg', currency: 'EUR' }
export const INCH: UnitSettings = { width_unit: 'in', weight_unit: 'lb', currency: 'USD' }

/** Renders with everything a component of a batch tab has around it. */
export function show(ui: ReactNode, { lang = 'en', units = METRIC }: { lang?: Lang; units?: UnitSettings } = {}): RenderResult {
  const around = ({ children }: { children: ReactNode }) => (
    <I18nProvider lang={lang}>
      <ToastProvider>
        <UnitsProvider settings={units}>{children}</UnitsProvider>
      </ToastProvider>
    </I18nProvider>
  )
  return render(ui, { wrapper: around })
}
