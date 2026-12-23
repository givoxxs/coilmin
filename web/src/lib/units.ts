import type { Lang, Settings, WeightUnit, WidthUnit } from '../api/types'

export const MM_PER_IN = 25.4
export const KG_PER_LB = 0.45359237

const WIDTH: Record<WidthUnit, number> = { mm: 1, in: MM_PER_IN }
const WEIGHT: Record<WeightUnit, number> = { kg: 1, t: 1000, lb: KG_PER_LB }

/** What the user wants to see. Everything stored and sent stays in mm, kg and plain currency. */
export type Units = { width: WidthUnit; weight: WeightUnit; currency: string }

export function unitsOf(settings: Pick<Settings, 'width_unit' | 'weight_unit' | 'currency'>): Units {
  return { width: settings.width_unit, weight: settings.weight_unit, currency: settings.currency }
}

export const mmTo = (mm: number, unit: WidthUnit): number => mm / WIDTH[unit]
export const toMm = (value: number, unit: WidthUnit): number => clean(value * WIDTH[unit])
export const kgTo = (kg: number, unit: WeightUnit): number => kg / WEIGHT[unit]
export const toKg = (value: number, unit: WeightUnit): number => clean(value * WEIGHT[unit])
/** Prices are per weight: 1.10 per kg is 1100 per t. */
export const pricePer = (perKg: number, unit: WeightUnit): number => perKg * WEIGHT[unit]
export const toPricePerKg = (price: number, unit: WeightUnit): number => clean(price / WEIGHT[unit])

/** Takes the binary dust off a conversion (5.0625 in is 128.5875 mm, not 128.58749999999998). */
function clean(value: number): number {
  return Number(value.toPrecision(12))
}

export const LOCALE: Record<Lang, string> = { en: 'en-US', vi: 'vi-VN' }
