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
    "Facebook shared a Page with us, but there's no Instagram account linked to it. In Instagram go to Edit profile, then Page, and link your Facebook Page. Your Instagram also needs to be a Creator or Business account. Then try again.",
  'connect=nopage':
    "Facebook didn't share a Page with us. Try again, and on Facebook's screen choose your Page and your Instagram account when it asks which ones to share. If you have no Facebook Page yet, create one and link it in Instagram under Edit profile, then Page.",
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
  return text ? <p className="rounded-[20px] border border-[var(--border-ideas)] bg-white p-4 text-sm">{text}</p> : null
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
const SETUP_STEPS = ['About you', 'Instagram', 'Your viewer', 'Groups to test']

const NEXT_ARROW = (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
    <line x1="5" y1="12" x2="19" y2="12" />
    <polyline points="12 5 19 12 12 19" />
  </svg>
)

// The main button of a setup screen: label on the left, arrow on the right.
function SetupButton(props: { onClick: () => void; disabled?: boolean; children: ReactNode }) {
  return (
    <button type="button" className="btn-pill-dark" onClick={props.onClick} disabled={props.disabled}>
      <span>{props.children}</span>
      {NEXT_ARROW}
    </button>
  )
}

// One screen of setup: name and progress on top, the question, cards, then the main button.
function SetupShell(props: { step?: number; done?: boolean; corner?: ReactNode; top?: ReactNode; title: ReactNode; lead?: string; children: ReactNode; footer: ReactNode }) {
  const { step, done, corner, top, title, lead, children, footer } = props
  return (
    <main className="setup">
      <header className="top-bar">
        <span className="brand-mark">Creator testing</span>
        {step ? (
          <div className="step-indicator" aria-label={`Step ${step} of ${SETUP_STEPS.length}, ${SETUP_STEPS[step - 1]}`}>
            <span className="step-text">
              Step {step} of {SETUP_STEPS.length}
            </span>
            <div className="step-bars" aria-hidden>
              {SETUP_STEPS.map((s, i) => (
                <span key={s} className={`step-bar ${done || i < step - 1 ? 'is-done' : i === step - 1 ? 'is-current' : ''}`} />
              ))}
            </div>
          </div>
        ) : (
          corner
        )}
      </header>
      <div className="screen-header">
        {top}
        <h1 className="screen-title">{title}</h1>
        {lead && <p className="screen-sub">{lead}</p>}
      </div>
      {children}
      <div className="action-area">{footer}</div>
    </main>
  )
}

function Welcome({ onStart }: { onStart: () => void }) {
  const how = [
    ['tag-idea', 'Film once', 'We tell you what to film. One short shoot is enough.'],
    ['tag-test', 'We make the versions', 'Your clip becomes several reels with different openings, posted as trial reels so your followers don’t see them.'],
    ['tag-learn', 'You get a plain answer', 'After a few days: keep going with a winner, keep testing, or try something new.'],
  ]
  return (
    <SetupShell
      corner={<span className="tag tag-test">Trial reels</span>}
      title="Find out what works, faster"
      lead="Stop guessing which reel will land. Test a few versions and let the numbers tell you."
      footer={
        <>
          <SetupButton onClick={onStart}>Get started</SetupButton>
          <p className="btn-caption">About two minutes. Nothing is posted without your OK.</p>
        </>
      }
    >
      <div className="scard">
        <div className="point-list">
          {how.map(([tag, head, body], i) => (
            <div key={head} className="point-row">
              <div className="point-head">
                <span className={`tag ${tag}`}>{i + 1}</span>
                <span className="point-title">{head}</span>
              </div>
              <p className="point-desc">{body}</p>
            </div>
          ))}
        </div>
      </div>
    </SetupShell>
  )
}

const GOALS = [
  ['grow', 'Grow my following', 'We judge each reel by how often people share it.'],
  ['sell', 'Sell something', 'We judge each reel by how often people save it.'],
  ['brand', 'Win brand deals', 'We judge each reel by how much of it people watch.'],
] as const

// A big tappable choice with a filled dot on the left when chosen.
function Choice(props: { on: boolean; onClick: () => void; head: string; hint?: string; multi?: boolean }) {
  const { on, onClick, head, hint, multi } = props
  return (
    <button type="button" onClick={onClick} role={multi ? 'checkbox' : 'radio'} aria-checked={on} className={`choice-card ${on ? 'is-selected' : ''}`}>
      <span className="choice-radio" aria-hidden>
        <span className="choice-radio-dot" />
      </span>
      <span className="choice-copy">
        <span className="choice-title">{head}</span>
        {hint && <span className="choice-desc">{hint}</span>}
      </span>
    </button>
  )
}

function Profile({ onDone }: { onDone: () => void }) {
  const [started, setStarted] = useState(false)
  const [name, setName] = useState('')
  const [goal, setGoal] = useState<'grow' | 'sell' | 'brand'>('grow')
  const [error, setError] = useState<string | null>(null)
  if (!started) return <Welcome onStart={() => setStarted(true)} />
  return (
    <SetupShell
      step={1}
      title="First, a bit about you"
      footer={
        <SetupButton
          disabled={name.trim().length < 1}
          onClick={() => api('/me', { method: 'PATCH', body: { display_name: name, goal } }).then(onDone, (e) => setError(e.message))}
        >
          Next
        </SetupButton>
      }
    >
      <div className="scard">
        <div className="field-group">
          <label className="field-label" htmlFor="name">
            Your first name
          </label>
          <input id="name" className="text-input" autoComplete="given-name" placeholder="Your first name" value={name} onChange={(e) => setName(e.target.value)} />
        </div>
      </div>
      <div className="scard">
        <span className="field-label">What do you want most from Instagram right now?</span>
        <div className="choice-list" role="radiogroup" aria-label="What do you want most from Instagram right now?">
          {GOALS.map(([g, head, hint]) => (
            <Choice key={g} on={goal === g} onClick={() => setGoal(g)} head={head} hint={hint} />
          ))}
        </div>
        <p className="helper-note">You can change this later.</p>
      </div>
      <ErrorText error={error} />
    </SetupShell>
  )
}

const VIEWER_EXAMPLES = ['mums of toddlers', 'new runners', 'first-time home buyers']
const FEELING_EXAMPLES = ['They feel alone at 3am', 'They think they’re too slow to join a club', 'They’re scared of getting it wrong']

function Examples({ items, value, onPick }: { items: string[]; value: string; onPick: (s: string) => void }) {
  return (
    <div className="chip-group">
      {items.map((s) => (
        <button key={s} type="button" onClick={() => onPick(s)} className={`btn-pill-sm ${value === s ? 'is-selected' : ''}`}>
          {s}
        </button>
      ))}
    </div>
  )
}

function Onboarding({ name, onDone }: { name: string | null; onDone: () => void }) {
  const [viewer, setViewer] = useState('')
  const [feeling, setFeeling] = useState('')
  const [suggestions, setSuggestions] = useState<string[] | null>(null)
  const [picked, setPicked] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const [thinking, setThinking] = useState(false)
  const [finished, setFinished] = useState(false)
  useNotice() // tidies ?connect=ok out of the address bar after the trip to Instagram

  if (finished)
    return (
      <SetupShell
        step={4}
        done
        top={
          <span className="status-pill">
            <span className="pulse-dot" aria-hidden />
            Reading your past reels
          </span>
        }
        title={`You’re all set${name ? `, ${name}` : ''}`}
        lead="We’re reading your past reels now. In a minute you’ll see what already works for you."
        footer={<SetupButton onClick={onDone}>Go to my home screen</SetupButton>}
      >
        <div className="scard card-highlight">
          <span className="card-label">What happens next</span>
          <div className="next-list">
            <div className="next-row">
              <span className="next-icon" aria-hidden>
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
                  <polygon points="5 3 19 12 5 21 5 3" />
                </svg>
              </span>
              <p className="next-text">
                <strong>Start a test with no filming:</strong> pick one of your best reels and we write five new openings.
              </p>
            </div>
            <div className="next-row">
              <span className="next-icon" aria-hidden>
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5" />
                  <path d="M9 18h6" />
                  <path d="M10 22h4" />
                </svg>
              </span>
              <p className="next-text">
                <strong>Or add an idea</strong> and get a filming brief.
              </p>
            </div>
          </div>
        </div>
      </SetupShell>
    )

  if (suggestions)
    return (
      <SetupShell
        step={4}
        title="Which groups should we test?"
        lead="These are groups your videos could be for. Pick up to three and your first tests will show which one responds best."
        footer={
          <>
            <SetupButton
              disabled={!picked.length}
              onClick={() => api('/me/hypotheses', { body: { labels: picked } }).then(() => setFinished(true), (e) => setError(e.message))}
            >
              Finish
            </SetupButton>
            <p className="btn-caption">{picked.length} of 3 picked · you can change them later</p>
          </>
        }
      >
        <div className="scard">
          <div className="choice-list is-first">
            {suggestions.map((s) => (
              <Choice
                key={s}
                multi
                on={picked.includes(s)}
                head={s}
                onClick={() => setPicked((p) => (p.includes(s) ? p.filter((x) => x !== s) : p.length < 3 ? [...p, s] : p))}
              />
            ))}
          </div>
        </div>
        <ErrorText error={error} />
      </SetupShell>
    )

  return (
    <SetupShell
      step={3}
      title="Who do you make videos for?"
      lead="A rough answer is fine. We use it to suggest groups to test next."
      footer={
        <SetupButton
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
        </SetupButton>
      }
    >
      <div className="scard">
        <div className="field-group">
          <label className="field-label" htmlFor="viewer">
            Picture one person you’d love to reach. Who are they?
          </label>
          <input id="viewer" className="text-input" placeholder="e.g. new runners" value={viewer} onChange={(e) => setViewer(e.target.value)} />
          <Examples items={VIEWER_EXAMPLES} value={viewer} onPick={setViewer} />
        </div>
      </div>
      <div className="scard">
        <div className="field-group">
          <label className="field-label" htmlFor="feeling">
            What’s on their mind that your videos speak to?
            <span className="field-optional">(optional)</span>
          </label>
          <textarea
            id="feeling"
            className="text-area"
            placeholder="e.g. They think they’re too slow to join a club"
            value={feeling}
            onChange={(e) => setFeeling(e.target.value)}
          />
          <Examples items={FEELING_EXAMPLES} value={feeling} onPick={setFeeling} />
        </div>
      </div>
      <ErrorText error={error} />
    </SetupShell>
  )
}

function Connect() {
  const [error, setError] = useState<string | null>(null)
  const [ticked, setTicked] = useState<string[]>([])
  const notice = useNotice()
  const checks = [
    ['Your Instagram is a Creator or Business account', 'Instagram settings → Account type and tools'],
    ['It’s linked to a Facebook Page', 'Instagram → Edit profile → Page'],
    ['You know your Facebook login', 'Instagram connects through Facebook'],
  ]
  return (
    <SetupShell
      step={2}
      title="Connect your Instagram"
      lead="We read how your past reels did, post your test versions as trial reels, and read their results."
      footer={
        <>
          <SetupButton
            onClick={() =>
              api<{ url: string }>('/auth/meta/login').then(
                (r) => (window.location.href = r.url),
                (e) => setError(e.message),
              )
            }
          >
            Continue with Facebook
          </SetupButton>
          <p className="btn-caption">On the Facebook screen, tick your Page and Instagram account and allow everything.</p>
        </>
      }
    >
      <Notice text={notice} />
      <div className="scard">
        <span className="card-label">Before you continue, check:</span>
        <div className="check-list">
          {checks.map(([head, where]) => {
            const on = ticked.includes(head)
            return (
              <button
                key={head}
                type="button"
                className={`check-item ${on ? 'is-checked' : ''}`}
                aria-pressed={on}
                onClick={() => setTicked((t) => (on ? t.filter((x) => x !== head) : [...t, head]))}
              >
                <span className="check-box" aria-hidden>
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <polyline points="20 6 9 17 4 12" />
                  </svg>
                </span>
                <span className="choice-copy">
                  <span className="check-text">{head}</span>
                  <span className="choice-desc">{where}</span>
                </span>
              </button>
            )
          })}
        </div>
      </div>
      <div className="trust-banner">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
          <polyline points="9 12 11 14 15 10" />
        </svg>
        <span>You approve every post first. We never post on our own.</span>
      </div>
      <ErrorText error={error} />
    </SetupShell>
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
      patterns: { tag: string; value: string; finding: string; outcome: 'works' | 'avoid'; reels: number }[]
      reels_watched: number
    }

type Theme = { id: string; kind: string; label: string; comment_count: number; reels: number; examples: string[]; idea: string | null }
const THEME_KIND: Record<string, string> = { question: 'They ask', request: 'They want', objection: 'They doubt', topic: 'They talk about' }

type Reel = {
  id: string
  caption: string | null
  permalink: string | null
  published_at: string
  is_trial: boolean
  ours: boolean
  value: number | null
  reach: number | null
  watched: boolean
  summary: string | null
  intent: string | null
  objective: string | null
  tags: Record<string, string | null> | null
  comment_themes: string[]
  plan: { concept: string; audience: string | null; hook: string | null; round: number; test_id: string } | null
}
const OBJECTIVE: Record<string, string> = { grow: 'Reach new people', sell: 'Sell', brand: 'Brand fit', community: 'For followers', other: 'Other' }
const metricWord = (m: string) => (m === 'shares_per_reach' ? 'shares' : m === 'saves_per_reach' ? 'saves' : 'watch-share points')

type Growth = {
  followers: number | null
  gained_7d: number | null
  gained_30d: number | null
  days: { day: string; followers: number | null; gained: number | null }[]
  markers: { day: string; kind: 'test' | 'winner'; label: string; test_id: string }[]
  predictor: { metric: string | null; message: string } | null
}

const ARROW = (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
    <line x1="5" y1="12" x2="19" y2="12" />
    <polyline points="12 5 19 12 12 19" />
  </svg>
)
const STAR = <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2" />
const BULB = (
  <>
    <path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5" />
    <path d="M9 18h6" />
    <path d="M10 22h4" />
  </>
)
const Line = ({ children, ...p }: { children: ReactNode } & React.SVGProps<SVGSVGElement>) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden {...p}>
    {children}
  </svg>
)
const LearnTag = () => (
  <span className="tag tag-learn">
    <Line>{STAR}</Line>
    Learn
  </span>
)
const ago = (iso: string) => {
  const days = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 86400000))
  if (days < 1) return 'today'
  if (days < 14) return `${days} day${days === 1 ? '' : 's'} ago`
  if (days < 60) return `${Math.round(days / 7)} weeks ago`
  return `${Math.round(days / 30)} months ago`
}

// Followers: the total, new followers per day as bars, and a dot on each day a test started or a winner was called.
function GrowthCard({ g }: { g: Growth }) {
  const days = g.days.filter((d) => d.gained != null).slice(-30)
  const max = Math.max(1, ...days.map((d) => d.gained ?? 0))
  const marks = new Map(g.markers.map((m) => [m.day, m]))
  const tests = g.markers.filter((m) => m.kind === 'test').length
  const winners = g.markers.filter((m) => m.kind === 'winner').length
  const perDay = (n: number, over: number) => `${Math.round(n / over)} per day`
  return (
    <section className="jcard" aria-label="Followers">
      <span className="card-label">Followers</span>
      <div className="follower-figure-row">
        <span className="follower-figure">{g.followers?.toLocaleString() ?? '–'}</span>
        <span className="follower-total-label">Total followers</span>
      </div>
      {days.length > 1 ? (
        <>
          <div className="chart-wrap is-static" role="img" aria-label={`New followers per day over the last ${days.length} days.`}>
            <div className="chart-tooltip">New followers per day</div>
            {days.map((d) => {
              const h = Math.max(3, ((d.gained ?? 0) / max) * 100)
              const m = marks.get(d.day)
              return (
                <div key={d.day} className="chart-bar-col">
                  <div className="chart-bar is-ready" style={{ height: `${h}%` }} />
                  {m && <span className={`chart-dot is-ready ${m.kind === 'winner' ? 'is-winner' : ''}`} style={{ bottom: `${h}%` }} />}
                </div>
              )
            })}
          </div>
          <div className="follower-stats">
            <div className="stat-group">
              {g.gained_7d != null && (
                <div className="stat-item">
                  <span className="stat-strong is-muted">+{g.gained_7d} new this week</span>
                  <span className="stat-sub">{perDay(g.gained_7d, 7)}</span>
                </div>
              )}
              {g.gained_30d != null && (
                <div className="stat-item">
                  <span className="stat-strong">+{g.gained_30d} in 30 days</span>
                  <span className="stat-sub">{perDay(g.gained_30d, 30)}</span>
                </div>
              )}
            </div>
            <span className="chart-range">Last {days.length} days</span>
          </div>
          <div className="follower-marks">
            <span className="mark-item">
              <Line className="mark-star" width={14} height={14}>
                {STAR}
              </Line>
              {tests} test{tests === 1 ? '' : 's'} started
            </span>
            <span className="mark-item">
              <Line width={14} height={14}>
                <path d="M7 10v12" />
                <path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2h0a3.13 3.13 0 0 1 3 3.88Z" />
              </Line>
              {winners} winner{winners === 1 ? '' : 's'} called
            </span>
          </div>
        </>
      ) : (
        <p className="card-sub" style={{ marginTop: 0 }}>
          We’ve started recording your followers. The daily picture appears here within a day or two. Instagram only shares it for accounts over 100
          followers.
        </p>
      )}
      {g.predictor && <p className="card-sub">{g.predictor.message}</p>}
    </section>
  )
}

type RemixPick = { post_id: string; label: string; value: number; permalink: string | null; thumbnail_url: string | null; published_at: string }

// A test with nothing to film: fresh openings on a reel that already did well.
function RemixCard({ picks, first, metric }: { picks: RemixPick[]; first: boolean; metric: string }) {
  const nav = useNavigate()
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  if (!picks.length) return null
  const start = (id: string) => {
    setBusy(id)
    setError(null)
    api<{ id: string }>('/me/remix', { body: { post_id: id } })
      .then((t) => nav(`/tests/${t.id}`), (e) => setError(e.message))
      .finally(() => setBusy(null))
  }
  return (
    <section className={`jcard ${first ? 'card-highlight' : ''}`} aria-label="Test new openings on a past reel">
      <h2 className="card-title">{first ? 'Start your first test now, no filming' : 'Test new openings on a past reel'}</h2>
      <p className="card-sub">Pick one of your best reels. We write five new opening lines and post each as a trial reel.</p>
      <div className="reel-list">
        {picks.map((p) => (
          <div key={p.post_id} className="reel-row">
            <div className={`reel-thumb ${p.thumbnail_url ? '' : 'is-empty'}`}>
              {p.thumbnail_url ? (
                <img src={p.thumbnail_url} alt="" referrerPolicy="no-referrer" onError={(e) => (e.currentTarget.style.display = 'none')} />
              ) : (
                <Line width={20} height={20}>
                  <polygon points="6 4 20 12 6 20 6 4" />
                </Line>
              )}
            </div>
            <div className="reel-info">
              <span className="reel-title">{p.label}</span>
              <span className="reel-date">Reel · {ago(p.published_at)}</span>
              <span className="reel-result">
                {(p.value * 1000).toFixed(1)} {metric} per 1,000 reached
              </span>
            </div>
            <button type="button" className={`btn-pill-sm ${busy === p.post_id ? 'is-selected' : ''}`} disabled={busy !== null} onClick={() => start(p.post_id)}>
              <span>{busy === p.post_id ? 'Fetching…' : 'Use this reel'}</span>
              {ARROW}
            </button>
          </div>
        ))}
      </div>
      <ErrorText error={error} />
    </section>
  )
}

function ReelsPage() {
  const { data, error } = useLoad(() => api<{ lead_metric: string; reels: Reel[] }>('/me/content'))
  return (
    <Shell title="Your reels" back="/">
      <ErrorText error={error} />
      {!data && !error && <p className="text-stone-500">Loading…</p>}
      {data && (
        <p className="text-sm text-stone-500">
          {data.reels.length} reels · {data.reels.filter((r) => r.watched).length} watched so far. Results are {metricWord(data.lead_metric)} per 1,000
          people reached.
        </p>
      )}
      {data?.reels.map((r) => (
        <article key={r.id} className="card space-y-2">
          <div className="flex items-start justify-between gap-3">
            <p className="font-medium">{r.summary ?? r.caption?.slice(0, 90) ?? 'Reel'}</p>
            {r.value != null && <span className="tag tag-test shrink-0">{(r.value * 1000).toFixed(1)}</span>}
          </div>
          <p className="text-xs text-stone-500">
            {new Date(r.published_at).toLocaleDateString()} · {r.ours ? (r.is_trial ? 'Test version (trial reel)' : 'Test version') : 'Your own post'}
            {r.objective && ` · ${OBJECTIVE[r.objective] ?? r.objective}`}
            {!r.watched && ' · not watched yet'}
          </p>
          {r.intent && <p className="text-sm text-stone-700">Trying to: {r.intent}</p>}
          {r.plan && (
            <p className="text-sm text-stone-700">
              Made to test “{r.plan.concept}”{r.plan.audience ? ` for ${r.plan.audience}` : ''}
              {r.plan.hook ? `, with the hook “${r.plan.hook}”` : ''}. <Link className="underline" to={`/tests/${r.plan.test_id}`}>Round {r.plan.round}</Link>
            </p>
          )}
          {r.tags && (
            <div className="flex flex-wrap gap-1.5">
              {[r.tags.hook_type && `${r.tags.hook_type.replace(/_/g, ' ')} hook`, r.tags.format?.replace(/_/g, ' '), r.tags.topic, r.tags.audience_cue, r.tags.feeling]
                .filter(Boolean)
                .map((t, i) => (
                  <span key={i} className="rounded-full bg-stone-100 px-2 py-0.5 text-xs text-stone-700">
                    {t}
                  </span>
                ))}
            </div>
          )}
          {r.tags?.hook_text && <p className="text-sm text-stone-500">Opens with: “{r.tags.hook_text}”</p>}
          {r.comment_themes.length > 0 && <p className="text-sm text-stone-500">In the comments: {r.comment_themes.join(' · ')}</p>}
          {r.permalink && (
            <a className="text-sm underline" href={r.permalink} target="_blank" rel="noreferrer">
              Open on Instagram
            </a>
          )}
        </article>
      ))}
    </Shell>
  )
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
  const themes = useLoad(() => api<Theme[]>('/me/themes'))
  const growth = useLoad(() => api<Growth>('/me/growth'))
  const remix = useLoad(() => api<RemixPick[]>('/me/remix'))
  const [idea, setIdea] = useState('')
  const [reading, setReading] = useState(false)
  const testAudience = (h: Hypothesis) =>
    api<Concept>('/concepts', { body: { idea: `For ${h.label}`, hypothesis_id: h.id } }).then((c) => nav(`/concepts/${c.id}`))

  useEffect(() => {
    if (audit.data?.status !== 'waiting') return
    const t = setTimeout(audit.reload, 5000)
    return () => clearTimeout(t)
  }, [audit])

  const metric = audit.data?.status === 'ready' ? metricWord(audit.data.lead_metric) : 'shares'
  const typical = audit.data?.status === 'ready' ? audit.data.typical : 0
  const live = audiences.data?.filter((h) => h.status !== 'dropped') ?? []
  const findings = [
    ...(playbook.data ?? []).map((p) => ({ key: p.id, text: p.finding, meta: p.outcome === 'works' ? 'Confirmed by your tests' : p.outcome === 'spent' ? 'Worked, now worn out' : 'Tested, made no difference' })),
    ...(audit.data?.status === 'ready' ? audit.data.patterns : []).map((p) => ({ key: p.tag + p.value, text: p.finding.replace(/ \(\d+ reels\)\.$/, ''), meta: `(${p.reels} reels) · a hint from past posts, not yet tested` })),
  ]
  const ideaTag = (c: Concept) =>
    c.status === 'won' ? (
      <span className="tag tag-learn">Learn</span>
    ) : c.test_status ? (
      <span className="tag tag-test">Test</span>
    ) : (
      <span className="tag tag-idea">Idea</span>
    )
  const ideaStatus = (c: Concept) =>
    c.status === 'won'
      ? 'Winner'
      : c.status === 'pivoted'
        ? 'Moved on'
        : c.status === 'retired'
          ? 'Retired'
          : c.test_status === 'building'
            ? 'To approve'
            : c.test_status === 'paused'
              ? 'Paused'
              : c.test_status === 'read'
                ? 'Result in'
                : c.test_status
                  ? 'Testing'
                  : 'Ready'
  const [lead, ...moreThemes] = themes.data ?? []
  const addIdea = (text: string) => api<Concept>('/concepts', { body: { idea: text } }).then((c) => nav(`/concepts/${c.id}`))

  return (
    <main className="jshell">
      <header className="top-bar">
        <div className="greeting-group">
          <h1 className="greeting-title">{me.display_name ? `Hi ${me.display_name}` : 'Your tests'}</h1>
          <span className="greeting-handle">@{me.instagram?.username}</span>
        </div>
      </header>

      {alerts.data?.map((a) => (
        <section key={a.id} className="jcard card-ideas" aria-label="Needs your attention">
          <span className="card-label">Needs your attention</span>
          <p className="finding-text">{a.message}</p>
          <div className="mt-4 flex flex-wrap gap-2">
            {a.context.test_id && (
              <Link to={`/tests/${a.context.test_id}`} className="btn-pill-sm">
                <span>Open test</span>
                {ARROW}
              </Link>
            )}
            <button className="btn-pill-sm" onClick={() => api(`/alerts/${a.id}/resolve`, { method: 'POST' }).then(alerts.reload)}>
              Dismiss
            </button>
          </div>
        </section>
      ))}

      {verdicts.data?.map((v) => (
        <section key={v.id} className="jcard card-highlight" aria-label="Verdict">
          <span className="card-label">Verdict · {v.confidence} confidence</span>
          <h2 className="card-title">{CALL_LABEL[v.call] ?? v.call}</h2>
          {v.explanation && <p className="card-sub">{v.explanation}</p>}
          <Link to={`/tests/${v.test_id}`} className="btn-pill-dark">
            <span>See the test</span>
            {ARROW}
          </Link>
        </section>
      ))}

      {growth.data && <GrowthCard g={growth.data} />}

      {concepts.data?.length === 0 && remix.data && <RemixCard picks={remix.data} first metric={metric} />}

      <section className="jcard" aria-label="What works for you">
        <span className="card-label">What works for you</span>
        <LearnTag />
        {!audit.data && <p className="card-sub">Loading…</p>}
        {audit.data?.status === 'waiting' && <p className="card-sub">{audit.data.message}</p>}
        {audit.data?.status === 'ready' && (
          <>
            <div className="finding-list">
              {findings.map((f) => (
                <div key={f.key} className="finding-item">
                  <p className="finding-text">{f.text}</p>
                  <span className="finding-meta">{f.meta}</span>
                </div>
              ))}
              {audit.data.stand_outs.slice(0, findings.length ? 1 : 3).map((s) => (
                <div key={s.post_id} className="finding-item">
                  <p className="finding-text">A stand-out: {s.caption?.slice(0, 70) || 'one of your reels'}</p>
                  <span className="finding-meta">
                    {(s.value * 1000).toFixed(1)} {metric} per 1,000 reached, against your usual {(typical * 1000).toFixed(1)}
                  </span>
                </div>
              ))}
              {findings.length === 0 && audit.data.stand_outs.length === 0 && (
                <div className="finding-item">
                  <p className="finding-text">Nothing stands clearly above your usual results yet</p>
                  <span className="finding-meta">
                    Your usual is {(typical * 1000).toFixed(1)} {metric} per 1,000 reached
                  </span>
                </div>
              )}
            </div>
            <p className="card-sub">
              From {audit.data.reels_read} reels{audit.data.reels_watched > 0 ? `, ${audit.data.reels_watched} of them watched` : ''}.
            </p>
            <Link to="/reels" className="btn-pill-dark">
              <span>See all your reels</span>
              {ARROW}
            </Link>
          </>
        )}
      </section>

      {lead && (
        <section className="jcard" aria-label="What your comments say">
          <span className="card-label">What your comments say</span>
          <div className="inline-heading">
            <Line>
              <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
            </Line>
            <h2 className="card-title">
              {THEME_KIND[lead.kind] ?? lead.kind}: {lead.label}
            </h2>
          </div>
          <p className="card-sub">
            {lead.comment_count} comments{lead.reels > 1 ? ` on ${lead.reels} reels` : ''}
          </p>
          {lead.idea && (
            <button type="button" className="btn-pill-dark" onClick={() => addIdea(lead.idea!)}>
              <span>Make this video</span>
              {ARROW}
            </button>
          )}
          {moreThemes.length > 0 && (
            <div className="finding-list card-rule">
              {moreThemes.map((t) => (
                <div key={t.id} className="finding-item">
                  <p className="finding-text">
                    {THEME_KIND[t.kind] ?? t.kind}: {t.label}
                  </p>
                  <span className="finding-meta">
                    {t.comment_count} comments{t.reels > 1 ? ` on ${t.reels} reels` : ''}
                  </span>
                  {t.idea && (
                    <button type="button" className="btn-pill-sm mt-2 w-fit" onClick={() => addIdea(t.idea!)}>
                      <span>Make this video</span>
                      {ARROW}
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      <section className="jcard" aria-label="Audiences">
        <span className="card-label">Audiences</span>
        <LearnTag />
        {live.length === 0 && <p className="card-sub">No audiences yet.</p>}
        {live.map((h, i) => (
          <div key={h.id} className={i ? 'card-rule' : ''}>
            <div className="inline-heading">
              <Line>{BULB}</Line>
              <h2 className="card-title">{h.label}</h2>
            </div>
            <p className="card-sub">
              {h.status === 'confirmed' ? 'Confirmed' : h.source === 'comments' ? 'Spotted in your comments' : 'Your guess'}
              {h.comment_posts >= 2 && ` · ${h.comment_count} comments across ${h.comment_posts} reels`}
              {h.tests_won > 0 && ` · ${h.tests_won} winning test${h.tests_won > 1 ? 's' : ''}`}
              {h.tests_flat > 0 && ` · ${h.tests_flat} flat test${h.tests_flat > 1 ? 's' : ''}`}
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" className="btn-pill-dark" onClick={() => testAudience(h)}>
                <span>Test this audience</span>
                {ARROW}
              </button>
              <button
                type="button"
                className="btn-pill-sm"
                style={{ marginTop: 18 }}
                onClick={() => api(`/hypotheses/${h.id}/drop`, { method: 'POST' }).then(audiences.reload)}
              >
                Not for me
              </button>
            </div>
          </div>
        ))}
        <div className="card-rule">
          <button
            type="button"
            className="btn-pill-sm"
            disabled={reading}
            onClick={() => {
              setReading(true)
              api('/me/hypotheses/refresh', { method: 'POST' })
                .then(() => (audiences.reload(), themes.reload()), () => {})
                .finally(() => setReading(false))
            }}
          >
            {reading ? 'Reading comments…' : 'Re-read my comments'}
          </button>
        </div>
      </section>

      <section className="jcard card-ideas" aria-label="Your ideas">
        <div className="ideas-header">
          <span className="card-label" style={{ marginBottom: 0 }}>
            Your ideas
          </span>
          <span className="ideas-count">
            <Line>{BULB}</Line>
            <span>{concepts.data?.length ?? 0}</span>
          </span>
        </div>
        <div>
          {concepts.data?.map((c) => (
            <Link key={c.id} to={`/concepts/${c.id}`} className="idea-row">
              <div className="idea-left">
                {ideaTag(c)}
                <span className="idea-title">{c.idea}</span>
              </div>
              <span className="reel-date">{ideaStatus(c)}</span>
            </Link>
          ))}
        </div>
        <form
          className="idea-form"
          onSubmit={(e) => {
            e.preventDefault()
            if (idea.trim().length >= 2) addIdea(idea.trim())
          }}
        >
          <input className="idea-input" placeholder="Add a new video idea..." aria-label="Add a new video idea" value={idea} onChange={(e) => setIdea(e.target.value)} />
          <button type="submit" className="btn-pill-sm" disabled={idea.trim().length < 2}>
            Add
          </button>
        </form>
      </section>

      {!!concepts.data?.length && remix.data && <RemixCard picks={remix.data} first={false} metric={metric} />}

      <footer className="space-y-2 pt-4 text-center" style={{ fontSize: 13, lineHeight: '17px', color: 'var(--muted)' }}>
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
      {status === 'ready' && <p className="text-sm text-[var(--tag-learn-ink)]">Uploaded ✓</p>}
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
          <p className="card-title">{CALL_LABEL[test.verdict.call] ?? test.verdict.call}</p>
          {test.verdict.explanation && <p className="mt-1 text-stone-700">{test.verdict.explanation}</p>}
        </div>
      )}

      {test.status === 'paused' && (
        <div className="card space-y-2 border-[var(--border-ideas)]">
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
    if (!me.onboarding?.viewer) return <Onboarding name={me.display_name} onDone={loadMe} />
    return (
      <Routes>
        <Route path="/" element={<Home me={me} reloadMe={loadMe} />} />
        <Route path="/reels" element={<ReelsPage />} />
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
