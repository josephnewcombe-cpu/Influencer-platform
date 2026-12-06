import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { api, type PauseChoice, type TestT, type Variant } from '../api'
import { dayDate, dayTime, ErrorText, Shell, useLoad, VerdictPanel } from '../shared'

const STYLES: { id: string; name: string }[] = [
  { id: 'classic', name: 'Outline' },
  { id: 'label', name: 'White box' },
  { id: 'shade', name: 'Dark box' },
]

const PER_DAY = 2 // matches the backend's default for ScheduleIn.per_day
const READ_DAYS = 4 // three days for Instagram's numbers, then a day for the check

const mediaPath = (url: string) => {
  const u = new URL(url, window.location.origin)
  return u.pathname + u.search
}

const POST_STATUS: Record<string, string> = {
  scheduled: 'Going out',
  container_created: 'Posting now',
  published: 'Posted',
  failed: 'Failed',
  blocked: 'On hold',
  cancelled: 'Cancelled',
}

function PauseCard({ test, onDone }: { test: TestT; onDone: () => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const p = test.pause!
  const choose = async (c: PauseChoice) => {
    setBusy(true)
    setError(null)
    try {
      if (c.kind === 'reconnect') {
        const r = await api<{ url: string }>('/auth/meta/login')
        window.location.href = r.url
        return
      }
      await api(`/tests/${test.id}/resume`, { body: { as_ordinary_reels: c.kind === 'ordinary' } })
      onDone()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="next-card" aria-label="This test is paused">
      <span className="next-kicker">Needs you</span>
      <h2 className="next-title">{p.title}</h2>
      <p className="next-body">{p.body}</p>
      {p.choices.map((c) => (
        <button
          key={c.kind}
          type="button"
          className={c.primary ? 'btn btn-wide' : 'btn-ghost btn-wide'}
          disabled={busy}
          onClick={() => choose(c)}
        >
          {c.label}
        </button>
      ))}
      <ErrorText error={error} />
    </section>
  )
}

function Timeline({ test }: { test: TestT }) {
  const t = test.timeline
  const paused = !!test.pause
  if (!t.posts.length) return null
  return (
    <section className="card flex flex-col gap-3" aria-label="What happens when">
      <p className="font-bold">What happens when</p>
      <ol className="timeline">
        {t.posts.map((p, i) => (
          <li key={i} className={p.status === 'published' ? 'is-done' : ''}>
            <span className="timeline-when">{dayTime(p.at)}</span>
            <span>
              {paused && p.status === 'scheduled' ? 'Waiting for you' : (POST_STATUS[p.status] ?? p.status)}:{' '}
              {test.variants.some((v) => v.publish && !v.publish.as_trial) ? 'a reel' : 'a trial reel'}
            </span>
          </li>
        ))}
        {t.results_due && !paused && (
          <li className={test.verdict ? 'is-done' : 'is-key'}>
            <span className="timeline-when">{dayDate(t.results_due)}</span>
            <span>{test.verdict ? 'Your verdict arrived' : 'Your verdict, by this day'}</span>
          </li>
        )}
      </ol>
      {!test.verdict && !paused && (
        <p className="hint">
          Trial reels go to people who don't follow you. Instagram needs three days to show who each one reached, then we check the result
          before you see it. Nothing to do until then.
        </p>
      )}
    </section>
  )
}

export function TestPage() {
  const { id } = useParams()
  const { data, error, reload } = useLoad(() => api<TestT>(`/tests/${id}`), [id])
  const [test, setTest] = useState<TestT | null>(null)
  const [start, setStart] = useState(() => new Date(Date.now() + 86400000).toISOString().slice(0, 10))
  const [time, setTime] = useState('18:00')
  const [msg, setMsg] = useState<string | null>(null)
  const [focus, setFocus] = useState<string | null>(null)

  useEffect(() => setTest(data), [data])
  useEffect(() => {
    if (!test || test.status !== 'building' || test.variants.every((v) => v.render_path)) return
    const t = setTimeout(reload, 3000) // renders run in the background
    return () => clearTimeout(t)
  }, [test, reload])

  if (!test)
    return (
      <Shell title=" " back="/">
        <ErrorText error={error} />
      </Shell>
    )

  const act = (p: Promise<TestT>) => p.then(setTest, (e) => setMsg(e.message))
  const building = test.status === 'building'
  const approved = test.variants.filter((v) => v.approved_at).length
  const allApproved = approved === test.variants.length
  const pending = test.variants.filter((v) => !v.approved_at)
  const current = pending.find((v) => v.id === focus) ?? pending[0]
  const allRendered = test.variants.every((v) => v.render_path)
  const days = Math.ceil(test.variants.length / PER_DAY)
  const lastDay = new Date(`${start}T${time}`)
  lastDay.setDate(lastDay.getDate() + days - 1)
  const verdictBy = new Date(lastDay)
  verdictBy.setDate(verdictBy.getDate() + READ_DAYS)
  const zone = (test.timezone ?? Intl.DateTimeFormat().resolvedOptions().timeZone)?.split('/').pop()?.replace(/_/g, ' ')

  return (
    <Shell title={test.concept_idea} kicker={`Round ${test.round_number}`} back={`/concepts/${test.concept_id}`}>
      {test.pause && <PauseCard test={test} onDone={reload} />}
      {test.verdict && <VerdictPanel v={test.verdict} kicker={`Round ${test.round_number} verdict`} />}

      {building && current && (
        <ReviewCard
          key={current.id + (current.render_path ?? '')}
          v={current}
          position={test.variants.indexOf(current) + 1}
          total={test.variants.length}
          approved={approved}
          textStyle={test.text_style}
          onStyle={(style) => test.text_style !== style && act(api<TestT>(`/tests/${id}/text-style`, { body: { style } }))}
          onApprove={(caption) =>
            api(`/variants/${current.id}/approve`, { body: { caption } }).then(() => {
              setFocus(null)
              reload()
            })
          }
          onEditHook={(hook_text) => act(api<TestT>(`/variants/${current.id}`, { method: 'PATCH', body: { hook_text } }))}
          onSkip={pending.length > 1 ? () => setFocus(pending[(pending.indexOf(current) + 1) % pending.length].id) : undefined}
        />
      )}
      {building && pending.length > 1 && (
        <button
          className="btn-ghost btn-wide"
          disabled={!allRendered}
          onClick={() => act(api<TestT>(`/tests/${id}/approve-all`, { method: 'POST' }))}
        >
          {allRendered ? `They all look fine: approve all ${pending.length}` : 'Still making your versions…'}
        </button>
      )}

      {building && allApproved && (
        <section className="next-card" aria-label="Schedule">
          <span className="next-kicker">Last step</span>
          <h2 className="next-title">When should they go out?</h2>
          <p className="next-body">
            {test.variants.length} trial reels, {PER_DAY} a day around this time, in random order. They go to people who don't follow you
            yet.
          </p>
          <div className="grid grid-cols-2 gap-2">
            <label className="flex flex-col">
              <span className="label">First day</span>
              <input type="date" className="input" value={start} onChange={(e) => setStart(e.target.value)} />
            </label>
            <label className="flex flex-col">
              <span className="label">Around</span>
              <input type="time" className="input" value={time} onChange={(e) => setTime(e.target.value)} />
            </label>
          </div>
          <p className="hint">
            {zone ? `Times are ${zone} time. ` : ''}Last one goes out {dayDate(lastDay.toISOString())}. Your verdict should arrive by{' '}
            {dayDate(verdictBy.toISOString())}.
          </p>
          <button className="btn btn-wide" onClick={() => act(api<TestT>(`/tests/${id}/schedule`, { body: { start, time } }))}>
            Schedule them
          </button>
        </section>
      )}

      {!building && !test.verdict && <Timeline test={test} />}

      {!test.verdict && (
        <section className="card flex flex-col gap-1" aria-label="Your versions">
          <p className="font-bold">{building ? `${approved} of ${test.variants.length} approved` : 'Your versions'}</p>
          <ul className="divide-y divide-[var(--hairline-soft)]">
            {test.variants.map((v, i) => (
              <li key={v.id}>
                <button
                  className="flex w-full items-start gap-3 py-3 text-left"
                  disabled={!building || !!v.approved_at}
                  onClick={() => setFocus(v.id)}
                >
                  <span className="w-5 shrink-0 text-[var(--subtle)]">{i + 1}</span>
                  <span className="flex min-w-0 flex-1 flex-col gap-1">
                    <span>“{v.recipe.hook_text}”</span>
                    <span className="text-sm text-[var(--muted)]">
                      {v.publish
                        ? `${POST_STATUS[v.publish.status] ?? v.publish.status}${v.publish.status === 'scheduled' ? ` ${dayTime(v.publish.scheduled_for)}` : ''}${v.publish.as_trial ? '' : ' · normal reel'}`
                        : v.approved_at
                          ? 'Approved ✓'
                          : v.render_path
                            ? 'To check'
                            : 'Being made…'}
                    </span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      <ErrorText error={msg} />
    </Shell>
  )
}

// One version at a time: watch, tweak the words if needed, approve, and the next one appears.
function ReviewCard(props: {
  v: Variant
  position: number
  total: number
  approved: number
  textStyle: string | null
  onStyle: (style: string) => void
  onApprove: (caption: string) => Promise<void>
  onEditHook: (hook: string) => void
  onSkip?: () => void
}) {
  const { v } = props
  const [caption, setCaption] = useState(v.recipe.caption)
  const [hook, setHook] = useState(v.recipe.hook_text)
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  return (
    <section className="card flex flex-col gap-3" aria-label="Check this version">
      <div className="flex items-center justify-between text-sm text-[var(--muted)]">
        <span>
          Version {props.position} of {props.total}
        </span>
        <span>{props.approved} approved</span>
      </div>
      {v.preview_url ? (
        <video
          src={mediaPath(v.preview_url)}
          autoPlay
          muted
          loop
          playsInline
          controls
          className="mx-auto aspect-[9/16] max-h-[60dvh] rounded-xl bg-black"
        />
      ) : (
        <div className="mx-auto flex aspect-[9/16] max-h-[60dvh] w-full items-center justify-center rounded-xl bg-[var(--hairline)] text-[var(--muted)]">
          Making this version…
        </div>
      )}
      <div>
        <span className="label">Text style (the same on every version)</span>
        <div className="segmented" role="radiogroup">
          {STYLES.map((s) => (
            <button
              key={s.id}
              type="button"
              role="radio"
              aria-checked={props.textStyle === s.id}
              className={props.textStyle === s.id ? 'is-on' : ''}
              onClick={() => props.onStyle(s.id)}
            >
              {s.name}
            </button>
          ))}
        </div>
      </div>
      {editing ? (
        <div className="flex flex-col gap-2">
          <label className="label" htmlFor="hook">
            Text on screen
          </label>
          <input id="hook" className="input" value={hook} maxLength={80} onChange={(e) => setHook(e.target.value)} />
          <div className="flex gap-2">
            <button
              className="btn flex-1"
              disabled={!hook.trim() || hook.trim() === v.recipe.hook_text}
              onClick={() => props.onEditHook(hook.trim())}
            >
              Save and remake the video
            </button>
            <button
              className="btn-ghost"
              onClick={() => {
                setHook(v.recipe.hook_text)
                setEditing(false)
              }}
            >
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <div className="flex items-start justify-between gap-3">
          <p className="font-bold">“{v.recipe.hook_text}”</p>
          <button className="link-quiet shrink-0" onClick={() => setEditing(true)}>
            Change text
          </button>
        </div>
      )}
      <div>
        <label className="label" htmlFor="caption">
          Caption
        </label>
        <textarea id="caption" className="input" rows={3} value={caption} onChange={(e) => setCaption(e.target.value)} />
      </div>
      <div className="flex gap-2">
        <button
          className="btn flex-1"
          disabled={!v.render_path || busy || editing}
          onClick={() => {
            setBusy(true)
            props.onApprove(caption).finally(() => setBusy(false))
          }}
        >
          Approve
        </button>
        {props.onSkip && (
          <button className="btn-ghost" onClick={props.onSkip}>
            Next version
          </button>
        )}
      </div>
    </section>
  )
}
