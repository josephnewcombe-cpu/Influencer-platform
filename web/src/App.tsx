import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { BrowserRouter, Link, Route, Routes, useNavigate, useParams } from 'react-router-dom'
import {
  api,
  getCreatorId,
  setCreatorId,
  upload,
  type Alert,
  type Brief,
  type Hypothesis,
  type PlaybookItem,
  type Variant,
  type Concept,
  type Me,
  type Slot,
  type TestT,
  type VerdictT,
} from './api'

// ---------- shared bits ----------

function Shell({ title, back, children }: { title: string; back?: string; children: ReactNode }) {
  return (
    <div className="app">
      <header className="flex items-center gap-3">
        {back && (
          <Link to={back} className="text-2xl leading-none text-[var(--muted)]" aria-label="Back">
            ‹
          </Link>
        )}
        <h1 className="page-title">{title}</h1>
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
  return error ? <p className="text-sm text-[var(--coral)]">{error}</p> : null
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
      <p className="text-[var(--muted)]">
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
                className={`rounded-xl border px-2 py-3 text-sm ${goal === g ? 'border-[var(--ink)] bg-[var(--ink)] text-white' : 'border-[var(--hairline)]'}`}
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
  const [thinking, setThinking] = useState(false)

  if (suggestions)
    return (
      <Shell title="Pick up to three audiences to test">
        <p className="text-[var(--muted)]">Each one becomes a hypothesis. Your first briefs test them against each other.</p>
        {suggestions.map((s) => (
          <button
            key={s}
            onClick={() => setPicked((p) => (p.includes(s) ? p.filter((x) => x !== s) : p.length < 3 ? [...p, s] : p))}
            className={`card w-full text-left ${picked.includes(s) ? 'ring-2 ring-[var(--ink)]' : ''}`}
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
          disabled={viewer.length < 2 || feeling.length < 2 || thinking}
          onClick={() => {
            setThinking(true)
            api<{ suggestions: string[] }>('/me/onboarding', { method: 'PUT', body: { viewer, feeling } })
              .then(
                (r) => setSuggestions(r.suggestions),
                (e) => setError(e.message),
              )
              .finally(() => setThinking(false))
          }}
        >
          {thinking ? 'Thinking…' : 'Next'}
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
        <p className="text-sm text-[var(--muted)]">Needs a professional (creator or business) account.</p>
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

const STAGE_LABEL: Record<string, string> = { explore: 'Searching for a winner', stretch: 'Stretching a winner' }

const capitalise = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

function Home({ me, reloadMe }: { me: Me; reloadMe: () => void }) {
  const nav = useNavigate()
  const audit = useLoad(() => api<Audit>('/me/audit'))
  const concepts = useLoad(() => api<Concept[]>('/concepts'))
  const alerts = useLoad(() => api<Alert[]>('/me/alerts'))
  const verdicts = useLoad(() => api<VerdictT[]>('/me/verdicts'))
  const audiences = useLoad(() => api<Hypothesis[]>('/me/hypotheses'))
  const playbook = useLoad(() => api<PlaybookItem[]>('/me/playbook'))
  const [idea, setIdea] = useState('')
  const [reading, setReading] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [status, setStatus] = useState('')
  const testAudience = (h: Hypothesis) =>
    api<Concept>('/concepts', { body: { idea: `For ${h.label}`, hypothesis_id: h.id } }).then((c) => nav(`/concepts/${c.id}`))
  const addConcept = () => api<Concept>('/concepts', { body: { idea } }).then((c) => nav(`/concepts/${c.id}`))

  useEffect(() => {
    if (audit.data?.status !== 'waiting') return
    const t = setTimeout(audit.reload, 5000)
    return () => clearTimeout(t)
  }, [audit])

  const name = me.display_name || 'You'
  const ready = audit.data?.status === 'ready' ? audit.data : null
  const unit = ready
    ? ready.lead_metric === 'shares_per_reach'
      ? 'shares'
      : ready.lead_metric === 'saves_per_reach'
        ? 'saves'
        : 'watch-share points'
    : ''
  const top = ready?.stand_outs[0]
  const lift = ready && top && ready.typical > 0 ? top.value / ready.typical : null
  const liveAudiences = audiences.data?.filter((h) => h.status !== 'dropped')

  return (
    <main className="app">
      <header className="topbar">
        <Link to="/" className="brand" aria-label="Creator testing home">
          <svg width="24" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M9 7L4 12l5 5" />
            <path d="M4 12h11a5 5 0 0 0 0-10h-2" />
            <line x1="4" y1="21" x2="20" y2="21" />
          </svg>
          <span className="brand-wordmark">Creator testing</span>
        </Link>

        <div className="creator-chip">
          <span className="creator-avatar" aria-hidden="true">
            {name.charAt(0).toUpperCase()}
          </span>
          <div className="creator-meta">
            <span className="creator-name">{name}</span>
            {me.instagram && <span className="creator-handle">@{me.instagram.username}</span>}
          </div>
        </div>
      </header>

      <section className="stage-head" aria-label="Current stage">
        <span className="stage-kicker">Current stage</span>
        <h1 className="stage-title">{STAGE_LABEL[me.mode] ?? me.mode}</h1>
      </section>

      {alerts.data?.map((a) => (
        <div key={a.id} className="verdict-panel">
          <div className="verdict-card">
            <p className="verdict-copy">{a.message}</p>
          </div>
          <div className="audience-actions">
            {a.context.test_id && (
              <Link to={`/tests/${a.context.test_id}`} className="btn">
                Open test
              </Link>
            )}
            <button className="btn-ghost" onClick={() => api(`/alerts/${a.id}/resolve`, { method: 'POST' }).then(alerts.reload)}>
              Dismiss
            </button>
          </div>
        </div>
      ))}

      {verdicts.data?.map((v) => (
        <Link key={v.id} to={`/tests/${v.test_id}`} className="verdict-panel" aria-label={`Verdict: ${CALL_LABEL[v.call] ?? v.call}`}>
          <div className="verdict-badges">
            <span className={v.call === 'winner' ? 'pill-winner' : 'pill-queued'}>{CALL_LABEL[v.call] ?? v.call}</span>
            <span className="chip-confidence">{capitalise(v.confidence)} confidence</span>
          </div>
          {v.explanation && (
            <div className="verdict-card">
              <h2 className="verdict-label">Verdict</h2>
              <p className="verdict-copy">{v.explanation}</p>
            </div>
          )}
        </Link>
      ))}

      <section className="section" aria-labelledby="audit-heading">
        <div className="section-head">
          <h2 id="audit-heading" className="section-title">
            Your free audit
          </h2>
          {ready && <span className="section-meta">Read {ready.reels_read} reels</span>}
        </div>

        <div className="audit-panel">
          {!audit.data && <p className="audit-unit">Loading…</p>}
          {audit.data?.status === 'waiting' && <p className="audit-unit">{audit.data.message}</p>}
          {ready && (
            <>
              <div className="audit-stat-row">
                <div>
                  <div className="audit-big">{(ready.typical * 1000).toFixed(1)}</div>
                  <div className="audit-unit">
                    Typically {(ready.typical * 1000).toFixed(1)} {unit} per 1,000 people reached
                  </div>
                </div>
                {lift !== null && lift > 1 && <span className="badge-lift">{lift.toFixed(1)}x</span>}
              </div>

              {ready.stand_outs.length > 0 ? (
                <div className="reels-list" aria-label="Top reels">
                  {ready.stand_outs.map((s) => {
                    const row = (
                      <>
                        <span className="reel-title">{s.caption ? `“${s.caption.length > 80 ? `${s.caption.slice(0, 80).trimEnd()}…` : s.caption}”` : 'Untitled reel'}</span>
                        <span className="reel-score">
                          {(s.value * 1000).toFixed(1)} <span>/ 1,000</span>
                        </span>
                      </>
                    )
                    return s.permalink ? (
                      <a key={s.post_id} className="reel-row" href={s.permalink} target="_blank" rel="noreferrer">
                        {row}
                      </a>
                    ) : (
                      <div key={s.post_id} className="reel-row">
                        {row}
                      </div>
                    )
                  })}
                </div>
              ) : (
                <p className="audit-unit">Nothing stands clearly above your usual results yet.</p>
              )}
            </>
          )}
        </div>
      </section>

      <section className="section" aria-labelledby="audiences-heading">
        <div className="section-head">
          <h2 id="audiences-heading" className="section-title">
            Audiences
          </h2>
          <button
            type="button"
            className="btn-text-action"
            disabled={reading}
            onClick={() => {
              setReading(true)
              api('/me/hypotheses/refresh', { method: 'POST' })
                .then(audiences.reload, () => {})
                .finally(() => setReading(false))
            }}
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M21 12a9 9 0 1 1-2.64-6.36" />
              <polyline points="21 3 21 9 15 9" />
            </svg>
            <span>{reading ? 'Reading comments…' : 'Re-read comments'}</span>
          </button>
        </div>

        {liveAudiences?.length === 0 && <p className="audience-source">No audiences yet.</p>}
        <div className="audience-list">
          {liveAudiences?.map((h) => (
            <article key={h.id} className="audience-card">
              <p className="audience-desc">{h.label}</p>
              <p className="audience-source">
                {h.status === 'confirmed' ? 'Confirmed' : h.source === 'comments' ? 'Spotted in your comments' : 'Your guess'}
                {h.comment_posts >= 2 && ` · ${h.comment_count} comments across ${h.comment_posts} reels`}
                {h.tests_won > 0 && ` · ${h.tests_won} winning test${h.tests_won > 1 ? 's' : ''}`}
                {h.tests_flat > 0 && ` · ${h.tests_flat} flat test${h.tests_flat > 1 ? 's' : ''}`}
              </p>
              <div className="audience-actions">
                <button type="button" className="btn" onClick={() => testAudience(h)}>
                  Test this audience
                </button>
                <button
                  type="button"
                  className="btn-ghost"
                  onClick={() => api(`/hypotheses/${h.id}/drop`, { method: 'POST' }).then(audiences.reload)}
                >
                  Not for me
                </button>
              </div>
            </article>
          ))}
        </div>
      </section>

      {!!playbook.data?.length && (
        <section className="section" aria-labelledby="playbook-heading">
          <div className="section-head">
            <h2 id="playbook-heading" className="section-title">
              Your playbook
            </h2>
          </div>
          {playbook.data.map((p) => (
            <div key={p.id} className="playbook-card">
              <span className={`playbook-tag ${p.outcome === 'works' ? '' : 'is-muted'}`}>
                {p.outcome === 'works' && (
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <polyline points="20 6 9 17 4 12" />
                  </svg>
                )}
                {p.outcome === 'works' ? 'Works' : p.outcome === 'spent' ? 'Spent' : 'Flat'}
              </span>
              <p className="playbook-copy">{p.finding}</p>
            </div>
          ))}
        </section>
      )}

      <section className="section" aria-labelledby="concepts-heading">
        <div className="section-head">
          <h2 id="concepts-heading" className="section-title">
            Concepts
          </h2>
        </div>

        {!!concepts.data?.length && (
          <div className="concepts-list">
            {concepts.data.map((c) => (
              <Link key={c.id} to={`/concepts/${c.id}`} className="concept-card">
                <span className="concept-name">{c.idea}</span>
                <span className={c.status === 'won' ? 'pill-won' : 'pill-queued'}>{capitalise(c.status)}</span>
              </Link>
            ))}
          </div>
        )}

        <form
          className="concept-form"
          onSubmit={(e) => {
            e.preventDefault()
            if (idea.trim().length >= 2) addConcept()
          }}
        >
          <label className="concept-input-wrap" htmlFor="concept-input">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z" />
            </svg>
            <input
              id="concept-input"
              className="concept-input"
              type="text"
              placeholder="A new idea to test"
              autoComplete="off"
              value={idea}
              onChange={(e) => setIdea(e.target.value)}
            />
          </label>
          <div className="concept-form-actions">
            <button type="submit" className="btn" disabled={idea.trim().length < 2}>
              Add concept
            </button>
          </div>
        </form>
      </section>

      <footer className="app-footer">
        <button
          type="button"
          className="delete-link"
          onClick={async () => {
            if (!confirmDelete) {
              setConfirmDelete(true)
              setStatus('Deletes your account and all your data')
              return
            }
            await api('/me', { method: 'DELETE' })
            setCreatorId(null)
            reloadMe()
          }}
        >
          {confirmDelete ? 'Tap again to confirm deletion' : 'Delete my data'}
        </button>
        <span className="status-toast" role="status" aria-live="polite">
          {status}
        </span>
      </footer>
    </main>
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
  const [briefError, setBriefError] = useState<string | null>(null)
  const newBrief = (format: 'light' | 'full') => {
    setBusy(true)
    api<Brief>(`/concepts/${id}/briefs`, { body: { format } }).then(
      (b) => nav(`/briefs/${b.id}`),
      (e) => {
        setBusy(false)
        setBriefError(e.message)
      },
    )
  }
  return (
    <Shell title={data?.idea ?? 'Concept'} back="/">
      <ErrorText error={error} />
      {data?.tests.map((t) => (
        <Link key={t.id} to={`/tests/${t.id}`} className="card flex justify-between">
          <span>Round {t.round_number}</span>
          <span className="text-sm text-[var(--muted)]">{t.status}</span>
        </Link>
      ))}
      {data?.briefs.map((b) => (
        <Link key={b.id} to={`/briefs/${b.id}`} className="card block">
          {b.format === 'light' ? 'Quick brief' : 'Full shoot brief'}
        </Link>
      ))}
      <div className="card space-y-2">
        <p className="font-medium">{data?.status === 'won' ? 'Stretch this winner' : 'Get a filming brief'}</p>
        {data?.status === 'won' && (
          <p className="text-sm text-[var(--muted)]">The next brief stays close to what won and changes one thing at a time.</p>
        )}
        <button className="btn w-full" disabled={busy} onClick={() => newBrief('light')}>
          Quick: one clip, several hooks
        </button>
        <button className="btn-ghost w-full" disabled={busy} onClick={() => newBrief('full')}>
          Full: openers, core, endings (10–15 min)
        </button>
        {busy && <p className="text-sm text-[var(--muted)]">Writing your brief…</p>}
        <ErrorText error={briefError} />
      </div>
    </Shell>
  )
}

function SlotCard({ slot, onChange }: { slot: Slot; onChange: () => void }) {
  const [pct, setPct] = useState<number | null>(null)
  const [waiting, setWaiting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const pick = async (file: File) => {
    setError(null)
    try {
      const { clip_id, upload_url } = await api<{ clip_id: string; upload_url: string }>(`/slots/${slot.id}/clips`, {
        method: 'POST',
      })
      setPct(0)
      await upload(upload_url, file, setPct, setWaiting)
      await api(`/clips/${clip_id}/complete`, { method: 'POST' })
      onChange()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setPct(null)
      setWaiting(false)
    }
  }
  const status = slot.clip?.status
  return (
    <div className="card space-y-2">
      <p className="text-sm font-medium text-[var(--muted)]">
        {SLOT_LABEL[slot.kind] ?? slot.kind} {slot.kind !== 'core' && slot.kind !== 'light_clip' ? slot.position + 1 : ''}
      </p>
      <p>{slot.instruction}</p>
      {status === 'ready' && <p className="text-sm text-[var(--emerald)]">Uploaded ✓</p>}
      {status === 'rejected' && <p className="text-sm text-[var(--coral)]">{slot.clip?.reject_reason}</p>}
      {pct !== null ? (
        <div>
          <div className="h-2 overflow-hidden rounded bg-[var(--hairline)]">
            <div className="h-full bg-[var(--ink)] transition-all" style={{ width: `${pct}%` }} />
          </div>
          <p className="mt-1 text-sm text-[var(--muted)]">
            {waiting ? 'Connection dropped. Picking up where it left off…' : `Uploading ${pct}%`}
          </p>
        </div>
      ) : (
        <label className="btn-ghost w-full cursor-pointer">
          {status === 'ready' ? (slot.kind === 'light_clip' ? 'Add another take' : 'Replace') : 'Film or choose a clip'}
          <input type="file" accept="video/*" className="hidden" onChange={(e) => e.target.files?.[0] && pick(e.target.files[0])} />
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
  const [building, setBuilding] = useState(false)
  return (
    <Shell title="Filming brief" back={data ? `/concepts/${data.concept_id}` : '/'}>
      <ErrorText error={error} />
      {data?.format === 'light' && (
        <div className="card">
          <p className="mb-2 text-sm font-medium text-[var(--muted)]">Hooks we'll test on screen</p>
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
        disabled={building}
        onClick={() => {
          setBuilding(true)
          setBuildError(null)
          api<TestT>(`/briefs/${id}/tests`, { method: 'POST' }).then(
            (t) => nav(`/tests/${t.id}`),
            (e) => {
              setBuilding(false)
              setBuildError(e.message)
            },
          )
        }}
      >
        {building ? 'Building…' : 'Build variants'}
      </button>
      <ErrorText error={buildError} />
    </Shell>
  )
}

// ---------- test: review, approve, schedule, status ----------

const STYLES: { id: string; name: string; sample: string }[] = [
  { id: 'classic', name: 'Classic', sample: 'font-bold text-white [text-shadow:0_0_3px_#000,0_0_3px_#000,0_1px_4px_#000]' },
  { id: 'label', name: 'Label', sample: 'rounded bg-white px-1.5 font-bold text-black' },
  { id: 'shade', name: 'Shade', sample: 'rounded bg-black/60 px-1.5 font-bold text-white' },
]

const mediaPath = (url: string) => {
  const u = new URL(url, window.location.origin)
  return u.pathname + u.search
}

function TestPage() {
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
      <Shell title="Test" back="/">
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

  return (
    <Shell title={`Round ${test.round_number}`} back={`/concepts/${test.concept_id}`}>
      {test.verdict && (
        <div className="verdict-panel">
          <div className="verdict-badges">
            <span className={test.verdict.call === 'winner' ? 'pill-winner' : 'pill-queued'}>
              {CALL_LABEL[test.verdict.call] ?? test.verdict.call}
            </span>
            <span className="chip-confidence">{capitalise(test.verdict.confidence)} confidence</span>
          </div>
          {test.verdict.explanation && (
            <div className="verdict-card">
              <h2 className="verdict-label">Verdict</h2>
              <p className="verdict-copy">{test.verdict.explanation}</p>
            </div>
          )}
        </div>
      )}

      {test.status === 'paused' && (
        <div className="card space-y-2 bg-[var(--lime-soft)]">
          <p>This test is paused ({test.paused_reason?.replaceAll('_', ' ')}).</p>
          <button
            className="btn w-full"
            onClick={() => api(`/tests/${id}/resume`, { body: { as_ordinary_reels: false } }).then(reload, (e) => setMsg(e.message))}
          >
            Wait and retry as trial reels
          </button>
          <button
            className="btn-ghost w-full"
            onClick={() => api(`/tests/${id}/resume`, { body: { as_ordinary_reels: true } }).then(reload, (e) => setMsg(e.message))}
          >
            Post as ordinary reels (reaches followers)
          </button>
        </div>
      )}

      {building && (
        <div className="card space-y-2">
          <p className="text-sm font-medium text-[var(--muted)]">On-screen text style (same for every variant)</p>
          <div className="grid grid-cols-3 gap-2">
            {STYLES.map((s) => (
              <button
                key={s.id}
                aria-pressed={test.text_style === s.id}
                onClick={() => test.text_style !== s.id && act(api<TestT>(`/tests/${id}/text-style`, { body: { style: s.id } }))}
                className={`flex h-16 items-center justify-center rounded-xl bg-gradient-to-br from-stone-400 to-stone-600 text-sm ${
                  test.text_style === s.id ? 'ring-2 ring-[var(--ink)] ring-offset-2' : ''
                }`}
              >
                <span className={s.sample}>{s.name}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {building && current && (
        <ReviewCard
          key={current.id + (current.render_path ?? '')}
          v={current}
          position={test.variants.indexOf(current) + 1}
          total={test.variants.length}
          approved={approved}
          onApprove={(caption) =>
            api(`/variants/${current.id}/approve`, { body: { caption } }).then(() => {
              setFocus(null)
              reload()
            })
          }
          onEditHook={(hook_text) => act(api<TestT>(`/variants/${current.id}`, { method: 'PATCH', body: { hook_text } }))}
          onSkip={
            pending.length > 1
              ? () => setFocus(pending[(pending.indexOf(current) + 1) % pending.length].id)
              : undefined
          }
        />
      )}
      {building && pending.length > 1 && (
        <button
          className="btn-ghost w-full"
          disabled={!allRendered}
          onClick={() => act(api<TestT>(`/tests/${id}/approve-all`, { method: 'POST' }))}
        >
          {allRendered ? `Approve all ${pending.length} remaining` : 'Rendering…'}
        </button>
      )}

      <div className="card">
        <p className="mb-2 text-sm font-medium text-[var(--muted)]">
          {building ? `${approved} of ${test.variants.length} approved` : `Status: ${test.status}`}
        </p>
        <ul className="divide-y divide-[var(--hairline-soft)]">
          {test.variants.map((v, i) => (
            <li key={v.id}>
              <button
                className="flex w-full items-center gap-3 py-2 text-left"
                disabled={!building || !!v.approved_at}
                onClick={() => setFocus(v.id)}
              >
                <span className="w-5 shrink-0 text-sm text-[var(--subtle)]">{i + 1}</span>
                <span className="min-w-0 flex-1 truncate">{v.recipe.hook_text}</span>
                <span className="shrink-0 text-sm text-[var(--muted)]">
                  {v.publish
                    ? `${v.publish.status} · ${new Date(v.publish.scheduled_for).toLocaleString([], { weekday: 'short', hour: '2-digit', minute: '2-digit' })}${v.publish.as_trial ? '' : ' · ordinary'}`
                    : v.approved_at
                      ? 'Approved ✓'
                      : v.render_path
                        ? 'To review'
                        : 'Rendering…'}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </div>

      {building && (
        <div className="card space-y-3">
          <p className="font-medium">Schedule</p>
          <p className="text-sm text-[var(--muted)]">Variants go out as trial reels at about the same time each day, in random order.</p>
          <div className="grid grid-cols-2 gap-2">
            <input type="date" className="input" value={start} onChange={(e) => setStart(e.target.value)} />
            <input type="time" className="input" value={time} onChange={(e) => setTime(e.target.value)} />
          </div>
          <button
            className="btn w-full"
            disabled={!allApproved}
            onClick={() => act(api<TestT>(`/tests/${id}/schedule`, { body: { start, time } }))}
          >
            {allApproved ? 'Schedule trial reels' : 'Approve every variant first'}
          </button>
        </div>
      )}
      <ErrorText error={msg} />
    </Shell>
  )
}

// One variant at a time: watch, tweak the words if needed, approve, and the next one appears.
function ReviewCard(props: {
  v: Variant
  position: number
  total: number
  approved: number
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
    <div className="card space-y-3">
      <div className="flex items-center justify-between text-sm text-[var(--muted)]">
        <span>
          Variant {props.position} of {props.total}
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
        <div className="mx-auto flex aspect-[9/16] max-h-[60dvh] items-center justify-center rounded-xl bg-[var(--hairline)] text-[var(--muted)]">
          Rendering…
        </div>
      )}
      {editing ? (
        <div className="space-y-2">
          <label className="label">On-screen hook</label>
          <input className="input" value={hook} maxLength={80} onChange={(e) => setHook(e.target.value)} />
          <div className="flex gap-2">
            <button
              className="btn flex-1"
              disabled={!hook.trim() || hook.trim() === v.recipe.hook_text}
              onClick={() => props.onEditHook(hook.trim())}
            >
              Save and re-render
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
        <button className="block w-full text-left font-medium" onClick={() => setEditing(true)}>
          “{v.recipe.hook_text}” <span className="text-sm font-normal text-[var(--subtle)] underline">edit</span>
        </button>
      )}
      <div>
        <label className="label">Caption</label>
        <textarea className="input text-sm" rows={3} value={caption} onChange={(e) => setCaption(e.target.value)} />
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
            Later
          </button>
        )}
      </div>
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
