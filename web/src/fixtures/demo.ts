import type { Issue, Settings, View } from '../api/types'
import data from './demo.json'

/**
 * Real output of the planner (view.py) for the metric demo data in EUR: the plan it found and the one made by hand.
 * For tests and the gallery; not part of the built application.
 */
export const demo = data as unknown as { settings: Settings; plan: View; hand: View; issues: Issue[] }
