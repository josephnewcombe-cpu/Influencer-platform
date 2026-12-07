import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { BrowserRouter, Link, Route, Routes, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import {
  api,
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

// What the sign-in screen says when a trip to Instagram or an emailed link comes back.
const NOTICES: Record<string, string> = {
  'signin=uninvited_google': "That Google account's email isn't on the pilot yet. Use the email we invited.",
  'signin=expired': 'That took too long, so we stopped for safety. Try again.',
  'signin=cancelled': 'Sign-in was cancelled. You can try again whenever you like.',
  'signin=failed': "Google didn't answer properly. Try again in a minute.",
  'signin=uninvited': "That Instagram account isn't on the pilot yet. Sign in with the email we invited instead.",
  'connect=expired': 'That took too long, so we stopped for safety. Try again.',
  'connect=cancelled': 'Instagram was not connected. You can try again whenever you like.',
  'connect=noaccount':
    "We couldn't find an Instagram account to connect. It needs to be a Creator or Business account, linked to a Facebook Page you manage. Fix that in the Instagram app, then try again.",
  'connect=taken': 'That Instagram account is already connected to a different sign-in.',
  'connect=failed': "Instagram didn't answer properly. Try again in a minute.",
}

function useNotice() {
  const [notice] = useState(() => {
    const q = window.location.search.slice(1)
    const text = NOTICES[q] ?? null
    if (q.startsWith('connect=') || q.startsWith('signin=')) window.history.replaceState(null, '', '/')
    return text
  })
  return notice
}

function Notice({ text }: { text: string | null }) {
  return text ? <p className="rounded-xl bg-amber-50 p-3 text-sm ring-1 ring-amber-200">{text}</p> : null
}

function SignIn() {
  const [email, setEmail] = useState('')
  const [sent, setSent] = useState<{ dev_link?: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const options = useLoad(() => api<{ instagram: boolean; google?: boolean; invite_only: boolean }>('/auth/options'))
  const notice = useNotice()

  if (sent)
    return (
      <Shell title="Check your email">
        <div className="card space-y-3">
          <p>
            If <b>{email}</b> is on the list, a sign-in link is on its way. It works once and lasts 15 minutes.
          </p>
          <p className="text-sm text-stone-500">Open it on this phone. Nothing after a minute? Check spam, then try again.</p>
          {sent.dev_link && (
            <a className="btn w-full" href={sent.dev_link}>
              Open the link (development only)
            </a>
          )}
          <button className="btn-ghost w-full" onClick={() => setSent(null)}>
            Use a different email
          </button>
        </div>
      </Shell>
    )

  return (
    <Shell title="Find your audience faster">
      <p className="text-stone-600">
        Film once, test several versions as trial reels, and get a plain answer on what to do next.
      </p>
      <Notice text={notice} />
      <form
        className="card space-y-4"
        onSubmit={async (e) => {
          e.preventDefault()
          setBusy(true)
          setError(null)
          try {
            setSent(await api<{ dev_link?: string }>('/auth/email/start', { body: { email } }))
          } catch (err) {
            setError((err as Error).message)
          } finally {
            setBusy(false)
          }
        }}
      >
        <div>
          <label className="label" htmlFor="email">
            Your email
          </label>
          <input
            id="email"
            className="input"
            type="email"
            inputMode="email"
            autoComplete="email"
            autoCapitalize="none"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </div>
        <button className="btn w-full" disabled={busy || !email.includes('@')}>
          {busy ? 'Sending…' : 'Email me a sign-in link'}
        </button>
        <p className="text-sm text-stone-500">
          No password. {options.data?.invite_only ? 'The pilot is invite-only for now.' : 'New here? This also creates your account.'}
        </p>
        <ErrorText error={error} />
      </form>
      {options.data?.google && (
        <button
          className="btn-ghost w-full"
          onClick={() =>
            api<{ url: string }>('/auth/google/login').then(
              (r) => (window.location.href = r.url),
              (e) => setError(e.message),
            )
          }
        >
          Continue with Google
        </button>
      )}
      {options.data?.instagram && (
        <button
          className="btn-ghost w-full"
          onClick={() =>
            api<{ url: string }>('/auth/meta/login').then(
              (r) => (window.location.href = r.url),
              (e) => setError(e.message),
            )
          }
        >
          Continue with Instagram
        </button>
      )}
    </Shell>
  )
}

// Landing page for the emailed link. The token is sent by a button-free POST from this page,
// not by merely loading the address, so a mail scanner that previews links cannot use it up.
function SignInLink({ onDone }: { onDone: () => void }) {
  const [params] = useSearchParams()
  const nav = useNavigate()
  const [error, setError] = useState<string | null>(null)
  const token = params.get('token')
  useEffect(() => {
    if (!token) return
    let cancelled = false
    api('/auth/email/verify', { body: { token } }).then(
      () => {
        if (cancelled) return
        nav('/', { replace: true })
        onDone()
      },
      (e) => !cancelled && setError(e.message),
    )
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token])
  if (!token || error)
    return (
      <Shell title="That link didn't work">
        <div className="card space-y-3">
          <p>{error ?? 'The sign-in link is incomplete.'}</p>
          <a className="btn w-full" href="/">
            Get a new link
          </a>
        </div>
      </Shell>
    )
  return (
    <Shell title="Signing you in…">
      <p className="text-stone-500">One moment.</p>
    </Shell>
  )
}

function DeletionStatus() {
  const [params] = useSearchParams()
  const status = useLoad(() => api<{ completed_on: string }>(`/auth/deletion-status?code=${encodeURIComponent(params.get('code') ?? '')}`))
  return (
    <Shell title="Data deletion">
      <div className="card space-y-2">
        {status.data ? (
          <>
            <p>Your data has been deleted.</p>
            <p className="text-sm text-stone-500">
              Completed on {status.data.completed_on}. That covers your account, your connected Instagram details, your clips
              and every result we held.
            </p>
          </>
        ) : (
          <p>{status.error ? "We don't recognise that confirmation code." : 'Checking…'}</p>
        )}
      </div>
    </Shell>
  )
}

// First run, in four short steps: you, Instagram, who you film for, which groups to test.
const SETUP_STEPS = 4

function Steps({ n }: { n: number }) {
  return (
    <div aria-label={`Step ${n} of ${SETUP_STEPS}`}>
      <p className="mb-1 text-sm text-stone-500">
        Step {n} of {SETUP_STEPS}
      </p>
      <div className="flex gap-1">
        {Array.from({ length: SETUP_STEPS }, (_, i) => (
          <div key={i} className={`h-1 flex-1 rounded-full ${i < n ? 'bg-stone-900' : 'bg-stone-200'}`} />
        ))}
      </div>
    </div>
  )
}

function Welcome({ onStart }: { onStart: () => void }) {
  const how = [
    ['Film once', 'We tell you what to film. One short shoot is enough.'],
    ['We make the versions', 'Your clip becomes several reels with different openings, posted as trial reels so your followers don’t see them.'],
    ['You get a plain answer', 'After a few days: keep going with a winner, keep testing, or try something new.'],
  ]
  return (
    <Shell title="Find out what works, faster">
      <div className="card space-y-4">
        {how.map(([head, body], i) => (
          <div key={head} className="flex gap-3">
            <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-stone-900 text-sm font-medium text-white">
              {i + 1}
            </span>
            <div>
              <p className="font-medium">{head}</p>
              <p className="text-sm text-stone-600">{body}</p>
            </div>
          </div>
        ))}
      </div>
      <p className="text-sm text-stone-500">
        Setting up takes about two minutes: your name, your Instagram, and who you make videos for. Nothing is posted
        without your OK.
      </p>
      <button className="btn w-full" onClick={onStart}>
        Get started
      </button>
    </Shell>
  )
}

const GOALS = [
  ['grow', 'Grow my following', 'We judge each reel by how often people share it.'],
  ['sell', 'Sell something', 'We judge each reel by how often people save it.'],
  ['brand', 'Win brand deals', 'We judge each reel by how much of it people watch.'],
] as const

function Profile({ onDone }: { onDone: () => void }) {
  const [started, setStarted] = useState(false)
  const [name, setName] = useState('')
  const [goal, setGoal] = useState<'grow' | 'sell' | 'brand'>('grow')
  const [error, setError] = useState<string | null>(null)
  if (!started) return <Welcome onStart={() => setStarted(true)} />
  return (
    <Shell title="About you">
      <Steps n={1} />
      <div className="card space-y-4">
        <div>
          <label className="label" htmlFor="name">
            Your first name
          </label>
          <input id="name" className="input" autoComplete="given-name" value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div>
          <span className="label">What do you want most from Instagram right now?</span>
          <div className="space-y-2">
            {GOALS.map(([g, head, hint]) => (
              <button
                key={g}
                onClick={() => setGoal(g)}
                aria-pressed={goal === g}
                className={`w-full rounded-xl border px-3 py-3 text-left ${goal === g ? 'border-stone-900 bg-stone-900 text-white' : 'border-stone-300'}`}
              >
                <span className="block font-medium">{head}</span>
                <span className={`block text-sm ${goal === g ? 'text-stone-300' : 'text-stone-500'}`}>{hint}</span>
              </button>
            ))}
          </div>
          <p className="mt-2 text-sm text-stone-500">You can change this later.</p>
        </div>
        <button
          className="btn w-full"
          disabled={name.trim().length < 1}
          onClick={() => api('/me', { method: 'PATCH', body: { display_name: name, goal } }).then(onDone, (e) => setError(e.message))}
        >
          Next
        </button>
        <ErrorText error={error} />
      </div>
    </Shell>
  )
}

const VIEWER_EXAMPLES = ['mums of toddlers', 'new runners', 'first-time home buyers']
const FEELING_EXAMPLES = ['They feel alone at 3am', 'They think they’re too slow to join a club', 'They’re scared of getting it wrong']

function Examples({ items, onPick }: { items: string[]; onPick: (s: string) => void }) {
  return (
    <div className="mt-2 flex flex-wrap gap-2">
      {items.map((s) => (
        <button key={s} type="button" onClick={() => onPick(s)} className="rounded-full border border-stone-300 px-3 py-1 text-sm text-stone-600">
          {s}
        </button>
      ))}
    </div>
  )
}

function Onboarding({ onDone }: { onDone: () => void }) {
  const [viewer, setViewer] = useState('')
  const [feeling, setFeeling] = useState('')
  const [suggestions, setSuggestions] = useState<string[] | null>(null)
  const [picked, setPicked] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const [thinking, setThinking] = useState(false)
  useNotice() // tidies ?connect=ok out of the address bar after the trip to Instagram

  if (suggestions)
    return (
      <Shell title="Which groups should we test?">
        <Steps n={4} />
        <p className="text-stone-600">
          These are groups your videos could be for. Pick up to three and your first tests will show which one responds
          best. You can change them later.
        </p>
        {suggestions.map((s) => (
          <button
            key={s}
            onClick={() => setPicked((p) => (p.includes(s) ? p.filter((x) => x !== s) : p.length < 3 ? [...p, s] : p))}
            aria-pressed={picked.includes(s)}
            className={`card flex w-full items-center gap-3 text-left ${picked.includes(s) ? 'ring-2 ring-stone-900' : ''}`}
          >
            <span
              className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-sm ${picked.includes(s) ? 'border-stone-900 bg-stone-900 text-white' : 'border-stone-300'}`}
            >
              {picked.includes(s) ? '✓' : ''}
            </span>
            <span>{s}</span>
          </button>
        ))}
        <p className="text-sm text-stone-500">{picked.length} of 3 picked</p>
        <button
          className="btn w-full"
          disabled={!picked.length}
          onClick={() => api('/me/hypotheses', { body: { labels: picked } }).then(onDone, (e) => setError(e.message))}
        >
          Finish
        </button>
        <ErrorText error={error} />
      </Shell>
    )

  return (
    <Shell title="Who do you make videos for?">
      <Steps n={3} />
      <div className="card space-y-4">
        <div>
          <label className="label" htmlFor="viewer">
            Picture one person you’d love to reach. Who are they?
          </label>
          <input id="viewer" className="input" placeholder="e.g. mums of toddlers" value={viewer} onChange={(e) => setViewer(e.target.value)} />
          <Examples items={VIEWER_EXAMPLES} onPick={setViewer} />
        </div>
        <div>
          <label className="label" htmlFor="feeling">
            What’s on their mind that your videos speak to? <span className="font-normal text-stone-400">(optional)</span>
          </label>
          <textarea
            id="feeling"
            className="input"
            rows={3}
            placeholder="A worry, a wish or a frustration, in your own words"
            value={feeling}
            onChange={(e) => setFeeling(e.target.value)}
          />
          <Examples items={FEELING_EXAMPLES} onPick={setFeeling} />
        </div>
        <p className="text-sm text-stone-500">A rough answer is fine. We use it to suggest groups to test next.</p>
        <button
          className="btn w-full"
          disabled={viewer.trim().length < 2 || thinking}
          onClick={() => {
            setThinking(true)
            setError(null)
            api<{ suggestions: string[] }>('/me/onboarding', { method: 'PUT', body: { viewer, feeling } })
              .then(
                (r) => {
                  setSuggestions(r.suggestions)
                  setPicked(r.suggestions.slice(0, 1))
                },
                (e) => setError(e.message),
              )
              .finally(() => setThinking(false))
          }}
        >
          {thinking ? 'Finding groups…' : 'Next'}
        </button>
        <ErrorText error={error} />
      </div>
    </Shell>
  )
}

function Connect() {
  const [error, setError] = useState<string | null>(null)
  const notice = useNotice()
  return (
    <Shell title="Connect your Instagram">
      <Steps n={2} />
      <Notice text={notice} />
      <div className="card space-y-3">
        <p>We read how your past reels did, post your test versions as trial reels, and read their results. You approve every post first.</p>
        <div>
          <p className="label">Before you tap the button, check:</p>
          <ul className="space-y-1 text-sm text-stone-600">
            <li>• Your Instagram is a Creator or Business account (Instagram settings → Account type and tools).</li>
            <li>• It’s linked to a Facebook Page (Instagram → Edit profile → Page).</li>
            <li>• You know your Facebook login. Instagram connects through Facebook.</li>
          </ul>
        </div>
        <button
          className="btn w-full"
          onClick={() =>
            api<{ url: string }>('/auth/meta/login').then(
              (r) => (window.location.href = r.url),
              (e) => setError(e.message),
            )
          }
        >
          Continue with Facebook
        </button>
        <p className="text-sm text-stone-500">On the Facebook screen, tick your Page and your Instagram account, and allow everything it asks for.</p>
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
  useNotice() // tidies ?connect=ok out of the address bar after the trip to Instagram
  const audit = useLoad(() => api<Audit>('/me/audit'))
  const concepts = useLoad(() => api<Concept[]>('/concepts'))
  const alerts = useLoad(() => api<Alert[]>('/me/alerts'))
  const verdicts = useLoad(() => api<VerdictT[]>('/me/verdicts'))
  const audiences = useLoad(() => api<Hypothesis[]>('/me/hypotheses'))
  const playbook = useLoad(() => api<PlaybookItem[]>('/me/playbook'))
  const [idea, setIdea] = useState('')
  const [reading, setReading] = useState(false)
  const testAudience = (h: Hypothesis) =>
    api<Concept>('/concepts', { body: { idea: `For ${h.label}`, hypothesis_id: h.id } }).then((c) => nav(`/concepts/${c.id}`))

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

      <section className="card">
        <div className="mb-2 flex items-center justify-between">
          <h2 className="font-semibold">Audiences</h2>
          <button
            className="text-sm text-stone-500 underline disabled:opacity-40"
            disabled={reading}
            onClick={() => {
              setReading(true)
              api('/me/hypotheses/refresh', { method: 'POST' })
                .then(audiences.reload, () => {})
                .finally(() => setReading(false))
            }}
          >
            {reading ? 'Reading comments…' : 'Re-read comments'}
          </button>
        </div>
        {audiences.data?.filter((h) => h.status !== 'dropped').length === 0 && (
          <p className="text-sm text-stone-500">No audiences yet.</p>
        )}
        <ul className="space-y-3">
          {audiences.data
            ?.filter((h) => h.status !== 'dropped')
            .map((h) => (
              <li key={h.id} className="rounded-xl bg-stone-100 p-3">
                <p className="font-medium">{h.label}</p>
                <p className="mt-1 text-sm text-stone-600">
                  {h.status === 'confirmed' ? 'Confirmed' : h.source === 'comments' ? 'Spotted in your comments' : 'Your guess'}
                  {h.comment_posts >= 2 && ` · ${h.comment_count} comments across ${h.comment_posts} reels`}
                  {h.tests_won > 0 && ` · ${h.tests_won} winning test${h.tests_won > 1 ? 's' : ''}`}
                  {h.tests_flat > 0 && ` · ${h.tests_flat} flat test${h.tests_flat > 1 ? 's' : ''}`}
                </p>
                <div className="mt-2 flex gap-4 text-sm">
                  <button className="font-medium underline" onClick={() => testAudience(h)}>
                    Test this audience
                  </button>
                  <button
                    className="text-stone-500 underline"
                    onClick={() => api(`/hypotheses/${h.id}/drop`, { method: 'POST' }).then(audiences.reload)}
                  >
                    Not for me
                  </button>
                </div>
              </li>
            ))}
        </ul>
      </section>

      {!!playbook.data?.length && (
        <section className="card">
          <h2 className="mb-2 font-semibold">Your playbook</h2>
          <ul className="space-y-2">
            {playbook.data.map((p) => (
              <li key={p.id} className="flex gap-2 text-sm">
                <span
                  className={`mt-0.5 h-fit shrink-0 rounded-full px-2 py-0.5 text-xs font-medium ${
                    p.outcome === 'works' ? 'bg-green-100 text-green-800' : 'bg-stone-200 text-stone-700'
                  }`}
                >
                  {p.outcome === 'works' ? 'Works' : p.outcome === 'spent' ? 'Spent' : 'Flat'}
                </span>
                <span>{p.finding}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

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

      <footer className="space-y-2 pt-8 text-center text-sm text-stone-400">
        {me.email && <p>Signed in as {me.email}</p>}
        <p className="space-x-4">
          <button className="underline" onClick={() => api('/auth/logout', { method: 'POST' }).then(reloadMe)}>
            Sign out
          </button>
          <button
            className="underline"
            onClick={async () => {
              if (!confirm('Delete your account and all your data? This cannot be undone.')) return
              await api('/me', { method: 'DELETE' })
              reloadMe()
            }}
          >
            Delete my data
          </button>
        </p>
      </footer>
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
          <span className="text-sm text-stone-500">{t.status}</span>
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
          <p className="text-sm text-stone-500">The next brief stays close to what won and changes one thing at a time.</p>
        )}
        <button className="btn w-full" disabled={busy} onClick={() => newBrief('light')}>
          Quick: one clip, several hooks
        </button>
        <button className="btn-ghost w-full" disabled={busy} onClick={() => newBrief('full')}>
          Full: openers, core, endings (10–15 min)
        </button>
        {busy && <p className="text-sm text-stone-500">Writing your brief…</p>}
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
      <p className="text-sm font-medium text-stone-500">
        {SLOT_LABEL[slot.kind] ?? slot.kind} {slot.kind !== 'core' && slot.kind !== 'light_clip' ? slot.position + 1 : ''}
      </p>
      <p>{slot.instruction}</p>
      {status === 'ready' && <p className="text-sm text-green-700">Uploaded ✓</p>}
      {status === 'rejected' && <p className="text-sm text-red-700">{slot.clip?.reject_reason}</p>}
      {pct !== null ? (
        <div>
          <div className="h-2 overflow-hidden rounded bg-stone-200">
            <div className="h-full bg-stone-900 transition-all" style={{ width: `${pct}%` }} />
          </div>
          <p className="mt-1 text-sm text-stone-500">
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
        <div className="card">
          <p className="text-sm text-stone-500">Verdict · {test.verdict.confidence} confidence</p>
          <p className="text-lg font-semibold">{CALL_LABEL[test.verdict.call] ?? test.verdict.call}</p>
          {test.verdict.explanation && <p className="mt-1 text-stone-700">{test.verdict.explanation}</p>}
        </div>
      )}

      {test.status === 'paused' && (
        <div className="card space-y-2 bg-amber-50 ring-amber-200">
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
          <p className="text-sm font-medium text-stone-500">On-screen text style (same for every variant)</p>
          <div className="grid grid-cols-3 gap-2">
            {STYLES.map((s) => (
              <button
                key={s.id}
                aria-pressed={test.text_style === s.id}
                onClick={() => test.text_style !== s.id && act(api<TestT>(`/tests/${id}/text-style`, { body: { style: s.id } }))}
                className={`flex h-16 items-center justify-center rounded-xl bg-gradient-to-br from-stone-400 to-stone-600 text-sm ${
                  test.text_style === s.id ? 'ring-2 ring-stone-900 ring-offset-2' : ''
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
        <p className="mb-2 text-sm font-medium text-stone-500">
          {building ? `${approved} of ${test.variants.length} approved` : `Status: ${test.status}`}
        </p>
        <ul className="divide-y divide-stone-100">
          {test.variants.map((v, i) => (
            <li key={v.id}>
              <button
                className="flex w-full items-center gap-3 py-2 text-left"
                disabled={!building || !!v.approved_at}
                onClick={() => setFocus(v.id)}
              >
                <span className="w-5 shrink-0 text-sm text-stone-400">{i + 1}</span>
                <span className="min-w-0 flex-1 truncate">{v.recipe.hook_text}</span>
                <span className="shrink-0 text-sm text-stone-500">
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
          <p className="text-sm text-stone-500">Variants go out as trial reels at about the same time each day, in random order.</p>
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
      <div className="flex items-center justify-between text-sm text-stone-500">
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
        <div className="mx-auto flex aspect-[9/16] max-h-[60dvh] items-center justify-center rounded-xl bg-stone-200 text-stone-500">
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
          “{v.recipe.hook_text}” <span className="text-sm font-normal text-stone-400 underline">edit</span>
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
    api<Me>('/me').then(setMe, () => setMe('none'))
  }, [])
  useEffect(loadMe, [loadMe])

  const signedIn = () => {
    if (me === null) return null
    if (me === 'none') return <SignIn />
    if (!me.display_name) return <Profile onDone={loadMe} />
    // Instagram before the questions: it is the step most likely to need fixing, so find out early.
    if (!me.instagram) return <Connect />
    if (!me.onboarding?.viewer) return <Onboarding onDone={loadMe} />
    return (
      <Routes>
        <Route path="/" element={<Home me={me} reloadMe={loadMe} />} />
        <Route path="/concepts/:id" element={<ConceptPage />} />
        <Route path="/briefs/:id" element={<BriefPage />} />
        <Route path="/tests/:id" element={<TestPage />} />
      </Routes>
    )
  }
  return (
    <Routes>
      <Route path="/signin" element={<SignInLink onDone={loadMe} />} />
      <Route path="/deletion" element={<DeletionStatus />} />
      <Route path="*" element={signedIn()} />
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
