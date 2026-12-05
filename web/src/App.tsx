import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { BrowserRouter, Link, Route, Routes, useNavigate, useParams } from 'react-router-dom'
import {
  api,
  getCreatorId,
  setCreatorId,
  upload,
  type Alert,
  type Brief,
  type Concept,
  type Me,
  type Slot,
  type TestT,
  type VerdictT,
} from './api'

// ---------- shared bits ----------

function Shell({ title, back, children }: { title: string; back?: string; children: ReactNode }) {
  return (
    <div className="mx-auto min-h-dvh max-w-md px-4 pb-16 pt-[max(1rem,env(safe-area-inset-top))]">
      <header className="mb-5 flex items-center gap-3">
        {back && (
          <Link to={back} className="text-2xl leading-none text-stone-500" aria-label="Back">
            ‹
          </Link>
        )}
        <h1 className="text-xl font-semibold">{title}</h1>
      </header>
      <div className="space-y-4">{children}</div>
    </div>
  )
}

function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const reload = useCallback(() => {
    fn().then(setData, (e) => setError(e.message))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  useEffect(reload, [reload])
  return { data, error, reload }
}

function ErrorText({ error }: { error: string | null }) {
  return error ? <p className="text-sm text-red-700">{error}</p> : null
}

const SLOT_LABEL: Record<string, string> = {
  light_clip: 'Your clip',
  opener: 'Opener',
  core: 'Core',
  ending: 'Ending',
  cutaway: 'Cutaway',
}

const CALL_LABEL: Record<string, string> = { winner: 'Winner', keep_testing: 'Keep testing', pivot: 'Pivot' }

// ---------- start ----------

function Welcome({ onDone }: { onDone: () => void }) {
  const [name, setName] = useState('')
  const [goal, setGoal] = useState<'grow' | 'sell' | 'brand'>('grow')
  const [error, setError] = useState<string | null>(null)
  return (
    <Shell title="Find your audience faster">
      <p className="text-stone-600">
        Film once, test several versions as trial reels, and get a plain answer on what to do next.
      </p>
      <div className="card space-y-4">
        <div>
          <label className="label">Your name</label>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div>
          <span className="label">What are you after?</span>
          <div className="grid grid-cols-3 gap-2">
            {(['grow', 'sell', 'brand'] as const).map((g) => (
              <button
                key={g}
                onClick={() => setGoal(g)}
                className={`rounded-xl border px-2 py-3 text-sm ${goal === g ? 'border-stone-900 bg-stone-900 text-white' : 'border-stone-300'}`}
              >
                {g === 'grow' ? 'Grow' : g === 'sell' ? 'Sell' : 'Brand deals'}
              </button>
            ))}
          </div>
        </div>
        <button
          className="btn w-full"
          onClick={async () => {
            try {
              const r = await api<{ id: string }>('/creators', { body: { display_name: name || null, goal } })
              setCreatorId(r.id)
              onDone()
            } catch (e) {
              setError((e as Error).message)
            }
          }}
        >
          Start
        </button>
        <ErrorText error={error} />
      </div>
    </Shell>
  )
}

function Onboarding({ onDone }: { onDone: () => void }) {
  const [viewer, setViewer] = useState('')
  const [feeling, setFeeling] = useState('')
  const [suggestions, setSuggestions] = useState<string[] | null>(null)
  const [picked, setPicked] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)

  if (suggestions)
    return (
      <Shell title="Pick up to three audiences to test">
        <p className="text-stone-600">Each one becomes a hypothesis. Your first briefs test them against each other.</p>
        {suggestions.map((s) => (
          <button
            key={s}
            onClick={() => setPicked((p) => (p.includes(s) ? p.filter((x) => x !== s) : p.length < 3 ? [...p, s] : p))}
            className={`card w-full text-left ${picked.includes(s) ? 'ring-2 ring-stone-900' : ''}`}
          >
            {s}
          </button>
        ))}
        <button
          className="btn w-full"
          disabled={!picked.length}
          onClick={() => api('/me/hypotheses', { body: { labels: picked } }).then(onDone, (e) => setError(e.message))}
        >
          Continue
        </button>
        <ErrorText error={error} />
      </Shell>
    )

  return (
    <Shell title="Who is it for?">
      <div className="card space-y-4">
        <div>
          <label className="label">The one viewer your content is for</label>
          <input className="input" placeholder="e.g. mums of toddlers" value={viewer} onChange={(e) => setViewer(e.target.value)} />
        </div>
        <div>
          <label className="label">What does she feel but hasn't said?</label>
          <textarea className="input" rows={3} value={feeling} onChange={(e) => setFeeling(e.target.value)} />
        </div>
        <button
          className="btn w-full"
          disabled={viewer.length < 2 || feeling.length < 2}
          onClick={() =>
            api<{ suggestions: string[] }>('/me/onboarding', { method: 'PUT', body: { viewer, feeling } }).then(
              (r) => setSuggestions(r.suggestions),
              (e) => setError(e.message),
            )
          }
        >
          Next
        </button>
        <ErrorText error={error} />
      </div>
    </Shell>
  )
}

function Connect() {
  const [error, setError] = useState<string | null>(null)
  return (
    <Shell title="Connect Instagram">
      <div className="card space-y-3">
        <p>We publish your variants as trial reels and read their results. You approve every post first.</p>
        <p className="text-sm text-stone-500">Needs a professional (creator or business) account.</p>
        <button
          className="btn w-full"
          onClick={() =>
            api<{ url: string }>('/auth/meta/login').then(
              (r) => (window.location.href = r.url),
              (e) => setError(e.message),
            )
          }
        >
          Continue with Instagram
        </button>
        <ErrorText error={error} />
      </div>
    </Shell>
  )
}

// ---------- home ----------

type Audit =
  | { status: 'waiting'; message: string }
  | {
      status: 'ready'
      lead_metric: string
      reels_read: number
      typical: number
      stand_outs: { post_id: string; caption: string | null; value: number; permalink: string | null }[]
    }

function Home({ me, reloadMe }: { me: Me; reloadMe: () => void }) {
  const nav = useNavigate()
  const audit = useLoad(() => api<Audit>('/me/audit'))
  const concepts = useLoad(() => api<Concept[]>('/concepts'))
  const alerts = useLoad(() => api<Alert[]>('/me/alerts'))
  const verdicts = useLoad(() => api<VerdictT[]>('/me/verdicts'))
  const [idea, setIdea] = useState('')

  useEffect(() => {
    if (audit.data?.status !== 'waiting') return
    const t = setTimeout(audit.reload, 5000)
    return () => clearTimeout(t)
  }, [audit])

  return (
    <Shell title={me.display_name ? `Hi ${me.display_name}` : 'Your tests'}>
      <p className="text-sm text-stone-500">@{me.instagram?.username} · {me.mode === 'explore' ? 'Searching' : 'Stretching a winner'}</p>

      {alerts.data?.map((a) => (
        <div key={a.id} className="card bg-amber-50 ring-amber-200">
          <p>{a.message}</p>
          <div className="mt-3 flex gap-2">
            {a.context.test_id && (
              <Link to={`/tests/${a.context.test_id}`} className="btn-ghost text-sm">
                Open test
              </Link>
            )}
            <button className="btn-ghost text-sm" onClick={() => api(`/alerts/${a.id}/resolve`, { method: 'POST' }).then(alerts.reload)}>
              Dismiss
            </button>
          </div>
        </div>
      ))}

      {verdicts.data?.map((v) => (
        <Link key={v.id} to={`/tests/${v.test_id}`} className="card block">
          <p className="text-sm text-stone-500">Verdict · {v.confidence} confidence</p>
          <p className="text-lg font-semibold">{CALL_LABEL[v.call] ?? v.call}</p>
          {v.explanation && <p className="mt-1 text-stone-700">{v.explanation}</p>}
        </Link>
      ))}

      <section className="card">
        <h2 className="mb-2 font-semibold">Your free audit</h2>
        {!audit.data && <p className="text-stone-500">Loading…</p>}
        {audit.data?.status === 'waiting' && <p className="text-stone-500">{audit.data.message}</p>}
        {audit.data?.status === 'ready' && (
          <>
            <p className="text-stone-700">
              Read {audit.data.reels_read} reels. Typically {(audit.data.typical * 1000).toFixed(1)}{' '}
              {audit.data.lead_metric === 'shares_per_reach' ? 'shares' : audit.data.lead_metric === 'saves_per_reach' ? 'saves' : 'watch-share points'} per
              1,000 people reached.
            </p>
            {audit.data.stand_outs.length > 0 ? (
              <ul className="mt-3 space-y-2">
                {audit.data.stand_outs.map((s) => (
                  <li key={s.post_id} className="rounded-xl bg-stone-100 p-3 text-sm">
                    <span className="font-medium">{(s.value * 1000).toFixed(1)} per 1,000</span> · {s.caption?.slice(0, 80)}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-2 text-sm text-stone-500">Nothing stands clearly above your usual results yet.</p>
            )}
          </>
        )}
      </section>

      <section className="space-y-2">
        <h2 className="font-semibold">Concepts</h2>
        {concepts.data?.map((c) => (
          <Link key={c.id} to={`/concepts/${c.id}`} className="card flex items-center justify-between">
            <span>{c.idea}</span>
            <span className="text-sm text-stone-500">{c.status}</span>
          </Link>
        ))}
        <div className="card space-y-2">
          <input className="input" placeholder="A new idea to test" value={idea} onChange={(e) => setIdea(e.target.value)} />
          <button
            className="btn w-full"
            disabled={idea.length < 2}
            onClick={() => api<Concept>('/concepts', { body: { idea } }).then((c) => nav(`/concepts/${c.id}`))}
          >
            Add concept
          </button>
        </div>
      </section>

      <button
        className="w-full pt-8 text-sm text-stone-400 underline"
        onClick={async () => {
          if (!confirm('Delete your account and all your data? This cannot be undone.')) return
          await api('/me', { method: 'DELETE' })
          setCreatorId(null)
          reloadMe()
        }}
      >
        Delete my data
      </button>
    </Shell>
  )
}

// ---------- concept, brief, upload ----------

type ConceptDetail = Concept & {
  briefs: { id: string; format: string }[]
  tests: { id: string; brief_id: string; round_number: number; status: string }[]
}

function ConceptPage() {
  const { id } = useParams()
  const nav = useNavigate()
  const { data, error } = useLoad(() => api<ConceptDetail>(`/concepts/${id}`), [id])
  const [busy, setBusy] = useState(false)
  const newBrief = (format: 'light' | 'full') => {
    setBusy(true)
    api<Brief>(`/concepts/${id}/briefs`, { body: { format } }).then((b) => nav(`/briefs/${b.id}`))
  }
  return (
    <Shell title={data?.idea ?? 'Concept'} back="/">
      <ErrorText error={error} />
      {data?.tests.map((t) => (
        <Link key={t.id} to={`/tests/${t.id}`} className="card flex justify-between">
          <span>Round {t.round_number}</span>
          <span className="text-sm text-stone-500">{t.status}</span>
        </Link>
      ))}
      {data?.briefs.map((b) => (
        <Link key={b.id} to={`/briefs/${b.id}`} className="card block">
          {b.format === 'light' ? 'Quick brief' : 'Full shoot brief'}
        </Link>
      ))}
      <div className="card space-y-2">
        <p className="font-medium">Get a filming brief</p>
        <button className="btn w-full" disabled={busy} onClick={() => newBrief('light')}>
          Quick: one clip, several hooks
        </button>
        <button className="btn-ghost w-full" disabled={busy} onClick={() => newBrief('full')}>
          Full: openers, core, endings (10–15 min)
        </button>
      </div>
    </Shell>
  )
}

function SlotCard({ slot, onChange }: { slot: Slot; onChange: () => void }) {
  const [pct, setPct] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const pick = async (file: File) => {
    setError(null)
    try {
      const { clip_id, upload_url } = await api<{ clip_id: string; upload_url: string }>(`/slots/${slot.id}/clips`, {
        method: 'POST',
      })
      setPct(0)
      await upload(upload_url, file, setPct)
      await api(`/clips/${clip_id}/complete`, { method: 'POST' })
      onChange()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setPct(null)
    }
  }
  const status = slot.clip?.status
  return (
    <div className="card space-y-2">
      <p className="text-sm font-medium text-stone-500">
        {SLOT_LABEL[slot.kind] ?? slot.kind} {slot.kind !== 'core' && slot.kind !== 'light_clip' ? slot.position + 1 : ''}
      </p>
      <p>{slot.instruction}</p>
      {status === 'ready' && <p className="text-sm text-green-700">Uploaded ✓</p>}
      {status === 'rejected' && <p className="text-sm text-red-700">{slot.clip?.reject_reason}</p>}
      {pct !== null ? (
        <div className="h-2 overflow-hidden rounded bg-stone-200">
          <div className="h-full bg-stone-900" style={{ width: `${pct}%` }} />
        </div>
      ) : (
        <label className="btn-ghost w-full cursor-pointer">
          {status === 'ready' ? (slot.kind === 'light_clip' ? 'Add another take' : 'Replace') : 'Film or choose a clip'}
          <input type="file" accept="video/*" capture="user" className="hidden" onChange={(e) => e.target.files?.[0] && pick(e.target.files[0])} />
        </label>
      )}
      <ErrorText error={error} />
    </div>
  )
}

function BriefPage() {
  const { id } = useParams()
  const nav = useNavigate()
  const { data, error, reload } = useLoad(() => api<Brief>(`/briefs/${id}`), [id])
  const [buildError, setBuildError] = useState<string | null>(null)
  return (
    <Shell title="Filming brief" back={data ? `/concepts/${data.concept_id}` : '/'}>
      <ErrorText error={error} />
      {data?.format === 'light' && (
        <div className="card">
          <p className="mb-2 text-sm font-medium text-stone-500">Hooks we'll test on screen</p>
          <ul className="list-disc space-y-1 pl-5">
            {data.hooks.map((h) => (
              <li key={h}>{h}</li>
            ))}
          </ul>
        </div>
      )}
      {data?.slots.map((s) => <SlotCard key={s.id} slot={s} onChange={reload} />)}
      <button
        className="btn w-full"
        onClick={() =>
          api<TestT>(`/briefs/${id}/tests`, { method: 'POST' }).then(
            (t) => nav(`/tests/${t.id}`),
            (e) => setBuildError(e.message),
          )
        }
      >
        Build variants
      </button>
      <ErrorText error={buildError} />
    </Shell>
  )
}

// ---------- test: approve, schedule, status ----------

function TestPage() {
  const { id } = useParams()
  const { data, error, reload } = useLoad(() => api<TestT>(`/tests/${id}`), [id])
  const [start, setStart] = useState(() => new Date(Date.now() + 86400000).toISOString().slice(0, 10))
  const [time, setTime] = useState('18:00')
  const [msg, setMsg] = useState<string | null>(null)

  useEffect(() => {
    if (!data || data.variants.every((v) => v.render_path)) return
    const t = setTimeout(reload, 4000) // renders run in the background
    return () => clearTimeout(t)
  }, [data, reload])

  if (!data) return <Shell title="Test" back="/"><ErrorText error={error} /></Shell>
  const allApproved = data.variants.every((v) => v.approved_at)
  return (
    <Shell title={`Round ${data.round_number}`} back="/">
      <p className="text-stone-600">Status: {data.status}</p>
      {data.status === 'paused' && (
        <div className="card space-y-2 bg-amber-50 ring-amber-200">
          <p>This test is paused ({data.paused_reason?.replaceAll('_', ' ')}).</p>
          <button className="btn w-full" onClick={() => api(`/tests/${id}/resume`, { body: { as_ordinary_reels: false } }).then(reload, (e) => setMsg(e.message))}>
            Wait and retry as trial reels
          </button>
          <button className="btn-ghost w-full" onClick={() => api(`/tests/${id}/resume`, { body: { as_ordinary_reels: true } }).then(reload, (e) => setMsg(e.message))}>
            Post as ordinary reels (reaches followers)
          </button>
        </div>
      )}
      {data.variants.map((v, i) => (
        <VariantCard key={v.id} n={i + 1} v={v} onChange={reload} />
      ))}
      {data.status === 'building' && (
        <div className="card space-y-3">
          <p className="font-medium">Schedule</p>
          <p className="text-sm text-stone-500">Variants go out at about the same time each day, in random order.</p>
          <div className="grid grid-cols-2 gap-2">
            <input type="date" className="input" value={start} onChange={(e) => setStart(e.target.value)} />
            <input type="time" className="input" value={time} onChange={(e) => setTime(e.target.value)} />
          </div>
          <button
            className="btn w-full"
            disabled={!allApproved}
            onClick={() => api(`/tests/${id}/schedule`, { body: { start, time } }).then(reload, (e) => setMsg(e.message))}
          >
            {allApproved ? 'Schedule trial reels' : 'Approve every variant first'}
          </button>
        </div>
      )}
      <ErrorText error={msg} />
    </Shell>
  )
}

function VariantCard({ n, v, onChange }: { n: number; v: TestT['variants'][number]; onChange: () => void }) {
  const [caption, setCaption] = useState(v.recipe.caption)
  return (
    <div className="card space-y-2">
      <p className="text-sm font-medium text-stone-500">Variant {n}</p>
      {v.preview_url ? (
        <video src={new URL(v.preview_url).pathname + new URL(v.preview_url).search} controls playsInline className="aspect-[9/16] w-full rounded-xl bg-black" />
      ) : (
        <div className="flex aspect-[9/16] w-full items-center justify-center rounded-xl bg-stone-200 text-stone-500">Rendering…</div>
      )}
      <p className="font-medium">“{v.recipe.hook_text}”</p>
      <textarea className="input text-sm" rows={2} value={caption} onChange={(e) => setCaption(e.target.value)} disabled={!!v.approved_at} />
      {v.publish ? (
        <p className="text-sm text-stone-600">
          {v.publish.status} · {new Date(v.publish.scheduled_for).toLocaleString()} {v.publish.as_trial ? '· trial' : '· ordinary reel'}
        </p>
      ) : v.approved_at ? (
        <p className="text-sm text-green-700">Approved ✓</p>
      ) : (
        <button className="btn w-full" onClick={() => api(`/variants/${v.id}/approve`, { body: { caption } }).then(onChange)}>
          Approve
        </button>
      )}
    </div>
  )
}

// ---------- root ----------

function Root() {
  const [me, setMe] = useState<Me | null | 'none'>(null)
  const loadMe = useCallback(() => {
    if (!getCreatorId()) return setMe('none')
    api<Me>('/me').then(setMe, () => {
      setCreatorId(null)
      setMe('none')
    })
  }, [])
  useEffect(loadMe, [loadMe])

  if (me === null) return null
  if (me === 'none') return <Welcome onDone={loadMe} />
  if (!me.onboarding?.viewer) return <Onboarding onDone={loadMe} />
  if (!me.instagram) return <Connect />
  return (
    <Routes>
      <Route path="/" element={<Home me={me} reloadMe={loadMe} />} />
      <Route path="/concepts/:id" element={<ConceptPage />} />
      <Route path="/briefs/:id" element={<BriefPage />} />
      <Route path="/tests/:id" element={<TestPage />} />
    </Routes>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <Root />
    </BrowserRouter>
  )
}
