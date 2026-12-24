import { useEffect, useMemo, useRef, useState } from 'react'
import { api, ApiError, type SearchHit } from '../api/client'
import type { Batch } from '../api/types'
import { Button } from '../components/Button'
import { Dialog } from '../components/Dialog'
import { Input } from '../components/Field'
import { Icon } from '../components/Icon'
import { useI18n } from '../i18n'
import { TABS, to } from '../lib/router'
import { fold } from '../lib/searchText'

const PAGE = 50

function* entries(b: Batch): Generator<SearchHit> {
  const base = { batch: b.id, name: b.name }
  yield { ...base, kind: 'batch', id: b.id, label: b.name }
  for (const p of b.plans) yield { ...base, kind: 'plan', id: p.id, label: p.name }
  for (const o of b.orders) yield { ...base, kind: 'orders', id: o.id, label: [o.id, o.customer].filter(Boolean).join(' · ') }
  for (const c of b.coils) yield { ...base, kind: 'coils', id: c.id, label: c.id }
}

function destination(hit: SearchHit) {
  if (hit.kind === 'batch') return to.batch(hit.batch)
  if (hit.kind === 'plan') return to.batch(hit.batch, 'plan', { plan: hit.id })
  return to.batch(hit.batch, 'data', { view: hit.kind, row: hit.id })
}

async function search(query: string, exclude: string | undefined, offset: number, signal: AbortSignal) {
  try {
    return await api.search(query, exclude, offset, signal)
  } catch (e) {
    // Vite can stay open on a previous, non-reloading development API.
    if (!import.meta.env.DEV || !(e instanceof ApiError) || e.status !== 404) throw e
    const hits: SearchHit[] = []
    for (const b of await api.batches(signal)) {
      if (b.id === exclude) continue
      for (const hit of entries(await api.batch(b.id, signal))) {
        if (fold(hit.label).includes(query) && offset-- <= 0) hits.push(hit)
        if (hits.length > PAGE) return hits
      }
    }
    return hits
  }
}

export function BatchFinder({ batch }: { batch?: Batch }) {
  const { lang } = useI18n()
  const [open, show] = useState(false)
  const title = lang === 'vi' ? 'Tìm mọi lô' : 'Search batches'
  useEffect(() => {
    const shortcut = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k' && !document.querySelector('dialog[open]')) {
        e.preventDefault()
        show(true)
      }
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [])
  return <>
    <button className="finder" type="button" aria-label={title} onClick={() => show(true)}>
      <Icon name="search" size={16}/><span>{title}</span><kbd>Ctrl K</kbd>
    </button>
    <Dialog open={open} title={title} onClose={() => show(false)}>
      <Results batch={batch} close={() => show(false)} title={title} />
    </Dialog>
  </>
}

function Results({ batch, close, title }: {
  batch: Batch | undefined; close: () => void; title: string
}) {
  const { lang, t } = useI18n()
  const vi = lang === 'vi'
  const [query, change] = useState('')
  const [page, setPage] = useState(0)
  const [retry, reload] = useState(0)
  const list = useRef<HTMLDivElement>(null)
  const needle = fold(query.trim())
  const local = useMemo(() => {
    if (!batch) return []
    const links = TABS.map(tab => ({ label: t(`tab.${tab}`), href: to.batch(batch.id, tab) }))
      .filter(link => fold(link.label).includes(needle))
    if (needle) {
      for (const row of entries(batch)) {
        if (!fold(row.label).includes(needle)) continue
        const href = destination(row)
        if (row.kind !== 'batch' || !links.some(link => link.href === href)) links.push({ label: row.label, href })
      }
    }
    return links
  }, [batch, needle, t])
  const start = page * PAGE
  const offset = Math.max(0, start - local.length)
  const request = useMemo(() => ({ needle, offset, exclude: batch?.id, retry }), [needle, offset, batch?.id, retry])
  const [response, receive] = useState<{ request: typeof request; hits: SearchHit[] | null }>()
  const remote = !!needle && local.length <= start + PAGE
  useEffect(() => {
    if (!remote) return
    const controller = new AbortController()
    const timer = setTimeout(() => {
      const done = (hits: SearchHit[] | null) => {
        if (!controller.signal.aborted) receive({request, hits})
      }
      search(request.needle, request.exclude, request.offset, controller.signal).then(done, () => done(null))
    }, 200)
    return () => { clearTimeout(timer); controller.abort() }
  }, [request, remote])
  const hits = remote && response?.request === request ? response.hits : undefined
  const names = { batch: t('nav.batches'), plan: t('tab.plan'), orders: t('data.view.orders'), coils: t('data.view.coils') }
  const rows = [
    ...local.slice(start, start + PAGE + 1).map(r => ({ ...r, context: batch?.name })),
    ...(hits ?? []).map(r => ({ label: r.label, href: destination(r), context: r.name + ' · ' + names[r.kind] })),
  ]
  const turn = (n: number) => { setPage(n); list.current?.scrollTo?.(0, 0) }
  return <>
    <Input type="search" aria-label={title} maxLength={200} value={query} onChange={e => {change(e.target.value); turn(0)}}
      placeholder={vi ? 'Tên lô, mã cuộn, đơn hàng, khách hàng, kế hoạch…' : 'Batch, coil, order, customer, plan…'}
      onKeyDown={e => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) list.current?.querySelector('a')?.click() }}/>
    <div ref={list} className="findResults">
      {rows.slice(0, PAGE).map(r => <a key={r.href} aria-label={[r.label, r.context].filter(Boolean).join(" ")} href={r.href} onClick={close}>
        {r.label}<small className="muted">{r.context}</small>
      </a>)}
      {remote && hits === undefined && <span role="status">{t('state.loading')}</span>}
      {hits === null && <Button onClick={() => reload(n => n + 1)}>{t('do.retry')}</Button>}
      {hits && !rows.length && t('data.nothingFound')}
    </div>
    <div className="orderFilters">
      {page > 0 && <Button onClick={() => turn(page - 1)}>{vi ? 'Trang trước' : 'Previous'}</Button>}
      {rows.length > PAGE && <Button onClick={() => turn(page + 1)}>{vi ? 'Trang sau' : 'Next'}</Button>}
    </div>
  </>
}
