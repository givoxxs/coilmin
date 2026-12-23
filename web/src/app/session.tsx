import { createContext, useContext } from 'react'
import type { Session } from '../api/types'

export const SessionContext = createContext<Session | null>(null)

/** Version, upload limits and whether people have to sign in. */
export function useSession(): Session {
  const session = useContext(SessionContext)
  if (!session) throw new Error('useSession outside the signed-in part of the application')
  return session
}
