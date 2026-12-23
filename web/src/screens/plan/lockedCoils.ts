import { downloads } from '../../api/client'

/**
 * Number of coils the search had to leave as they were. Only the certificate says so, and it matters: the floor of such a
 * plan speaks about plans that keep these coils, not about all plans.
 */
export async function lockedCoils(plan: string, signal: AbortSignal): Promise<number> {
  const response = await fetch(downloads.certificateJson(plan), { signal })
  if (!response.ok) return 0
  const certificate = (await response.json()) as { coils?: { locked?: boolean }[] }
  return certificate.coils?.filter((c) => c.locked).length ?? 0
}
