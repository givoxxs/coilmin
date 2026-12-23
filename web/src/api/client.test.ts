import { describe, expect, it, vi } from 'vitest'
import { answer, fakeServer, offline, refuse, someBatch } from '../testing/server'
import { api, ApiError, downloads, whenSignedOut } from './client'

const failure = async (call: Promise<unknown>): Promise<ApiError> => {
  const e: unknown = await call.then(() => null, (error: unknown) => error)
  if (!(e instanceof ApiError)) throw new Error(`expected an ApiError, got ${String(e)}`)
  return e
}

describe('api', () => {
  it('sends the revision with a change', async () => {
    const calls = fakeServer({ 'PATCH /batches/b1': () => someBatch({ rev: 8 }) })
    await expect(api.patchBatch('b1', 7, { name: 'New' })).resolves.toMatchObject({ rev: 8 })
    expect(calls[0]?.body).toEqual({ rev: 7, name: 'New' })
  })

  it('keeps ids with odd characters inside their part of the address', async () => {
    const calls = fakeServer({})
    await failure(api.plan('../x?y'))
    expect(calls[0]?.path).toBe('/plans/..%2Fx%3Fy')
    expect(downloads.planCsv('a/b')).toBe('/api/plans/a%2Fb/plan.csv')
  })

  it('turns a refusal into an ApiError with code, status and fields', async () => {
    const fields = [{ path: 'coils.3.width_mm', message: 'too small' }]
    fakeServer({ 'PATCH /batches/b1': () => refuse(422, 'validation_failed', { fields }) })
    const e = await failure(api.patchBatch('b1', 1, {}))
    expect([e.code, e.status, e.fields]).toEqual(['validation_failed', 422, fields])
  })

  it('tells a dead network from a strange answer', async () => {
    fakeServer({ 'GET /lines': () => Promise.reject(offline), 'GET /batches': () => answer(502, { detail: 'proxy' }) })
    expect((await failure(api.lines())).code).toBe('offline')
    expect(await failure(api.batches())).toMatchObject({ code: 'bad_answer', status: 502 })
    vi.stubGlobal('fetch', async () => new Response('<html>Proxy error</html>', { status: 200 }))
    expect((await failure(api.lines())).code).toBe('bad_answer')
  })

  it('reports an expired session, but not a wrong password', async () => {
    const signedOut = vi.fn()
    whenSignedOut(signedOut)
    fakeServer({ 'POST /login': () => refuse(401, 'wrong_password'), 'GET /lines': () => refuse(401, 'login_required') })
    await failure(api.login('nope'))
    expect(signedOut).not.toHaveBeenCalled()
    await failure(api.lines())
    expect(signedOut).toHaveBeenCalledOnce()
    whenSignedOut(() => {})
  })

  it('uploads the file itself next to the options', async () => {
    const calls = fakeServer({ 'POST /import/inspect': () => ({}) })
    await api.inspectImport(new File(['a;b'], 'orders.csv'), 'orders', 'Sheet 2')
    const form = calls[0]?.body as FormData
    expect((form.get('file') as File).name).toBe('orders.csv')
    expect([form.get('kind'), form.get('sheet')]).toEqual(['orders', 'Sheet 2'])
  })
})
