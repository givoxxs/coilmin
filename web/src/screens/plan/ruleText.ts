import type { Problem, Settings } from '../../api/types'
import type { Translate } from '../../i18n'
import type { Format } from '../../lib/useFormat'

type Limits = Pick<Settings, 'remnant_min_mm' | 'remnant_min_kg' | 'partial_min_run_kg' | 'partial_min_return_kg'>

/**
 * A broken rule with its amount: "The strips are 12 mm too wide for this coil." The planner puts the amounts into its
 * English message (engine/coilmin/evaluate.py); a message this does not know gets the general text of the rule.
 */
export function ruleText({ code, message }: Problem, limits: Limits, t: Translate, f: Format): string {
  const [first = '', second = ''] = message.match(/\d+/g) ?? []
  const order = /\border (.+?) (?:is|are) /.exec(message)?.[1] ?? ''
  switch (code) {
    case 'R2':
      return order ? t('plan.rule.order', { order }) : t('rule.R2')
    case 'R3':
      return first ? t('plan.rule.wide', { width: f.width(Math.max(0.01, Number(first) / 1e6)) }) : t('rule.R3')
    case 'R4':
      return second ? t('plan.rule.strips', { count: first, most: second }) : t('rule.R4')
    case 'R5':
      if (message.includes('narrow')) return t('plan.rule.narrow', { width: f.width(limits.remnant_min_mm) })
      if (message.includes('light')) return t('plan.rule.light', { weight: f.weight(limits.remnant_min_kg) })
      return t('rule.R5')
    case 'R6':
      if (second) return t('plan.rule.often', { count: first, most: second })
      return message.includes('more metal') ? t('plan.rule.empty') : t('rule.R6')
    case 'R7':
      if (message.includes('switched off')) return t('plan.rule.whole')
      if (message.includes('rest')) return t('plan.rule.rest', { weight: f.weight(limits.partial_min_return_kg) })
      if (message.includes('short')) return t('plan.rule.short', { weight: f.weight(limits.partial_min_run_kg) })
      return t('rule.R7')
    case 'R8':
      return first ? t('plan.rule.over', { weight: f.weight(Math.max(0.1, Number(first) / 1000)) }) : t('rule.R8')
    case 'R9':
      if (order && message.includes('heavier')) return t('plan.rule.heavy', { order })
      if (order && message.includes('lighter')) return t('plan.rule.thin', { order })
      return t('rule.R9')
    default:
      return t('rule.R1')
  }
}
