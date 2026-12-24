import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../../api/client'
import { followJob } from '../../api/jobEvents'
import type { Job, JobEvent } from '../../api/types'
import { Button } from '../../components/Button'
import { Notice } from '../../components/Notice'
import { Progress } from '../../components/Progress'
import { useToast } from '../../components/Toast'
import { useI18n } from '../../i18n'
import { errorText } from '../../i18n/describe'
import { scaleFor } from '../../lib/gaugeLayout'
import { useFormat } from '../../lib/useFormat'
import { ChartFrame, type Scales } from './ChartFrame'
import css from './LiveSearch.module.css'
import { addEvent, NO_TRACK, type Point, startOf, steps, topOf, type Track } from './liveTrack'

export type JobEnd = { plan: string } | { error: { code: string; message: string } }

/** A running search: what it has found so far, and the button to end it early. */
export function LiveSearch({ job, onEnd }: { job: string; onEnd: (end: JobEnd) => void }) {
  const { t, lang } = useI18n()
  const f = useFormat()
  const toast = useToast()
  const { track, elapsed, connected } = useTrack(job, onEnd)
  const [stopping, setStopping] = useState(false)

  const waiting = track.state === 'waiting'
  const last = track.points.at(-1)
  const cost = last?.cost ?? null
  const floor = last && last.floor > 0 ? last.floor : null
  const finishing = !waiting && (stopping || track.phase === 'done' || (track.limit > 0 && elapsed >= track.limit))

  // on large batches the server goes on "building" long after there is a first plan
  const phase = track.phase === 'build' && cost !== null ? 'improve' : track.phase

  const stop = async () => {
    setStopping(true)
    try {
      await api.stopJob(job)
    } catch (e) {
      setStopping(false)
      toast({ tone: 'problem', text: errorText(e, lang) })
    }
  }

  return (
    <section className={`panel ${css.live}`} aria-label={t('plan.live.title')}>
      <div className={css.head}>
        <h2>{waiting ? t('plan.live.waiting') : t('plan.live.title')}</h2>
        <Button icon={waiting ? 'close' : 'check'} busy={stopping} onClick={stop}>
          {waiting ? t('plan.live.cancel') : stopping ? t('plan.live.stopping') : t('plan.live.stop')}
        </Button>
      </div>
      {!connected && <Notice tone="warning">{t('plan.live.offline')}</Notice>}
      {waiting ? (
        <p className="muted">{t('plan.live.queue', { position: track.position })}</p>
      ) : (
        <>
          <Progress
            label={finishing ? t('plan.live.finishing') : t(`phase.${phase}`)}
            value={finishing ? null : elapsed / track.limit}
            detail={t('plan.live.elapsed', { now: f.duration(Math.min(elapsed, track.limit)), limit: f.duration(track.limit) })}
          />
          <div className={css.body}>
            <dl className={css.figures}>
              <div>
                <dt>
                  <span className={`${css.key} ${css.planKey}`} />
                  {t('plan.live.best')}
                </dt>
                <dd className={cost === null ? css.pending : undefined}>{cost === null ? t('plan.live.none') : f.money(cost)}</dd>
              </div>
              <div>
                <dt>
                  <span className={`${css.key} ${css.floorKey}`} />
                  {t('gauge.floor')}
                </dt>
                <dd className={floor === null ? css.pending : undefined}>{floor === null ? t('plan.live.none') : f.money(floor)}</dd>
              </div>
              <div>
                <dt>{t('plan.live.open')}</dt>
                <dd className={cost === null || floor === null ? css.pending : css.open}>{cost !== null && floor !== null ? f.money(Math.max(0, cost - floor)) : t('plan.live.none')}</dd>
              </div>
            </dl>
            <StepChart track={track} elapsed={elapsed} />
          </div>
          <p className="muted small">{t('plan.live.note')}</p>
        </>
      )}
    </section>
  )
}

function useTrack(job: string, onEnd: (end: JobEnd) => void): { track: Track; elapsed: number; connected: boolean } {
  const [track, setTrack] = useState(NO_TRACK)
  const [connected, setConnected] = useState(true)
  const [server, setServer] = useState<Job | null>(null)
  const seen = useRef<{ at: number; s: number }[]>([])
  const [now, setNow] = useState(() => Date.now())
  const [began, setBegan] = useState<number | null>(null)
  const end = useRef(onEnd)
  useEffect(() => {
    end.current = onEnd
  }, [onEnd])

  useEffect(() => {
    // after a reload hundreds of events come at once; they are drawn together
    let fresh: JobEvent[] = []
    let timer: ReturnType<typeof setTimeout> | undefined
    const flush = () => {
      timer = undefined
      const events = fresh
      fresh = []
      setTrack((old) => events.reduce(addEvent, old))
    }
    const stop = followJob(job, {
      onConnection: setConnected,
      onEvent: (event) => {
        if (event.type === 'result') end.current({ plan: event.plan_id })
        else if (event.type === 'error') end.current({ error: event })
        else {
          if (event.type === 'progress') seen.current.push({ at: Date.now(), s: event.seconds })
          if (event.type === 'started') seen.current.push({ at: Date.now(), s: 0 })
          fresh.push(event)
          timer ??= setTimeout(flush, 100)
        }
      },
    })
    return () => {
      stop()
      clearTimeout(timer)
    }
  }, [job])

  const running = track.state === 'running'
  useEffect(() => {
    if (!running) return undefined
    const controller = new AbortController()
    // when it began, for a page that was opened in the middle of it; without an answer the events have to do
    api.job(job, controller.signal).then(setServer, () => {})
    return () => controller.abort()
  }, [job, running])

  const startedAt = server?.started_at ?? null
  const { limit } = track
  useEffect(() => {
    if (!running) return undefined
    const tick = () => {
      setNow(Date.now())
      setBegan(startOf(Date.now(), seen.current, startedAt, limit))
    }
    tick()
    const timer = setInterval(tick, 250)
    return () => clearInterval(timer)
  }, [running, startedAt, limit])

  return { track, connected, elapsed: began === null ? 0 : Math.max(0, (now - began) / 1000) }
}

/** Cost of the best plan stepping down, proven floor stepping up, and between them what is still open. */
function StepChart({ track, elapsed }: { track: Track; elapsed: number }) {
  const { t } = useI18n()
  const f = useFormat()
  const { points, limit } = track
  const shown = useMemo(() => thin(points), [points])
  const now = Math.max(Math.min(elapsed, limit), points.at(-1)?.s ?? 0)
  const y = scaleFor(topOf(points), 4)
  const x = scaleFor(Math.max(limit, now), 6)
  const cost = steps(shown.map((p) => ({ s: p.s, value: p.cost })), now)
  const floor = steps(shown.map((p) => ({ s: p.s, value: p.floor > 0 ? p.floor : null })), now)
  const line = ({ x: px, y: py }: Scales, path: typeof cost) => path.map((p, i) => `${i ? 'L' : 'M'}${px(p.s)} ${py(p.value)}`).join('')

  return (
    <ChartFrame
      label={t('plan.live.chart')}
      height={210}
      x={{ to: Math.max(limit, now), ticks: x.ticks.filter((tick) => tick <= Math.max(limit, now)), format: (s) => f.number(s), title: t('plan.live.seconds') }}
      y={{ to: y.end, ticks: y.ticks, format: (value) => f.money(value, 0) }}
      stops={shown.map((p) => p.s)}
      readout={(i) => {
        const p = shown[i]
        return (
          p && (
            <>
              <div>{t('plan.live.at', { time: f.duration(p.s) })}</div>
              <div>
                <span className={`${css.key} ${css.planKey}`} />
                <strong>{p.cost === null ? t('plan.live.none') : f.money(p.cost)}</strong> {t('plan.live.best')}
              </div>
              <div>
                <span className={`${css.key} ${css.floorKey}`} />
                <strong>{p.floor > 0 ? f.money(p.floor) : t('plan.live.none')}</strong> {t('gauge.floor')}
              </div>
            </>
          )
        )
      }}
    >
      {(scales) => {
        const [first] = floor
        const between = first && cost.length > 0
        return (
          <>
            <clipPath id="live-plot">
              <rect x={scales.left} y={scales.top} width={scales.right - scales.left} height={scales.bottom - scales.top + 2} />
            </clipPath>
            <g clipPath="url(#live-plot)">
              {between && (
                <path
                  className={css.between}
                  d={`${line(scales, floor)}${cost
                    .toReversed()
                    .filter((p) => p.s >= first.s)
                    .map((p) => `L${scales.x(p.s)} ${scales.y(p.value)}`)
                    .join('')}L${scales.x(first.s)} ${scales.y(valueAt(cost, first.s))}Z`}
                />
              )}
              <path className={css.floorLine} d={line(scales, floor)} />
              <path className={css.planLine} d={line(scales, cost)} />
            </g>
          </>
        )
      }}
    </ChartFrame>
  )
}

const valueAt = (path: readonly { s: number; value: number }[], s: number) => path.findLast((p) => p.s <= s)?.value ?? path[0]?.value ?? 0

/** Of many events only the ones that can be told apart on screen. */
function thin(points: readonly Point[]): Point[] {
  const most = 300
  if (points.length <= most) return [...points]
  const every = points.length / most
  return points.filter((_, i) => Math.floor(i / every) !== Math.floor((i - 1) / every) || i === points.length - 1)
}
