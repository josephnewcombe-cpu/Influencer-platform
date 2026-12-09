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
  'connect=notshared':
    "No Instagram account was shared with us. Try again, and when it asks which Instagram account to share, choose yours. It needs to be a Creator or Business account.",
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

function Profile({ onDone, initialName }: { onDone: () => void; initialName?: string | null }) {
  const [started, setStarted] = useState(false)
  const [name, setName] = useState(initialName ?? '')
  const [adult, setAdult] = useState(false)
  const [goal, setGoal] = useState<'grow' | 'sell' | 'brand'>('grow')
  const [error, setError] = useState<string | null>(null)
  if (!started) return <Welcome onStart={() => setStarted(true)} />
  return (
    <SetupShell
      step={1}
      title="First, a bit about you"
      footer={
        <SetupButton
          disabled={name.trim().length < 1 || !adult}
          onClick={() => api('/me', { method: 'PATCH', body: { display_name: name, goal, adult } }).then(onDone, (e) => setError(e.message))}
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
      <div className="scard">
        <div className="choice-list">
          <Choice multi on={adult} onClick={() => setAdult(!adult)} head="I am 18 or over" hint="The app is for adults only." />
        </div>
        <p className="helper-note">
          See{' '}
          <Link className="underline" to="/privacy">
            what we read, post and keep
          </Link>
          .
        </p>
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

function Onboarding({ name, me, onDone }: { name: string | null; me?: Me; onDone: () => void }) {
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
      {me && <TrialNote me={me} />}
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
  const options = useLoad(() => api<{ page_needed?: boolean }>('/auth/options'))
  const direct = options.data?.page_needed === false
  const checks = direct
    ? [
        ['Your Instagram is a Creator or Business account', 'Instagram settings → Account type and tools'],
        ['You know your Instagram password', 'You sign in with Instagram on the next screen'],
      ]
    : [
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
            {direct ? 'Continue to Instagram' : 'Continue with Facebook'}
          </SetupButton>
          <p className="btn-caption">{direct ? 'Choose Instagram on the next screen, pick your account to share, and allow everything.' : 'On the Facebook screen, tick your Page and Instagram account and allow everything.'}</p>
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
      <div className="scard">
        <span className="card-label">What happens next</span>
        <p className="next-text">We read your last 50 reels, watch them and read their comments. It usually takes 10 to 15 minutes.</p>
        <p className="helper-note">You don’t have to wait. You can close the app and we’ll email you when it’s ready.</p>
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

type Creative =
  | { status: 'waiting'; reels: number; needed: number }
  | {
      status: 'ready'
      about: string
      steady: string[]
      issues: { area: string; finding: string; fix: string; reels: number; examples: { caption: string; permalink: string | null }[] }[]
      reels_read: number
      reels_watched: number
    }
const CREATIVE_AREA: Record<string, string> = { message: 'What you talk about', viewer: 'Who you talk to', tone: 'How you sound', look: 'How it looks', aim: 'What each reel is for', ending: 'What you ask for' }

type TrialReel = { post_id: string; caption: string | null; permalink: string | null; published_at: string; views: number; shares: number; saves: number; times_usual: number | null; shared: boolean; follows_that_day: number | null; reels_that_day: number }
type Trials =
  | { trials: 0 }
  | { trials: number; since: string; usual_views: number; described: number; strong: number; best: TrialReel[]; to_share: TrialReel[]; patterns: { finding: string; trials: number; outcome: 'works' | 'avoid' }[] }

// Everything the creator's trial reels have shown, including trials posted before they joined.
function TrialsCard({ t }: { t: Exclude<Trials, { trials: 0 }> }) {
  const day = (iso: string) => new Date(iso).toLocaleDateString([], { day: 'numeric', month: 'short' })
  const reel = (r: TrialReel) => (
    <div key={r.post_id} className="finding-item">
      <p className="finding-text">{r.caption || `Trial from ${day(r.published_at)}`}</p>
      <span className="finding-meta">
        {r.views.toLocaleString()} views{r.times_usual ? `, ${r.times_usual}x your usual trial` : ''} · {r.shares} shares · {r.saves} saves
        {r.follows_that_day != null ? ` · ${r.follows_that_day} new followers that day${r.reels_that_day > 1 ? ` (across ${r.reels_that_day} reels)` : ''}` : ''} · {day(r.published_at)}
        {r.permalink && (
          <>
            {' · '}
            <a className="underline" href={r.permalink} target="_blank" rel="noreferrer">
              Open
            </a>
          </>
        )}
      </span>
    </div>
  )
  return (
    <section className="jcard" aria-label="What your trials show">
      <span className="card-label">What your trials show</span>
      <LearnTag />
      <p className="card-title" style={{ fontSize: 19, lineHeight: '25px' }}>
        {t.trials} trial reels since {day(t.since)}. A usual one gets {t.usual_views.toLocaleString()} views{t.strong > 0 ? `, and ${t.strong} went well past that.` : '.'}
      </p>
      {t.to_share.length > 0 && (
        <>
          <span className="card-label" style={{ marginTop: 16 }}>
            Strong trials your followers haven’t seen
          </span>
          <div className="finding-list">{t.to_share.map(reel)}</div>
          <p className="card-sub">These are the ones to turn into main reels. Share the trial with everyone in Instagram, or remake it with what you’ve learned.</p>
        </>
      )}
      {t.to_share.length === 0 && (
        <>
          <span className="card-label" style={{ marginTop: 16 }}>
            Your best trials
          </span>
          <div className="finding-list">{t.best.map(reel)}</div>
        </>
      )}
      {t.patterns.length > 0 && (
        <>
          <span className="card-label" style={{ marginTop: 16 }}>
            What the strong ones have in common
          </span>
          <div className="finding-list">
            {t.patterns.map((p) => (
              <div key={p.finding} className="finding-item">
                <p className="finding-text">{p.finding}</p>
                <span className="finding-meta">
                  ({p.trials} trials) · a pattern in past trials, not yet tested side by side
                </span>
              </div>
            ))}
          </div>
        </>
      )}
      {t.patterns.length === 0 && t.described < t.trials && <p className="card-sub">We’re still watching these reels. What the strong ones have in common will appear here.</p>}
      <p className="card-sub">Instagram doesn’t label trials, so we count reels you kept off your profile grid.</p>
    </section>
  )
}

type NextIdea = { idea: string; first_line: string; format: 'clip_with_text' | 'talking_to_camera' | 'voiceover' | null; kind: 'winner' | 'same_clip' | 'comments' | 'pattern' | 'subject'; why: string; permalink: string | null; reels?: ProofReel[]; comments?: string[] }
type ProofReel = { line: string; views: number; shares: number; saves: number; trial: boolean; published_at: string; permalink: string | null }
type NextReels = { ideas: NextIdea[]; learned: string[]; seen_at?: string }

const SHOOT: Record<string, string> = { clip_with_text: 'Short clip with text on screen', talking_to_camera: 'Talking to camera', voiceover: 'Clip with your voice over it' }
const FROM: Record<NextIdea['kind'], string> = { winner: 'From a reel that travelled', same_clip: 'From the same clip, two results', comments: 'From your comments', pattern: 'From your trials', subject: 'From a subject that travels' }

// What to film next. Each idea shows the thing in her own account that it rests on.
function NextCard({ n, onPlan, onMore }: { n: NextReels; onPlan: (idea: NextIdea) => Promise<unknown>; onMore: () => void }) {
  const [busy, setBusy] = useState<number | 'more' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const pick = (i: number, idea: NextIdea) => {
    setBusy(i)
    setError(null)
    onPlan(idea).catch((e) => {
      setBusy(null)
      setError(e.message)
    })
  }
  return (
    <section className="jcard" aria-label="Your next reels">
      <span className="card-label">Your next {n.ideas.length === 1 ? 'reel' : `${n.ideas.length} reels`}</span>
      <span className="tag tag-idea">Idea</span>
      <p className="card-title" style={{ fontSize: 19, lineHeight: '25px' }}>
        Worked out from your reels, your trials and what people say back to you.
      </p>
      <div className="finding-list">
        {n.ideas.map((idea, i) => (
          <div key={idea.first_line} className="finding-item">
            <span className="finding-meta">{FROM[idea.kind]}</span>
            <p className="finding-text">{idea.idea}</p>
            <p className="finding-text" style={{ fontWeight: 500 }}>
              Open with: “{idea.first_line}”
            </p>
            <span className="finding-meta">
              {idea.format ? `${SHOOT[idea.format]} · ` : ''}Why: {idea.why}
            </span>
            {((idea.reels?.length ?? 0) > 0 || (idea.comments?.length ?? 0) > 0) && (
              <details className="evidence">
                <summary>See the evidence</summary>
                {(idea.comments?.length ?? 0) > 0 && (
                  <>
                    <span className="finding-meta">What people wrote</span>
                    {idea.comments!.map((c) => (
                      <p key={c} className="evidence-quote">
                        “{c}”
                      </p>
                    ))}
                  </>
                )}
                {(idea.reels?.length ?? 0) > 0 && (
                  <>
                    <span className="finding-meta">{idea.kind === 'comments' ? 'On these reels' : idea.kind === 'same_clip' ? 'Same clip, different words' : 'The reels behind this'}</span>
                    {idea.reels!.map((r) => (
                      <p key={r.permalink ?? r.line + r.views} className="evidence-reel">
                        “{r.line}”
                        <span className="finding-meta">
                          {r.views.toLocaleString()} views · {r.shares} shares · {r.saves} saves · {r.trial ? 'trial' : 'main reel'} · {new Date(r.published_at).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' })}
                          {r.permalink && (
                            <>
                              {' · '}
                              <a className="underline" href={r.permalink} target="_blank" rel="noreferrer">
                                Open on Instagram
                              </a>
                            </>
                          )}
                        </span>
                      </p>
                    ))}
                  </>
                )}
              </details>
            )}
            <button className="btn-pill-sm" style={{ marginTop: 10 }} disabled={busy !== null} onClick={() => pick(i, idea)}>
              {busy === i ? 'Writing your plan. About 20 seconds…' : 'Plan this reel'}
            </button>
          </div>
        ))}
      </div>
      <ErrorText error={error} />
      {n.learned.map((l) => (
        <p key={l} className="card-sub">
          {l}
        </p>
      ))}
      <button
        className="btn-pill-sm"
        style={{ marginTop: 12 }}
        disabled={busy !== null}
        onClick={() => {
          setBusy('more')
          onMore()
        }}
      >
        {busy === 'more' ? 'Thinking. Check back in a minute.' : 'Give me three more'}
      </button>
    </section>
  )
}

type Working = {
  usual_views?: number
  subjects: { label: string; reels: number; usual_views: number; lift: number; shares_per_1000: number; saves_per_1000: number; outcome: 'works' | 'avoid' | 'level'; examples: ProofReel[] }[]
  captions: { finding: string; outcome: 'works' | 'avoid'; reels: number; others: number }[]
  voice?: { sounds_like: string; keep: string[]; sharpen: { what: string; why: string }[]; captions_read: number } | null
}

// Which subjects and caption habits go with better results, from this creator's own reels.
function WorkingCard({ w, full = false }: { w: Working; full?: boolean }) {
  const subjects = full ? w.subjects : w.subjects.slice(0, 3)
  return (
    <section className="jcard" aria-label="What’s working for you">
      <span className="card-label">What’s working for you</span>
      <LearnTag />
      {w.subjects.length > 0 && (
        <>
          <p className="card-title" style={{ fontSize: 19, lineHeight: '25px' }}>
            {w.subjects[0].outcome === 'works' ? `Your reels about ${w.subjects[0].label.toLowerCase()} travel furthest.` : 'How your subjects compare.'}
          </p>
          <div className="finding-list">
            {subjects.map((s) => (
              <div key={s.label} className="finding-item">
                <p className="finding-text">{s.label}</p>
                <span className="finding-meta">
                  A usual one gets {s.usual_views.toLocaleString()} views{s.outcome !== 'level' ? `, about ${s.lift}x your usual` : ', about your usual'} · {s.shares_per_1000} shares and {s.saves_per_1000} saves per 1,000 views · {s.reels} reels
                </span>
                <details className="evidence">
                  <summary>See the reels</summary>
                  {s.examples.map((r) => (
                    <p key={r.permalink ?? r.line + r.views} className="evidence-reel">
                      “{r.line}”
                      <span className="finding-meta">
                        {r.views.toLocaleString()} views · {r.shares} shares · {r.saves} saves
                        {r.permalink && (
                          <>
                            {' · '}
                            <a className="underline" href={r.permalink} target="_blank" rel="noreferrer">
                              Open on Instagram
                            </a>
                          </>
                        )}
                      </span>
                    </p>
                  ))}
                </details>
              </div>
            ))}
          </div>
        </>
      )}
      {full && w.captions.length > 0 && (
        <>
          <span className="card-label" style={{ marginTop: 16 }}>
            In your captions
          </span>
          <div className="finding-list">
            {w.captions.map((c) => (
              <div key={c.finding} className="finding-item">
                <p className="finding-text">{c.finding}</p>
                <span className="finding-meta">
                  {c.reels} reels against {c.others}
                </span>
              </div>
            ))}
          </div>
        </>
      )}
      {full && w.voice && (
        <>
          <span className="card-label" style={{ marginTop: 16 }}>
            Your voice
          </span>
          <p className="finding-text">{w.voice.sounds_like}</p>
          <div className="finding-list">
            {w.voice.keep.map((k) => (
              <div key={k} className="finding-item">
                <span className="finding-meta">Keep</span>
                <p className="finding-text">{k}</p>
              </div>
            ))}
            {w.voice.sharpen.map((x) => (
              <div key={x.what} className="finding-item">
                <span className="finding-meta">Sharpen</span>
                <p className="finding-text">{x.what}</p>
                {x.why && <span className="finding-meta">{x.why}</span>}
              </div>
            ))}
          </div>
          <p className="card-sub">From the captions on your {w.voice.captions_read} strongest and weakest reels. Every plan we write for you uses this.</p>
        </>
      )}
      <p className="card-sub">These are patterns in what you’ve already posted, not tested results. A test is how you confirm one.</p>
      {!full && (
        <Link to="/insights" className="btn-pill-dark">
          <span>See all insights and evidence</span>
          {ARROW}
        </Link>
      )}
    </section>
  )
}

type Setup =
  | { status: 'none' }
  | { status: 'working' | 'slow' | 'failed' | 'ready'; steps: { key: string; label: string; detail: string | null; state: 'done' | 'now' | 'todo' }[]; usual_minutes: [number, number]; minutes_so_far: number }

// The first read after connecting: what is done, what is running, and that it is fine to leave.
function SetupCard({ s, email, onRetry }: { s: Exclude<Setup, { status: 'none' }>; email: boolean; onRetry: () => void }) {
  const [busy, setBusy] = useState(false)
  const retry = () => {
    setBusy(true)
    api('/me/setup/retry', { method: 'POST' })
      .then(onRetry, () => {})
      .finally(() => setBusy(false))
  }
  return (
    <section className={`jcard ${s.status === 'failed' ? 'card-ideas' : 'card-highlight'}`} aria-label="Getting to know your reels" aria-live="polite">
      <span className="card-label">{s.status === 'failed' ? 'We hit a problem' : 'Getting to know your reels'}</span>
      <p className="card-title" style={{ fontSize: 19, lineHeight: '25px' }}>
        {s.status === 'failed'
          ? 'We couldn’t finish reading your reels from Instagram.'
          : s.status === 'slow'
            ? 'This is taking longer than usual.'
            : `This usually takes ${s.usual_minutes[0]} to ${s.usual_minutes[1]} minutes.`}
      </p>
      <div className="setup-steps">
        {s.steps.map((step) => (
          <div key={step.key} className={`setup-step is-${s.status === 'failed' && step.state === 'now' ? 'todo' : step.state}`}>
            <span className="setup-dot" aria-hidden />
            <span className="setup-copy">
              <span>{step.label}</span>
              {step.detail && <span className="finding-meta">{step.detail}</span>}
            </span>
            <span className="finding-meta">{step.state === 'done' ? 'Done' : step.state === 'now' && s.status !== 'failed' ? 'Now' : ''}</span>
          </div>
        ))}
      </div>
      {s.status === 'working' && <p className="card-sub">{email ? 'You can close the app. We’ll email you when it’s ready.' : 'You can close the app and come back. It carries on without you.'} What we’ve found so far is below.</p>}
      {s.status === 'slow' && <p className="card-sub">It’s still going after {s.minutes_so_far} minutes. You can keep waiting, or start it again. Nothing you’ve done is lost.</p>}
      {s.status === 'failed' && <p className="card-sub">This is usually a blip at Instagram’s end. Try again, and if it keeps happening, reconnect Instagram in Settings.</p>}
      {(s.status === 'slow' || s.status === 'failed') && (
        <button type="button" className="btn-pill-sm is-selected" disabled={busy} onClick={retry}>
          {busy ? 'Starting…' : s.status === 'failed' ? 'Try again' : 'Start it again'}
        </button>
      )}
    </section>
  )
}

// The creative read of the page as a whole: what a stranger would make of it.
function CreativeCard({ c }: { c: Creative }) {
  if (c.status === 'waiting')
    return c.reels > 0 ? (
      <section className="jcard" aria-label="How your page comes across">
        <span className="card-label">How your page comes across</span>
        <p className="card-sub">We’re still going through your reels. This fills in once we’ve been through at least {c.needed}.</p>
      </section>
    ) : null
  return (
    <section className="jcard" aria-label="How your page comes across">
      <span className="card-label">How your page comes across</span>
      <LearnTag />
      {c.about && (
        <p className="card-title" style={{ fontSize: 19, lineHeight: '25px' }}>
          {c.about}
        </p>
      )}
      <div className="finding-list">
        {c.issues.map((i) => (
          <div key={i.area + i.finding} className="finding-item">
            <span className="finding-meta">
              {CREATIVE_AREA[i.area] ?? 'Worth a look'} · {i.reels} of {c.reels_read} reels
            </span>
            <p className="finding-text">{i.finding}</p>
            <p className="creative-fix">Try this: {i.fix}</p>
            <span className="finding-meta">
              For example{' '}
              {i.examples.map((e, n) => (
                <span key={n}>
                  {n > 0 && ', '}
                  {e.permalink ? (
                    <a className="underline" href={e.permalink} target="_blank" rel="noreferrer">
                      “{e.caption || 'this reel'}”
                    </a>
                  ) : (
                    `“${e.caption || 'a reel'}”`
                  )}
                </span>
              ))}
            </span>
          </div>
        ))}
        {c.issues.length === 0 && (
          <div className="finding-item">
            <p className="finding-text">Your reels pull the same way. Nothing here needs fixing.</p>
          </div>
        )}
        {c.steady.length > 0 && (
          <div className="finding-item">
            <span className="finding-meta">Already steady, keep doing it</span>
            {c.steady.map((s) => (
              <p key={s} className="finding-text">
                {s}
              </p>
            ))}
          </div>
        )}
      </div>
      <p className="card-sub">
        A read of your last {c.reels_read} reels{c.reels_watched > 0 ? `, ${c.reels_watched} of them watched` : ', from their captions'}. It’s an opinion to weigh, not a test result.
      </p>
    </section>
  )
}

type Theme = { id: string; kind: string; label: string; comment_count: number; reels: number; examples: string[]; idea: string | null }
const THEME_KIND: Record<string, string> = { question: 'They ask', request: 'They want', objection: 'They doubt', topic: 'They talk about' }

type Reel = {
  id: string
  caption: string | null
  permalink: string | null
  thumbnail_url: string | null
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

// ---------- shared frame for the inner screens ----------

const CHECK = <polyline points="20 6 9 17 4 12" />
const SHIELD = (
  <>
    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
    <polyline points="9 12 11 14 15 10" />
  </>
)

// Name on the left (tap to go back), a small note on the right, then the title.
function Flow(props: { back?: string; corner?: ReactNode; title: ReactNode; sub?: ReactNode; children: ReactNode }) {
  return (
    <main className="jshell is-flow">
      <header className="top-bar">
        <Link to={props.back ?? '/'} className="brand-mark top-back" aria-label="Back">
          <Line>
            <line x1="19" y1="12" x2="5" y2="12" />
            <polyline points="12 19 5 12 12 5" />
          </Line>
          Creator testing
        </Link>
        {props.corner}
      </header>
      <div className="screen-header">
        <h1 className="screen-title">{props.title}</h1>
        {props.sub && <p className="screen-sub">{props.sub}</p>}
      </div>
      {props.children}
    </main>
  )
}

const IDEA_STEPS = ['Filming brief', 'Your clip', 'Check the versions', 'Trial reels and results']

// The road from an idea to a result. `now` is the step the creator is on; 5 means all done.
function Steps({ now }: { now: number }) {
  return (
    <div className="scard">
      <div className="stepper-list">
        {IDEA_STEPS.map((name, i) => {
          const n = i + 1
          const state = n < now ? 'is-done' : n === now ? 'is-current' : ''
          return (
            <div key={name} className={`stepper-row ${state}`}>
              <div className="stepper-left">
                <span className="stepper-num" aria-hidden>
                  {n < now ? (
                    <Line width={12} height={12} strokeWidth={2.5}>
                      {CHECK}
                    </Line>
                  ) : (
                    n
                  )}
                </span>
                <span className="stepper-title">
                  {n}. {name}
                </span>
              </div>
              <span className="stepper-status">{n < now ? 'Done' : n === now ? 'Now' : 'Next'}</span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

const stepTag = (n: number) => <span className="tag tag-test">Step {n} of 4</span>

// ---------- your ideas ----------

type Idea = { id: string; idea: string; status: string; stage: 'needs_filming' | 'ready_to_post' | 'testing' | 'finished'; note: string; to: string }
const STAGES: { key: Idea['stage']; name: string; tag: ReactNode; empty: string }[] = [
  { key: 'needs_filming', name: 'Needs filming', tag: <span className="tag tag-idea">Idea</span>, empty: 'Nothing waiting to be filmed.' },
  { key: 'ready_to_post', name: 'Ready to post', tag: <span className="tag tag-test">Waiting for OK</span>, empty: 'Nothing waiting for your OK.' },
  { key: 'testing', name: 'Testing now', tag: <span className="tag tag-test">Test</span>, empty: 'No tests running.' },
  { key: 'finished', name: 'Finished', tag: <span className="tag tag-learn">Learn</span>, empty: 'No finished tests yet.' },
]

function StageGroups({ ideas }: { ideas: Idea[] }) {
  return (
    <>
      {STAGES.map((s) => {
        const rows = ideas.filter((i) => i.stage === s.key)
        return (
          <div key={s.key} className="stage-group">
            <div className="stage-heading">
              <span className="stage-name">{s.name}</span>
              {s.tag}
            </div>
            <div>
              {rows.length === 0 && <span className="stage-empty">{s.empty}</span>}
              {rows.map((i) => (
                <Link key={i.id} to={i.to} className="stage-item">
                  <div className="stage-item-copy">
                    <span className="stage-item-title">{i.idea}</span>
                    <span className="stage-item-sub">{i.note}</span>
                  </div>
                  {ARROW}
                </Link>
              ))}
            </div>
          </div>
        )
      })}
    </>
  )
}

const patternIdea = (tag: string, value: string) => {
  const v = value.replace(/_/g, ' ')
  return tag === 'hook_type' ? `Open a video with a ${v} hook` : `Make a ${v} video`
}

function IdeasPage({ me }: { me: Me }) {
  const nav = useNavigate()
  const ideas = useLoad(() => api<Idea[]>('/me/ideas'))
  const themes = useLoad(() => api<Theme[]>('/me/themes'))
  const audit = useLoad(() => api<Audit>('/me/audit'))
  const [idea, setIdea] = useState('')
  const [error, setError] = useState<string | null>(null)
  const add = (text: string) => api<Concept>('/concepts', { body: { idea: text } }).then((c) => nav(`/concepts/${c.id}`), (e) => setError(e.message))
  const have = new Set((ideas.data ?? []).map((i) => i.idea.trim().toLowerCase()))
  const suggested = [
    ...(themes.data ?? [])
      .filter((t) => t.idea)
      .map((t) => ({ key: t.id, idea: t.idea!, meta: `From your comments · ${t.comment_count} comments${t.reels > 1 ? ` on ${t.reels} reels` : ''}` })),
    ...(audit.data?.status === 'ready' ? audit.data.patterns : [])
      .filter((p) => p.outcome === 'works' && (p.tag === 'hook_type' || p.tag === 'format'))
      .map((p) => ({ key: p.tag + p.value, idea: patternIdea(p.tag, p.value), meta: p.finding.replace(/ \(\d+ reels\)\.$/, '') })),
  ]
    .filter((s) => !have.has(s.idea.trim().toLowerCase()))
    .slice(0, 3)
  return (
    <Flow title="Your ideas" corner={me.instagram && <span className="top-handle">@{me.instagram.username}</span>}>
      <form
        className="idea-form-top"
        onSubmit={(e) => {
          e.preventDefault()
          if (idea.trim().length >= 2) add(idea.trim())
        }}
      >
        <input className="idea-input" placeholder="Add a new video idea..." aria-label="Add a new video idea" value={idea} onChange={(e) => setIdea(e.target.value)} />
        <button type="submit" className="btn-pill-sm is-selected" disabled={idea.trim().length < 2}>
          Add
        </button>
      </form>
      <ErrorText error={error ?? ideas.error} />
      {suggested.length > 0 && (
        <div className="scard card-highlight">
          <span className="card-label">Suggested for you</span>
          <div className="suggested-list">
            {suggested.map((s) => (
              <div key={s.key} className="suggested-item">
                <span className="suggested-title">{s.idea}</span>
                <span className="suggested-meta">{s.meta}</span>
                <div className="suggested-actions">
                  <button type="button" className="btn-pill-sm" onClick={() => add(s.idea)}>
                    <span>Make this video</span>
                    {ARROW}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
      {ideas.data && (
        <div className="scard card-ideas">
          <StageGroups ideas={ideas.data} />
        </div>
      )}
    </Flow>
  )
}

// ---------- your reels ----------

const REEL_FILTERS = [
  ['all', 'All'],
  ['best', 'Best'],
  ['tests', 'Tests'],
  ['month', 'This month'],
] as const
const BEST_AT = 1.25 // times the creator's usual

// Everything the app has worked out, in one place, each with what it rests on.
function InsightsPage({ me }: { me: Me }) {
  const audit = useLoad(() => api<Audit>('/me/audit'))
  const creative = useLoad(() => api<Creative>('/me/creative'))
  const trials = useLoad(() => api<Trials>('/me/trials'))
  const next = useLoad(() => api<NextReels>('/me/next'))
  const working = useLoad(() => api<Working>('/me/working'))
  const themes = useLoad(() => api<Theme[]>('/me/themes'))
  const playbook = useLoad(() => api<PlaybookItem[]>('/me/playbook'))
  const ready = audit.data?.status === 'ready' ? audit.data : null
  const metric = ready ? metricWord(ready.lead_metric) : 'shares'
  const findings = [
    ...(playbook.data ?? []).map((p) => ({ key: p.id, text: p.finding, meta: p.outcome === 'works' ? 'Confirmed by your tests' : p.outcome === 'spent' ? 'Worked, now worn out' : 'Tested, made no difference' })),
    ...(ready?.patterns ?? []).map((p) => ({ key: p.tag + p.value, text: p.finding.replace(/ \(\d+ reels\)\.$/, ''), meta: `(${p.reels} reels) · a hint from past posts, not yet tested` })),
  ]
  const nothing = working.data && trials.data && audit.data && !ready && !(working.data.subjects.length + working.data.captions.length) && !(trials.data.trials > 0)
  return (
    <Flow
      title="Your insights"
      sub={ready ? `From ${ready.reels_read} reels${ready.reels_watched > 0 ? `, ${ready.reels_watched} of them watched` : ''}. Each finding shows what it rests on.` : 'What we’ve worked out so far, and what it rests on.'}
      corner={me.instagram && <span className="top-handle">@{me.instagram.username}</span>}
    >
      {nothing && <p className="screen-sub">Nothing to show yet. This fills in once we’ve been through your reels.</p>}
      {working.data && (working.data.subjects.length + working.data.captions.length > 0 || working.data.voice) && <WorkingCard w={working.data} full />}
      {(next.data?.learned.length ?? 0) > 0 && (
        <section className="jcard" aria-label="Same clip, different words">
          <span className="card-label">Same clip, different words</span>
          <LearnTag />
          {next.data!.learned.map((l) => (
            <p key={l} className="finding-text">
              {l}
            </p>
          ))}
          <p className="card-sub">When the footage is the same, the opening line is the only thing that changed.</p>
        </section>
      )}
      {trials.data && trials.data.trials > 0 && <TrialsCard t={trials.data as Exclude<Trials, { trials: 0 }>} />}
      {ready && (findings.length > 0 || ready.stand_outs.length > 0) && (
        <section className="jcard" aria-label="Patterns across your reels">
          <span className="card-label">Patterns across your reels</span>
          <LearnTag />
          <div className="finding-list">
            {findings.map((f) => (
              <div key={f.key} className="finding-item">
                <p className="finding-text">{f.text}</p>
                <span className="finding-meta">{f.meta}</span>
              </div>
            ))}
            {ready.stand_outs.slice(0, 3).map((s) => (
              <div key={s.post_id} className="finding-item">
                <p className="finding-text">A stand-out: {s.caption?.slice(0, 70) || 'one of your reels'}</p>
                <span className="finding-meta">
                  {(s.value * 1000).toFixed(1)} {metric} per 1,000 reached, against your usual {(ready.typical * 1000).toFixed(1)}
                </span>
              </div>
            ))}
          </div>
        </section>
      )}
      {creative.data && <CreativeCard c={creative.data} />}
      {(themes.data?.length ?? 0) > 0 && (
        <section className="jcard" aria-label="What your comments say">
          <span className="card-label">What your comments say</span>
          <LearnTag />
          <div className="finding-list">
            {themes.data!.map((t) => (
              <div key={t.id} className="finding-item">
                <p className="finding-text">
                  {THEME_KIND[t.kind] ?? t.kind}: {t.label}
                </p>
                <span className="finding-meta">
                  {t.comment_count} comments{t.reels > 1 ? ` on ${t.reels} reels` : ''}
                </span>
                {t.examples.length > 0 && (
                  <details className="evidence">
                    <summary>See what they wrote</summary>
                    {t.examples.map((c) => (
                      <p key={c} className="evidence-quote">
                        “{c}”
                      </p>
                    ))}
                  </details>
                )}
              </div>
            ))}
          </div>
        </section>
      )}
      <Link to="/reels" className="btn-pill-dark">
        <span>See all your reels</span>
        {ARROW}
      </Link>
    </Flow>
  )
}

function ReelsPage({ me }: { me: Me }) {
  const nav = useNavigate()
  const { data, error } = useLoad(() => api<{ lead_metric: string; usual: number | null; reels: Reel[] }>('/me/content'))
  const [filter, setFilter] = useState<(typeof REEL_FILTERS)[number][0]>('all')
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const usual = data?.usual ?? null
  const word = data ? metricWord(data.lead_metric) : 'shares'
  const times = (r: Reel) => (usual && r.value != null ? r.value / usual : null)
  const top = data?.reels.reduce<Reel | null>((b, r) => (r.value != null && (!b || r.value > (b.value ?? 0)) ? r : b), null)
  const monthAgo = Date.now() - 30 * 86400000
  const shown = (data?.reels ?? []).filter((r) =>
    filter === 'best' ? (times(r) ?? 0) >= BEST_AT : filter === 'tests' ? r.ours : filter === 'month' ? new Date(r.published_at).getTime() >= monthAgo : true,
  )
  const remix = (id: string) => {
    setBusy(id)
    setMsg(null)
    api<{ id: string }>('/me/remix', { body: { post_id: id } })
      .then((t) => nav(`/tests/${t.id}`), (e) => setMsg(e.message))
      .finally(() => setBusy(null))
  }
  const versus = (r: Reel) => {
    const x = times(r)
    if (x == null) return null
    return x >= 1.1 ? `${x.toFixed(1)}x your usual` : x <= 0.9 ? 'below your usual' : 'about your usual'
  }
  return (
    <Flow
      title="Your reels"
      sub={data ? `${data.reels.length} reels read, ${data.reels.filter((r) => r.watched).length} watched` : 'Loading…'}
      corner={me.instagram && <span className="top-handle">@{me.instagram.username}</span>}
    >
      <ErrorText error={error ?? msg} />
      <div className="filter-row" role="tablist" aria-label="Filter your reels">
        {REEL_FILTERS.map(([key, name]) => (
          <button key={key} type="button" role="tab" aria-selected={filter === key} className={`btn-pill-sm ${filter === key ? 'is-selected' : ''}`} onClick={() => setFilter(key)}>
            {name}
          </button>
        ))}
      </div>
      <div className="reels-archive-list">
        {data && shown.length === 0 && <p className="screen-sub">No reels here yet.</p>}
        {shown.map((r) => {
          const best = top?.id === r.id && (times(r) ?? 0) >= BEST_AT
          const tags = [r.tags?.hook_type && `${r.tags.hook_type.replace(/_/g, ' ')} hook`, r.tags?.format?.replace(/_/g, ' '), r.ours ? (r.is_trial ? 'trial reel' : 'test version') : null].filter(Boolean)
          return (
            <article key={r.id} className={`archive-card ${best ? 'is-best' : ''}`}>
              <div className="archive-top">
                <div className={`reel-thumb ${r.thumbnail_url ? '' : 'is-empty'}`}>
                  {r.thumbnail_url ? (
                    <img src={r.thumbnail_url} alt="" referrerPolicy="no-referrer" onError={(e) => (e.currentTarget.style.display = 'none')} />
                  ) : (
                    <Line width={20} height={20}>
                      <polygon points="6 4 20 12 6 20 6 4" />
                    </Line>
                  )}
                </div>
                <div className="archive-info">
                  <div className="archive-title-row">
                    <span className="archive-title">{r.summary ?? r.plan?.hook ?? r.caption?.slice(0, 70) ?? 'Reel'}</span>
                    {best && (
                      <span className="tag tag-best">
                        <Line>{STAR}</Line>
                        Best
                      </span>
                    )}
                  </div>
                  <span className="archive-date">{ago(r.published_at)}</span>
                  <span className="archive-stat">
                    {r.value != null ? `${(r.value * 1000).toFixed(1)} ${word} per 1,000 ` : 'No numbers yet '}
                    {versus(r) && <span className="archive-stat-muted">· {versus(r)}</span>}
                  </span>
                  {tags.length > 0 && (
                    <div className="archive-tags">
                      {tags.map((t) => (
                        <span key={t} className="tag tag-neutral">
                          {t}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
              <div className="archive-footer is-split">
                {r.permalink ? (
                  <a className="link-quiet" href={r.permalink} target="_blank" rel="noreferrer">
                    Open on Instagram
                  </a>
                ) : (
                  <span />
                )}
                {r.plan ? (
                  <Link to={`/tests/${r.plan.test_id}`} className="btn-pill-sm">
                    <span>See the test</span>
                    {ARROW}
                  </Link>
                ) : (
                  <button type="button" className={`btn-pill-sm ${busy === r.id ? 'is-selected' : ''}`} disabled={busy !== null} onClick={() => remix(r.id)}>
                    <span>{busy === r.id ? 'Fetching…' : 'Test new openings'}</span>
                    {ARROW}
                  </button>
                )}
              </div>
            </article>
          )
        })}
      </div>
    </Flow>
  )
}

// Instagram only allows trial reels above a follower minimum. Say so early, in plain words.
function TrialNote({ me }: { me: Me }) {
  const ig = me.instagram
  if (!ig || ig.trial_eligible === 'yes') return null
  const refused = ig.trial_eligible === 'no'
  const low = ig.followers_count != null && ig.followers_count < ig.trial_min_followers
  if (!refused && !low) return null
  return (
    <div className="trust-banner" role="note">
      <Line style={{ color: 'var(--accent-count)' }}>
        <circle cx="12" cy="12" r="9" />
        <line x1="12" y1="8" x2="12" y2="13" />
        <line x1="12" y1="16.5" x2="12" y2="16.5" />
      </Line>
      <span>
        {refused
          ? 'Instagram has refused trial reels on your account for now.'
          : `Instagram usually needs about ${ig.trial_min_followers.toLocaleString()} followers before it allows trial reels, and you have ${ig.followers_count!.toLocaleString()}.`}{' '}
        You can still see what works in your past reels and plan ideas. If a test can't post as trial reels, we stop and ask you first.
      </span>
    </div>
  )
}

type Win = { id: string; title: string; body: string; path: string }
type Week = {
  one_thing: { title: string; body: string; button: string; to: string }
  goal: null | { target: number; now: number; to_go: number; gained_week: number | null; chosen: boolean; weeks_left: number | null }
  weeks_running: number
}

// The weekly rhythm: one thing to do, and how far the follower goal is.
function WeekCard({ week }: { week: Week }) {
  const g = week.goal
  const t = week.one_thing
  const parts = g
    ? [
        g.to_go === 0 ? 'Goal reached. Time to set a bigger one.' : `${g.to_go.toLocaleString()} to go`,
        g.gained_week != null && g.gained_week > 0 ? `+${g.gained_week.toLocaleString()} in the last 7 days` : null,
        g.weeks_left ? `about ${g.weeks_left} ${g.weeks_left === 1 ? 'week' : 'weeks'} at this pace` : null,
      ].filter(Boolean)
    : []
  return (
    <section className="jcard card-highlight" aria-label="This week">
      <div className="week-head">
        <span className="card-label">This week’s one thing</span>
        {week.weeks_running > 1 && <span className="tag tag-best">{week.weeks_running} weeks running</span>}
      </div>
      <h2 className="card-title" style={{ fontSize: 22, lineHeight: '28px' }}>
        {t.title}
      </h2>
      <p className="card-sub">{t.body}</p>
      <Link to={t.to} className="btn-pill-dark">
        <span>{t.button}</span>
        {ARROW}
      </Link>
      {g && (
        <div className="goal-row">
          <div className="goal-line">
            <span>
              <strong>{g.now.toLocaleString()}</strong> of {g.target.toLocaleString()} followers
            </span>
            <Link to="/settings" className="link-quiet">
              {g.chosen ? 'Change goal' : 'Set your own goal'}
            </Link>
          </div>
          <div className="bar-track">
            <div className="bar-fill is-winner" style={{ width: `${Math.min(100, Math.max(2, (g.now / g.target) * 100))}%` }} />
          </div>
          <span className="goal-note">{parts.join(' · ')}</span>
        </div>
      )}
    </section>
  )
}

// Something worth doing while we are busy, so a wait is never a dead end.
function WaitList({ items }: { items: { text: string; to?: string }[] }) {
  return (
    <div className="wait-list">
      {items.map((i) =>
        i.to ? (
          <Link key={i.text} to={i.to} className="wait-item">
            <span>{i.text}</span>
            {ARROW}
          </Link>
        ) : (
          <div key={i.text} className="wait-item">
            <span>{i.text}</span>
          </div>
        ),
      )}
    </div>
  )
}

function Home({ me, reloadMe }: { me: Me; reloadMe: () => void }) {
  const nav = useNavigate()
  useNotice() // tidies ?connect=ok out of the address bar after the trip to Instagram
  const audit = useLoad(() => api<Audit>('/me/audit'))
  const creative = useLoad(() => api<Creative>('/me/creative'))
  const setup = useLoad(() => api<Setup>('/me/setup'))
  const trials = useLoad(() => api<Trials>('/me/trials'))
  const next = useLoad(() => api<NextReels>('/me/next'))
  const working = useLoad(() => api<Working>('/me/working'))
  const setupBusy = setup.data?.status === 'working' || setup.data?.status === 'slow'
  useEffect(() => {
    if (!setupBusy) return
    // While the first read runs, keep the steps and the findings below them fresh.
    const t = setTimeout(() => (setup.reload(), audit.reload(), creative.reload(), trials.reload()), 6000)
    return () => clearTimeout(t)
  }, [setup.data, setupBusy])
  const concepts = useLoad(() => api<Idea[]>('/me/ideas'))
  const alerts = useLoad(() => api<Alert[]>('/me/alerts'))
  const wins = useLoad(() => api<Win[]>('/me/wins'))
  const week = useLoad(() => api<Week>('/me/week'))
  const verdicts = useLoad(() => api<VerdictT[]>('/me/verdicts'))
  const audiences = useLoad(() => api<Hypothesis[]>('/me/hypotheses'))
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
  const live = audiences.data?.filter((h) => h.status !== 'dropped') ?? []
  const ideaTag = (c: Idea) =>
    c.stage === 'finished' ? (
      <span className="tag tag-learn">Learn</span>
    ) : c.stage === 'needs_filming' ? (
      <span className="tag tag-idea">Idea</span>
    ) : (
      <span className="tag tag-test">Test</span>
    )
  const needsYou = (concepts.data ?? []).filter((c) => (c.stage === 'ready_to_post' || c.note.startsWith('Paused')) && c.to !== week.data?.one_thing.to)
  const [lead, ...moreThemes] = themes.data ?? []
  const addIdea = (text: string) => api<Concept>('/concepts', { body: { idea: text } }).then((c) => nav(`/concepts/${c.id}`))

  return (
    <main className="jshell">
      <header className="top-bar">
        <div className="greeting-group">
          <h1 className="greeting-title">{me.display_name ? `Hi ${me.display_name}` : 'Your tests'}</h1>
          <span className="greeting-handle">@{me.instagram?.username}</span>
        </div>
        <Link to="/settings" className="btn-pill-sm">
          Settings
        </Link>
      </header>

      {setup.data && setup.data.status !== 'none' && setup.data.status !== 'ready' && <SetupCard s={setup.data} email={!!me.email} onRetry={setup.reload} />}
      {next.data && next.data.ideas.length > 0 && (
        <NextCard
          key={next.data.seen_at}
          n={next.data}
          onPlan={(idea) => api<{ id: string }>('/me/plans', { body: { idea: idea.idea, first_line: idea.first_line, format: idea.format, why: idea.why } }).then((p) => nav(`/plans/${p.id}`))}
          onMore={() => api('/me/next', { method: 'POST' }).then(() => setTimeout(next.reload, 45000))}
        />
      )}
      {working.data && (working.data.subjects.length + working.data.captions.length > 0 || working.data.voice) && <WorkingCard w={working.data} />}
      {trials.data && trials.data.trials > 0 && <TrialsCard t={trials.data as Exclude<Trials, { trials: 0 }>} />}
      <TrialNote me={me} />
      {wins.data?.slice(0, 1).map((w) => (
        <section key={w.id} className="jcard card-win" aria-label="Good news">
          <span className="tag tag-best">
            <Line width="12" height="12">{STAR}</Line>
            Good news
          </span>
          <h2 className="card-title" style={{ fontSize: 22, lineHeight: '28px' }}>
            {w.title}
          </h2>
          <p className="card-sub">{w.body}</p>
          <div className="mt-4 flex flex-wrap gap-2">
            {w.path !== '/' && (
              <Link to={w.path} className="btn-pill-sm">
                <span>Take a look</span>
                {ARROW}
              </Link>
            )}
            <button className="btn-pill-sm" onClick={() => api(`/alerts/${w.id}/resolve`, { method: 'POST' }).then(wins.reload)}>
              {(wins.data?.length ?? 0) > 1 ? 'Nice, show the next' : 'Nice'}
            </button>
          </div>
        </section>
      ))}
      {week.data && <WeekCard week={week.data} />}
      {needsYou.map((c) => (
        <Link key={c.id} to={c.to} className="jcard card-highlight" style={{ textDecoration: 'none' }}>
          <span className="card-label">Waiting for you</span>
          <span className="card-title" style={{ fontSize: 19, lineHeight: '25px' }}>
            {c.idea}
          </span>
          <span className="card-sub">{c.note}</span>
        </Link>
      ))}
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
      <Link to="/numbers" className="btn-pill-outline" style={{ textDecoration: 'none' }}>
        <span>See all your numbers</span>
        {ARROW}
      </Link>
      <Link to="/schedule" className="btn-pill-outline" style={{ textDecoration: 'none' }}>
        <span>Schedule a reel</span>
        {ARROW}
      </Link>

      {concepts.data?.length === 0 && remix.data && <RemixCard picks={remix.data} first metric={metric} />}

      {audit.data?.status !== 'ready' && (
      <section className="jcard" aria-label="What works for you">
        <span className="card-label">What works for you</span>
        <LearnTag />
        {!audit.data && <p className="card-sub">Loading…</p>}
        {audit.data?.status === 'waiting' && (
          <>
            <p className="card-sub">{audit.data.message}</p>
            <span className="card-label" style={{ marginTop: 16 }}>
              While you wait
            </span>
            <WaitList
              items={[
                { text: 'Jot down an idea you want to test, in the box below' },
                { text: 'Look back through your reels', to: '/reels' },
                { text: 'Set the follower number you’re aiming for', to: '/settings' },
              ]}
            />
          </>
        )}
      </section>
      )}
      {audit.data?.status === 'ready' && !(working.data && working.data.subjects.length + working.data.captions.length > 0) && (
        <Link to="/insights" className="btn-pill-outline" style={{ textDecoration: 'none' }}>
          <span>See all insights and evidence</span>
          {ARROW}
        </Link>
      )}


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
          {concepts.data?.slice(0, 5).map((c) => (
            <Link key={c.id} to={c.to} className="idea-row">
              <div className="idea-left">
                {ideaTag(c)}
                <span className="idea-title">{c.idea}</span>
              </div>
              <span className="reel-date">{c.note}</span>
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
        {(concepts.data?.length ?? 0) > 0 && (
          <Link to="/ideas" className="btn-pill-sm mt-3 w-fit">
            <span>See all ideas by stage</span>
            {ARROW}
          </Link>
        )}
      </section>

      {!!concepts.data?.length && remix.data && <RemixCard picks={remix.data} first={false} metric={metric} />}

      <footer className="space-y-2 pt-4 text-center" style={{ fontSize: 13, lineHeight: '17px', color: 'var(--muted)' }}>
        {me.email && <p>Signed in as {me.email}</p>}
        <p className="space-x-4">
          <Link className="underline" to="/settings">
            Settings
          </Link>
          <Link className="underline" to="/privacy">
            Privacy
          </Link>
          <button className="underline" onClick={() => api('/auth/logout', { method: 'POST' }).then(reloadMe)}>
            Sign out
          </button>
        </p>
      </footer>
    </main>
  )
}

// ---------- one idea: brief, clip, versions, trial reels, results ----------

type Plan = {
  id: string
  idea: string
  first_line: string
  format: 'clip_with_text' | 'talking_to_camera' | 'voiceover'
  why: string | null
  on_screen: string[]
  shots: { shot: string; seconds: number; say: string }[]
  seconds: number
  caption: string
  caption_short: string | null
  ask: string | null
  sound: string | null
  voice_used: string[]
}

function CopyButton({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [done, setDone] = useState(false)
  const copy = () =>
    navigator.clipboard.writeText(text).then(() => {
      setDone(true)
      setTimeout(() => setDone(false), 1800)
    })
  return (
    <button type="button" className="btn-pill-sm" style={{ marginTop: 10, alignSelf: 'flex-start' }} onClick={copy}>
      {done ? 'Copied' : label}
    </button>
  )
}

// Everything needed to make one reel in Instagram: the words on screen, what to film, what to write.
function PlanPage() {
  const { id } = useParams()
  const { data: p, error } = useLoad(() => api<Plan>(`/plans/${id}`), [id])
  const [short, setShort] = useState(false)
  if (!p)
    return (
      <Flow back="/" title="Your plan">
        <ErrorText error={error} />
      </Flow>
    )
  const caption = short && p.caption_short ? p.caption_short : p.caption
  return (
    <Flow back="/" title={p.idea} sub={`${SHOOT[p.format]} · about ${p.seconds} seconds`}>
      {p.why && (
        <div className="scard">
          <span className="card-label">Why this reel</span>
          <p className="next-text">{p.why}</p>
        </div>
      )}
      <div className="scard card-highlight">
        <span className="card-label">1. Words on screen</span>
        <div className="finding-list">
          {p.on_screen.map((t, i) => (
            <div key={t} className="finding-item">
              <span className="finding-meta">{i === 0 ? 'Opens with' : `Then`}</span>
              <p className="finding-text">{t}</p>
              <CopyButton text={t} />
            </div>
          ))}
        </div>
      </div>
      <div className="scard">
        <span className="card-label">2. What to film</span>
        <div className="finding-list">
          {p.shots.map((s, i) => (
            <div key={i} className="finding-item">
              <span className="finding-meta">
                Shot {i + 1} · {s.seconds} seconds
              </span>
              <p className="finding-text">{s.shot}</p>
              {s.say && <p className="creative-fix">Say: “{s.say}”</p>}
            </div>
          ))}
        </div>
        {p.sound && <p className="card-sub">Sound: {p.sound}</p>}
      </div>
      <div className="scard">
        <span className="card-label">3. Your caption</span>
        <p className="next-text" style={{ whiteSpace: 'pre-wrap' }}>
          {caption}
        </p>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <CopyButton text={caption} label="Copy caption" />
          {p.caption_short && (
            <button type="button" className="btn-pill-sm" style={{ marginTop: 10 }} onClick={() => setShort(!short)}>
              {short ? 'Show the full one' : 'Show a shorter one'}
            </button>
          )}
        </div>
        {p.ask && <p className="card-sub">End by asking: {p.ask}</p>}
        <p className="card-sub">
          Written in your voice from your strongest captions{p.voice_used.length > 0 ? `, with this applied: ${p.voice_used.join('; ').toLowerCase()}` : ''}. It’s a draft: check every detail is true for you, fill in anything in [square brackets], and change whatever doesn’t sound like you.
        </p>
      </div>
      <div className="scard">
        <span className="card-label">4. Post it</span>
        <p className="next-text">Make it in Instagram and post it as a trial reel. We’ll pick it up and tell you how it did against your usual.</p>
        <Link to={`/concepts/${p.id}`} className="btn-pill-sm" style={{ marginTop: 12, alignSelf: 'flex-start' }}>
          Or test several openings in the app
        </Link>
      </div>
    </Flow>
  )
}

type ConceptDetail = Concept & {
  has_plan?: boolean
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
  const won = data?.status === 'won'
  return (
    <Flow back="/ideas" title={data?.idea ?? 'Your idea'} corner={stepTag(1)}>
      <ErrorText error={error} />
      <Steps now={1} />
      {data?.has_plan && (
        <Link to={`/plans/${id}`} className="btn-pill-sm" style={{ alignSelf: 'flex-start' }}>
          Open your plan for this reel
        </Link>
      )}
      <div className="scard card-highlight">
        <span className="card-label">{won ? 'Stretch this winner' : 'Get a filming brief'}</span>
        <p className="next-text">
          {won
            ? 'The next brief stays close to what won and changes one thing at a time.'
            : 'We tell you what to film and write the opening lines to test. Pick how much you want to shoot.'}
        </p>
        <div className="action-area" style={{ marginTop: 16 }}>
          <button type="button" className="btn-pill-dark is-wide" disabled={busy} onClick={() => newBrief('light')}>
            <span>{busy ? 'Writing your brief…' : 'Quick: one clip, several openings'}</span>
            {ARROW}
          </button>
          <button type="button" className="btn-pill-outline" disabled={busy} onClick={() => newBrief('full')}>
            <span>Full shoot: openers, middle, endings</span>
            {ARROW}
          </button>
          <p className="btn-caption">Quick takes a couple of minutes to film. A full shoot is 10 to 15.</p>
        </div>
        <ErrorText error={briefError} />
      </div>
      {!!(data?.tests.length || data?.briefs.length) && (
        <div className="scard">
          <span className="card-label">So far on this idea</span>
          <div>
            {data?.tests.map((t) => (
              <Link key={t.id} to={`/tests/${t.id}`} className="stage-item">
                <div className="stage-item-copy">
                  <span className="stage-item-title">Round {t.round_number}</span>
                  <span className="stage-item-sub">{TEST_STATUS[t.status] ?? t.status}</span>
                </div>
                {ARROW}
              </Link>
            ))}
            {data?.briefs
              .filter((b) => !data.tests.some((t) => t.brief_id === b.id))
              .map((b) => (
                <Link key={b.id} to={`/briefs/${b.id}`} className="stage-item">
                  <div className="stage-item-copy">
                    <span className="stage-item-title">{b.format === 'light' ? 'Quick brief' : 'Full shoot brief'}</span>
                    <span className="stage-item-sub">Waiting for your clip</span>
                  </div>
                  {ARROW}
                </Link>
              ))}
          </div>
        </div>
      )}
    </Flow>
  )
}

const TEST_STATUS: Record<string, string> = {
  building: 'Versions waiting for your OK',
  scheduled: 'Scheduled',
  live: 'Trial reels are live',
  paused: 'Paused. It needs you',
  read: 'Results are in',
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
    <div className="scard">
      <div className="stage-heading">
        <span className="stage-name">
          {SLOT_LABEL[slot.kind] ?? slot.kind} {slot.kind !== 'core' && slot.kind !== 'light_clip' ? slot.position + 1 : ''}
        </span>
        {status === 'ready' && <span className="tag tag-learn">Uploaded</span>}
      </div>
      <p className="next-text">{slot.instruction}</p>
      {status === 'rejected' && <p className="mt-2 text-sm text-red-700">{slot.clip?.reject_reason}</p>}
      {status === 'ready' && slot.clip?.looks && (
        <div className="clip-check">
          <span className="clip-check-ok">
            <Line width="14" height="14">{CHECK}</Line>
            {slot.clip.notes?.length ? slot.clip.looks : `Looks good. ${slot.clip.looks}`}
          </span>
          {slot.clip.notes?.map((n) => (
            <span key={n} className="clip-check-note">
              {n}
            </span>
          ))}
        </div>
      )}
      <div style={{ marginTop: 14 }}>
        {pct !== null ? (
          <div>
            <div className="bar-track">
              <div className="bar-fill is-winner" style={{ width: `${pct}%` }} />
            </div>
            <p className="helper-note">{waiting ? 'Connection dropped. Picking up where it left off…' : `Uploading ${pct}%`}</p>
          </div>
        ) : (
          <label className="btn-pill-outline">
            <span>{status === 'ready' ? (slot.kind === 'light_clip' ? 'Add another take' : 'Replace this clip') : 'Film or choose a clip'}</span>
            {ARROW}
            <input type="file" accept="video/*" className="hidden" onChange={(e) => e.target.files?.[0] && pick(e.target.files[0])} />
          </label>
        )}
      </div>
      <ErrorText error={error} />
    </div>
  )
}

const FILM_TIPS = [
  ['Hold your phone upright.', 'Reels are tall, and a sideways clip can’t be used.'],
  ['Face a window.', 'Light on your face beats any filter.'],
  ['Start already talking.', 'No hello and no pause. The first second decides who stays.'],
  ['Leave the top third clear.', 'That’s where we put the opening line.'],
  ['One take is enough.', 'Keep to the length in the brief. We cut the versions for you.'],
]

function BriefPage() {
  const { id } = useParams()
  const nav = useNavigate()
  const { data, error, reload } = useLoad(() => api<Brief & { idea?: string }>(`/briefs/${id}`), [id])
  const [buildError, setBuildError] = useState<string | null>(null)
  const [building, setBuilding] = useState(false)
  const filmed = !!data?.slots.some((s) => s.clip?.status === 'ready')
  return (
    <Flow back={data ? `/concepts/${data.concept_id}` : '/ideas'} title="Film your clip" sub="Read the brief, film it on your phone, and add it here." corner={stepTag(2)}>
      <ErrorText error={error} />
      <Steps now={2} />
      {data?.format === 'light' && (
        <div className="scard">
          <span className="card-label">Opening lines we'll test on screen</span>
          <div className="finding-list" style={{ marginTop: 0 }}>
            {data.hooks.map((h) => (
              <p key={h} className="next-text">
                “{h}”
              </p>
            ))}
          </div>
          <p className="helper-note">You don't need to say these. We put them on the video.</p>
        </div>
      )}
      {data && !filmed && (
        <div className="scard">
          <span className="card-label">Before you film</span>
          <div className="wait-list">
            {FILM_TIPS.map(([head, hint]) => (
              <div key={head} className="wait-item is-tip">
                <span>
                  <strong>{head}</strong> {hint}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
      {data?.slots.map((s) => <SlotCard key={s.id} slot={s} onChange={reload} />)}
      <div className="action-area">
        <button
          type="button"
          className="btn-pill-dark is-wide"
          disabled={building || !filmed}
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
          <span>{building ? 'Making your versions…' : 'Make my versions'}</span>
          {ARROW}
        </button>
        <p className="btn-caption">{filmed ? 'Next you check each version. Nothing is posted yet.' : 'Add a clip first.'}</p>
        <ErrorText error={buildError} />
      </div>
    </Flow>
  )
}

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
  useEffect(() => setTest(data), [data])
  useEffect(() => {
    if (!test) return
    const rendering = test.status === 'building' && !test.variants.every((v) => v.render_path)
    const posting = test.winner_post && !['published', 'failed'].includes(test.winner_post.status)
    if (!rendering && !posting) return
    const t = setTimeout(reload, rendering ? 3000 : 6000) // renders and posts happen in the background
    return () => clearTimeout(t)
  }, [test, reload])

  if (!test)
    return (
      <Flow back="/ideas" title="Your test">
        <ErrorText error={error} />
      </Flow>
    )
  const back = `/concepts/${test.concept_id}`
  if (test.status === 'building') return <CheckVersions test={test} setTest={setTest} back={back} />
  if (test.status === 'read' && test.verdict) return <Results test={test} setTest={setTest} back={back} />
  return <Running test={test} reload={reload} back={back} />
}

// Step 3: every version in a list, each can be opened, reworded or left out, then one button posts them.
function CheckVersions({ test, setTest, back }: { test: TestT; setTest: (t: TestT) => void; back: string }) {
  const [off, setOff] = useState<string[]>([])
  const [open, setOpen] = useState<string | null>(null)
  const [start, setStart] = useState(() => new Date(Date.now() + 86400000).toISOString().slice(0, 10))
  const [time, setTime] = useState('18:00')
  const [changing, setChanging] = useState(false)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const on = test.variants.filter((v) => !off.includes(v.id))
  const rendered = on.every((v) => v.render_path)
  const act = (p: Promise<TestT>) => p.then(setTest, (e) => setMsg(e.message))
  const post = async () => {
    setBusy(true)
    setMsg(null)
    try {
      for (const vid of off) await api(`/variants/${vid}`, { method: 'DELETE' })
      setOff([])
      await api(`/tests/${test.id}/approve-all`, { method: 'POST' })
      setTest(await api<TestT>(`/tests/${test.id}/schedule`, { body: { start, time } }))
    } catch (e) {
      setMsg((e as Error).message)
      api<TestT>(`/tests/${test.id}`).then(setTest, () => {})
    } finally {
      setBusy(false)
    }
  }
  const label = on.length < 2 ? 'Keep at least 2 versions' : !rendered ? 'Making your versions…' : busy ? 'Scheduling…' : `Post ${on.length} trial reels`
  const when = new Date(`${start}T${time}`)
  return (
    <Flow back={back} title={test.idea} corner={stepTag(3)}>
      <Steps now={3} />
      <div className="version-list">
        {test.variants.map((v, i) => (
          <VersionCard
            key={v.id + (v.render_path ?? '')}
            v={v}
            n={i + 1}
            on={!off.includes(v.id)}
            open={open === v.id}
            onOpen={() => setOpen(open === v.id ? null : v.id)}
            onToggle={() => setOff((o) => (o.includes(v.id) ? o.filter((x) => x !== v.id) : [...o, v.id]))}
            onSave={(body) => act(api<TestT>(`/variants/${v.id}`, { method: 'PATCH', body })).then(() => setOpen(null))}
          />
        ))}
      </div>
      <div className="scard">
        <span className="card-label">How the opening line looks on screen</span>
        <div className="style-row">
          {STYLES.map((s) => (
            <button
              key={s.id}
              type="button"
              className="style-tile"
              aria-pressed={test.text_style === s.id}
              onClick={() => test.text_style !== s.id && act(api<TestT>(`/tests/${test.id}/text-style`, { body: { style: s.id } }))}
            >
              <span className={s.sample}>{s.name}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="trust-banner">
        <Line>{SHIELD}</Line>
        <span>They post as trial reels, so your followers don't see them.</span>
      </div>
      <div className="action-area">
        <button type="button" className="btn-pill-dark is-wide" disabled={busy || !rendered || on.length < 2} onClick={post}>
          <span>{label}</span>
          {ARROW}
        </button>
        <p className="btn-caption">
          Nothing is posted until you tap this. They go out two a day from {when.toLocaleDateString([], { weekday: 'long' })} at {time}.{' '}
          <button type="button" className="link-quiet" style={{ display: 'inline' }} onClick={() => setChanging(!changing)}>
            Change
          </button>
        </p>
        {changing && (
          <div className="when-row">
            <input type="date" className="text-input" aria-label="First day" value={start} onChange={(e) => setStart(e.target.value)} />
            <input type="time" className="text-input" aria-label="Time of day" value={time} onChange={(e) => setTime(e.target.value)} />
          </div>
        )}
        <ErrorText error={msg} />
      </div>
    </Flow>
  )
}

function VersionCard(props: {
  v: Variant
  n: number
  on: boolean
  open: boolean
  onOpen: () => void
  onToggle: () => void
  onSave: (body: { hook_text: string; caption: string }) => Promise<void>
}) {
  const { v, on, open } = props
  const [hook, setHook] = useState(v.recipe.hook_text)
  const [caption, setCaption] = useState(v.recipe.caption)
  const [saving, setSaving] = useState(false)
  const changed = hook.trim() !== v.recipe.hook_text || caption !== v.recipe.caption
  return (
    <article className={`version-card ${on ? '' : 'is-off'}`} style={open ? { flexDirection: 'column' } : undefined}>
      {!open && (
        <button type="button" className={`reel-thumb ${v.preview_url ? '' : 'is-empty'}`} onClick={props.onOpen} aria-label={`Watch version ${props.n}`}>
          {v.preview_url && <video src={mediaPath(v.preview_url)} muted playsInline preload="metadata" />}
          <span className="thumb-play" aria-hidden>
            <svg viewBox="0 0 24 24">
              <polygon points="6 4 20 12 6 20 6 4" />
            </svg>
          </span>
        </button>
      )}
      <div className="version-body" style={open ? { width: '100%' } : undefined}>
        <div className="version-top">
          <span className="version-hook">“{v.recipe.hook_text}”</span>
          <button type="button" className="toggle-btn" role="switch" aria-checked={on} aria-label={`Include version ${props.n}`} onClick={props.onToggle}>
            <span className="toggle-knob" />
          </button>
        </div>
        {!open && <p className="version-caption">{v.render_path ? v.recipe.caption : 'Making this version…'}</p>}
        {!open && (
          <button type="button" className="link-quiet" onClick={props.onOpen}>
            Watch or change the words
          </button>
        )}
        {open && (
          <div className="version-edit">
            {v.preview_url ? <video src={mediaPath(v.preview_url)} autoPlay muted loop playsInline controls /> : <p className="version-caption">Making this version…</p>}
            <div className="field-group">
              <label className="field-label" htmlFor={`hook-${v.id}`}>
                Opening line on screen
              </label>
              <input id={`hook-${v.id}`} className="text-input" maxLength={80} value={hook} onChange={(e) => setHook(e.target.value)} />
              <MoreOptions variantId={v.id} kind="hook" current={hook} onPick={setHook} />
            </div>
            <div className="field-group">
              <label className="field-label" htmlFor={`cap-${v.id}`}>
                Caption
              </label>
              <textarea id={`cap-${v.id}`} className="text-area" rows={3} value={caption} onChange={(e) => setCaption(e.target.value)} />
              <MoreOptions variantId={v.id} kind="caption" current={caption} onPick={setCaption} />
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                className="btn-pill-sm is-selected"
                disabled={!changed || !hook.trim() || saving}
                onClick={() => {
                  setSaving(true)
                  props.onSave({ hook_text: hook.trim(), caption }).finally(() => setSaving(false))
                }}
              >
                {saving ? 'Saving…' : 'Save changes'}
              </button>
              <button type="button" className="btn-pill-sm" onClick={props.onOpen}>
                Close
              </button>
            </div>
          </div>
        )}
      </div>
    </article>
  )
}

const NUDGES = ['shorter', 'bolder', 'warmer', 'funnier', 'plainer'] as const

// Several other ways to say it, in the creator's voice. Tapping one puts it in the box; nothing saves until they say so.
function MoreOptions({ variantId, kind, current, onPick }: { variantId: string; kind: 'hook' | 'caption'; current: string; onPick: (text: string) => void }) {
  const [options, setOptions] = useState<string[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const ask = (nudge?: string) => {
    setBusy(true)
    setError(null)
    api<{ options: string[] }>(`/variants/${variantId}/options`, { body: { kind, nudge, current } })
      .then((r) => setOptions(r.options), (e) => setError(e.message))
      .finally(() => setBusy(false))
  }
  if (!options)
    return (
      <>
        <button type="button" className="link-quiet" disabled={busy} onClick={() => ask()}>
          {busy ? 'Writing options…' : kind === 'hook' ? 'Show me other opening lines' : 'Show me other captions'}
        </button>
        <ErrorText error={error} />
      </>
    )
  return (
    <div className="options-box">
      <span className="field-label">Tap one that sounds like you</span>
      <div className="options-list">
        {options.map((o) => (
          <button key={o} type="button" className={`option-item ${o === current ? 'is-picked' : ''}`} onClick={() => onPick(o)}>
            {o}
          </button>
        ))}
      </div>
      <div className="options-nudges">
        <span className="goal-note">{busy ? 'Writing…' : 'Not quite? Make them'}</span>
        {NUDGES.map((n) => (
          <button key={n} type="button" className="btn-pill-sm" disabled={busy} onClick={() => ask(n)}>
            {n}
          </button>
        ))}
      </div>
      <ErrorText error={error} />
    </div>
  )
}

const PUBLISH: Record<string, string> = {
  scheduled: 'Goes out',
  container_created: 'Posting now',
  published: 'Live since',
  failed: "Didn't post",
  blocked: 'Held back',
  cancelled: 'Cancelled',
}
const PAUSE_WHY: Record<string, string> = {
  trial_refused_followers: 'Instagram refused these as trial reels because your account is below its follower minimum.',
  trial_cap_reached: "You've reached Instagram's limit on trial reels for now.",
  token_expired: 'Your Instagram connection has expired. Sign out and connect again, then come back here.',
}

// Step 4 while the trial reels are out: when each one goes, and the early numbers as they arrive.
function Running({ test, reload, back }: { test: TestT; reload: () => void; back: string }) {
  const [msg, setMsg] = useState<string | null>(null)
  const word = metricWord(test.lead_metric)
  const resume = (as_ordinary_reels: boolean) => api(`/tests/${test.id}/resume`, { body: { as_ordinary_reels } }).then(reload, (e) => setMsg(e.message))
  const live = test.variants.filter((v) => v.publish?.status === 'published').length
  return (
    <Flow back={back} title={test.idea} corner={stepTag(4)}>
      <Steps now={4} />
      {test.status === 'paused' && (
        <div className="scard card-ideas">
          <span className="card-label">This test is paused</span>
          <p className="next-text">{PAUSE_WHY[test.paused_reason ?? ''] ?? 'Something stopped the next reel from posting.'}</p>
          <div className="action-area" style={{ marginTop: 16 }}>
            <button type="button" className="btn-pill-dark is-wide" onClick={() => resume(false)}>
              <span>Wait and try again as trial reels</span>
              {ARROW}
            </button>
            <button type="button" className="btn-pill-outline" onClick={() => resume(true)}>
              <span>Post as ordinary reels</span>
              {ARROW}
            </button>
            <p className="btn-caption">Ordinary reels reach your followers, so the results are less clean.</p>
          </div>
        </div>
      )}
      <div className="scard card-highlight">
        <span className="card-label">{test.status === 'read' ? 'Results are being checked' : test.status === 'scheduled' ? 'Scheduled' : 'Your trial reels are out'}</span>
        <p className="next-text">
          {test.status === 'read'
            ? "The numbers are in and we're reading them. Your answer will appear here shortly."
            : `${live} of ${test.variants.length} are live. We read each one three days after it posts, then email you the answer.`}
        </p>
      </div>
      {test.status !== 'paused' && (
        <div className="scard">
          <span className="card-label">While this runs</span>
          <WaitList
            items={[
              { text: 'Line up your next idea, so it’s ready when this finishes', to: '/ideas' },
              { text: 'See which of your past reels did best', to: '/reels' },
              { text: 'Leave the trial reels as they are. Editing or deleting one spoils the comparison' },
            ]}
          />
        </div>
      )}
      <div className="scard">
        <span className="card-label">Each version</span>
        <div className="result-list">
          {test.variants.map((v) => (
            <div key={v.id} className="result-item">
              <div className="result-head">
                <span className="result-hook">“{v.recipe.hook_text}”</span>
              </div>
              <span className="stage-item-sub">
                {v.publish
                  ? `${PUBLISH[v.publish.status] ?? v.publish.status} ${new Date(v.publish.scheduled_for).toLocaleString([], { weekday: 'short', hour: '2-digit', minute: '2-digit' })}${v.publish.as_trial ? '' : ' · ordinary reel'}`
                  : 'Not scheduled'}
              </span>
              {v.result?.value != null && (
                <span className="stage-item-sub">
                  So far: {(v.result.value * 1000).toFixed(1)} {word} per 1,000 reached
                </span>
              )}
            </div>
          ))}
        </div>
      </div>
      <ErrorText error={msg} />
    </Flow>
  )
}

const CALL_TITLE: Record<string, string> = { winner: 'Winner', keep_testing: 'No clear winner yet', pivot: 'Time to try something new' }
const SURE: Record<string, string> = { high: "We're confident about this.", medium: "We're fairly sure about this.", low: "We're not very sure yet, so treat it as a lead." }
const num = (n: number | null | undefined) => (n == null ? '–' : n.toLocaleString())

// The answer: the verdict in plain words, the versions side by side, what was learned, what to do next.
function Results({ test, setTest, back }: { test: TestT; setTest: (t: TestT) => void; back: string }) {
  const nav = useNavigate()
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const verdict = test.verdict!
  const word = metricWord(test.lead_metric)
  const won = verdict.call === 'winner'
  const measured = test.variants.filter((v) => v.result?.value != null).sort((a, b) => (b.result!.value ?? 0) - (a.result!.value ?? 0))
  const top = Math.max(test.usual ?? 0, ...measured.map((v) => v.result!.value ?? 0)) || 1
  const isWinner = (v: Variant) => won && v.id === verdict.winner_variant_id
  const posted = test.winner_post
  const winnerValue = measured.find(isWinner)?.result?.value ?? null
  // No winner called: say what the numbers do tell them, and what to spend the next test on.
  const best = won ? null : (measured[0] ?? null)
  const bestVal = best?.result?.value ?? null
  const per = (v: number) => (v * 1000).toFixed(1)
  const beatUsual = bestVal != null && test.usual != null && bestVal >= test.usual
  const takeaway =
    bestVal == null
      ? null
      : beatUsual
        ? {
            title: 'The idea works. The opening didn’t decide it.',
            body: `Your best version got ${per(bestVal)} ${word} per 1,000 people reached, against your usual ${per(test.usual!)}. No version pulled clear enough to call a winner, so the idea itself is doing the work.`,
          }
        : test.usual != null
          ? {
              title: 'This one didn’t beat your usual',
              body: `The best version got ${per(bestVal)} ${word} per 1,000 people reached, against your usual ${per(test.usual)}. A different opening won’t rescue it, so the next test is better spent on a different idea.`,
            }
          : { title: 'Too close to call', body: `The best version got ${per(bestVal)} ${word} per 1,000 people reached, and the others were close behind. A bigger difference between openings gives a clearer answer.` }
  const canPost = won || beatUsual
  return (
    <Flow
      back={back}
      title={test.idea}
      corner={
        won ? (
          <span className="tag tag-learn">
            <Line>{STAR}</Line>
            Winner found
          </span>
        ) : (
          <span className="tag tag-test">Results in</span>
        )
      }
    >
      <div className="scard card-highlight">
        <span className="card-label">Verdict</span>
        <h2 className="card-title">{won && verdict.winner_hook ? `Winner: “${verdict.winner_hook}”` : (takeaway?.title ?? CALL_TITLE[verdict.call] ?? verdict.call)}</h2>
        <p className="card-sub">
          {won && winnerValue != null
            ? `It got ${(winnerValue * 1000).toFixed(1)} ${word} per 1,000 people reached${test.usual != null ? `, against your usual ${(test.usual * 1000).toFixed(1)}` : ''}.`
            : (takeaway?.body ?? verdict.explanation ?? verdict.next_step)}{' '}
          {won && SURE[verdict.confidence]}
        </p>
        {!!test.followers_gained && test.followers_gained > 0 && (
          <div className="verdict-followers">
            <Line>
              <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
              <circle cx="9" cy="7" r="4" />
              <line x1="19" y1="8" x2="19" y2="14" />
              <line x1="22" y1="11" x2="16" y2="11" />
            </Line>
            <span>You gained {test.followers_gained.toLocaleString()} followers while this test ran</span>
          </div>
        )}
      </div>

      {measured.length > 0 && (
        <div className="scard">
          <span className="card-label">{word[0].toUpperCase() + word.slice(1)} per 1,000 people reached</span>
          <div className="compare-chart" role="img" aria-label={`${measured.length} versions compared on ${word} per 1,000 reached`}>
            {test.usual != null && (
              <div className="usual-line" style={{ left: `${Math.min(100, (test.usual / top) * 100)}%` }} aria-hidden>
                <span className="usual-label">Your usual: {(test.usual * 1000).toFixed(1)}</span>
              </div>
            )}
            {measured.map((v) => (
              <div key={v.id} className="bar-row">
                <div className="bar-row-head">
                  <span className="bar-row-name">“{v.recipe.hook_text}”</span>
                  <span className="bar-row-val">{(v.result!.value! * 1000).toFixed(1)}</span>
                </div>
                <div className="bar-track">
                  <div className={`bar-fill ${isWinner(v) ? 'is-winner' : ''}`} style={{ width: `${Math.max(2, (v.result!.value! / top) * 100)}%` }} />
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {measured.length > 0 && (
        <div className="scard">
          <span className="card-label">All {measured.length} versions</span>
          <div className="result-list">
            {measured.map((v) => (
              <div key={v.id} className="result-item">
                <div className="result-head">
                  <span className="result-hook">“{v.recipe.hook_text}”</span>
                  {isWinner(v) && <span className="tag tag-learn">Winner</span>}
                  {best?.id === v.id && <span className="tag tag-test">Best of these</span>}
                </div>
                <div className="result-metrics">
                  <div className="metric-cell">
                    <span className="metric-val">{num(v.result!.reach)}</span>
                    <span className="metric-lbl">Reached</span>
                  </div>
                  <div className="metric-cell">
                    <span className="metric-val">{num(v.result!.shares)}</span>
                    <span className="metric-lbl">Shares</span>
                  </div>
                  <div className="metric-cell">
                    <span className="metric-val">{num(v.result!.saves)}</span>
                    <span className="metric-lbl">Saves</span>
                  </div>
                  {v.result!.watched != null && (
                    <div className="metric-cell">
                      <span className="metric-val">{Math.round(v.result!.watched * 100)}%</span>
                      <span className="metric-lbl">Watched</span>
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {test.learned.length > 0 && (
        <div className="scard">
          <span className="card-label">What we learned</span>
          <span className="tag tag-learn" style={{ marginBottom: 10 }}>
            <Line>{STAR}</Line>
            Learn
          </span>
          {test.learned.map((l) => (
            <p key={l} className="card-title" style={{ fontSize: 19, lineHeight: '25px' }}>
              {l}
            </p>
          ))}
        </div>
      )}

      <div className="action-area">
        {canPost && posted?.status === 'published' && (
          <div className="trust-banner">
            <Line>{SHIELD}</Line>
            <span>
              {won ? 'The winner' : 'Your best version'} is posted to your followers.{' '}
              {posted.permalink && (
                <a className="underline" href={posted.permalink} target="_blank" rel="noreferrer">
                  Open on Instagram
                </a>
              )}
            </span>
          </div>
        )}
        {canPost && posted?.status !== 'published' && (
          <>
            <button
              type="button"
              className="btn-pill-dark is-wide"
              disabled={busy || (!!posted && posted.status !== 'failed')}
              onClick={() => {
                setBusy(true)
                setMsg(null)
                api<TestT>(`/tests/${test.id}/post-winner${best ? `?variant_id=${best.id}` : ''}`, { method: 'POST' })
                  .then(setTest, (e) => setMsg(e.message))
                  .finally(() => setBusy(false))
              }}
            >
              <span>{posted && posted.status !== 'failed' ? 'Posting to your followers…' : posted ? 'Try posting it again' : won ? 'Post the winner to your followers' : 'Post the best version to your followers'}</span>
              {ARROW}
            </button>
            <p className="btn-caption">
              {posted?.status === 'failed' ? "Instagram didn't take it. You can try again." : 'This posts it now as an ordinary reel that your followers see.'}
            </p>
            {!posted && (
              <p className="btn-caption">
                It is the same video as the trial reel, posted a second time. If the trial reel is still up, sharing that one with everyone in the Instagram app avoids a repeat.
              </p>
            )}
          </>
        )}
        {!won && !beatUsual && (
          <button type="button" className="btn-pill-dark is-wide" onClick={() => nav('/ideas')}>
            <span>Pick a different idea</span>
            {ARROW}
          </button>
        )}
        <button type="button" className="btn-pill-outline" onClick={() => nav(back)}>
          <span>{won ? 'Test another opening on this' : beatUsual ? 'Test a bigger difference on this idea' : 'Run another round on this idea'}</span>
          {ARROW}
        </button>
        <ErrorText error={msg} />
      </div>
    </Flow>
  )
}

// ---------- your numbers: the dashboard ----------

type Headline = { reels: number; reach: number; shares_per_reach: number | null; saves_per_reach: number | null; watch_share: number | null }
type NumReel = { id: string; caption: string | null; permalink: string | null; thumbnail_url: string | null; published_at: string; trial: boolean; value: number; times_usual: number | null }
type Group = { label: string; reels: number; value: number }
type Numbers = {
  days: number
  lead_metric: string
  usual: number | null
  followers: { now: number | null; target: number | null; gained: number | null; per_day: number | null; days: { day: string; gained: number | null }[]; markers: { day: string; kind: string }[] }
  now: Headline
  before: Headline | null
  reels: NumReel[]
  best: NumReel[]
  works: { opening: Group[]; format: Group[] }
  tests: { run: number; winners: number; lift: number | null }
  trial: { reels: number; reach: number }
  timing: null | { reels: number; enough: boolean; timezone: string; daypart: Group[]; weekday: Group[]; often: { label: string; weeks: number; value: number }[]; often_link: number | null; combo: Group[] }
  community: null | { said: { kind: string; label: string; comments: number }[]; read_on: string | null; followers: Crowd | null; engaged: Crowd | null }
}
type Share = { label: string; share: number }
type Crowd = { age: Share[]; gender: Share[]; city: Share[]; country: Share[] }

const GENDER: Record<string, string> = { F: 'Women', M: 'Men', U: 'Not stated' }
const placeName = (code: string) => {
  try {
    return new Intl.DisplayNames([], { type: 'region' }).of(code) ?? code
  } catch {
    return code
  }
}

// Who follows, who actually engages, and what they say. Instagram gives groups only, never people.
function CommunityCard({ c }: { c: NonNullable<Numbers['community']> }) {
  const who = c.followers
  const eng = c.engaged
  const p = (x: number) => `${Math.round(x * 100)}%`
  const top = (rows: Share[] | undefined) => (rows?.length ? [...rows].sort((a, b) => b.share - a.share)[0] : null)
  const g = top(who?.gender.filter((r) => r.label !== 'U'))
  const a = top(who?.age)
  const ea = top(eng?.age)
  const headline = who
    ? [g && g.share > 0.55 ? `Mostly ${GENDER[g.label].toLowerCase()}` : 'A mix of women and men', a && `most often aged ${a.label}`].filter(Boolean).join(', ')
    : 'What your viewers are saying'
  const followerShare = (label: string) => who?.age.find((r) => r.label === label)?.share
  const rows = (items: Share[], name: (l: string) => string, other?: Share[]) => {
    const most = Math.max(...items.map((i) => i.share)) || 1
    return (
      <div className="compare-list">
        {items.map((i) => {
          const e = other?.find((o) => o.label === i.label)
          return (
            <div key={i.label} className="bar-row">
              <div className="bar-row-head">
                <div className="bar-row-left">
                  <span className="bar-row-name">{name(i.label)}</span>
                  {e && <span className="bar-row-count">· {p(e.share)} of those engaging</span>}
                </div>
                <span className="bar-row-val">{p(i.share)}</span>
              </div>
              <div className="bar-track">
                <div className={`bar-fill ${i.share === most ? 'is-top' : ''}`} style={{ width: `${Math.max(3, (i.share / most) * 100)}%` }} />
              </div>
            </div>
          )
        })}
      </div>
    )
  }
  return (
    <section className="card" aria-label="Your community">
      <div className="card-header-row">
        <span className="card-label">Your community</span>
        <span className="tag tag-idea">Who’s watching</span>
      </div>
      <h2 className="card-title">{headline}</h2>
      {who && (
        <>
          <p className="card-sub">Your followers, as Instagram reports them. Groups only, never individual people.</p>
          {ea && a && ea.label !== a.label && followerShare(ea.label) != null && (
            <p className="card-sub">
              The people who engage most are aged {ea.label}: {p(ea.share)} of those engaging in the last 30 days, against {p(followerShare(ea.label)!)} of your followers.
            </p>
          )}
          {who.age.length > 0 && (
            <>
              <span className="group-sublabel is-first" style={{ marginTop: 16 }}>
                By age
              </span>
              {rows(who.age, (l) => l, eng?.age)}
            </>
          )}
          {who.gender.length > 0 && (
            <>
              <div className="divider" />
              <span className="group-sublabel">Women and men</span>
              {rows(who.gender, (l) => GENDER[l] ?? l, eng?.gender)}
            </>
          )}
          {(who.country.length > 0 || who.city.length > 0) && (
            <>
              <div className="divider" />
              <span className="group-sublabel">Where they are</span>
              {rows(who.country.length ? who.country : who.city, who.country.length ? placeName : (l) => l)}
              {who.country.length > 0 && who.city.length > 0 && <p className="empty-note">Top cities: {who.city.map((c) => `${c.label.split(',')[0]} (${p(c.share)})`).join(', ')}.</p>}
            </>
          )}
        </>
      )}
      {c.said.length > 0 && (
        <>
          {who && <div className="divider" />}
          <span className={`group-sublabel ${who ? '' : 'is-first'}`}>What they say in your comments</span>
          <div className="compare-list">
            {c.said.map((t) => (
              <div key={t.label} className="bar-row">
                <div className="bar-row-head">
                  <div className="bar-row-left">
                    <span className="bar-row-name">{t.label}</span>
                  </div>
                  <span className="bar-row-count">
                    {THEME_KIND[t.kind] ?? 'They say'} · {t.comments} {t.comments === 1 ? 'comment' : 'comments'}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </>
      )}
    </section>
  )
}

const LEAD_NAME: Record<string, string> = { shares_per_reach: 'Shares per 1,000 reached', saves_per_reach: 'Saves per 1,000 reached', watch_share: 'Average share of each reel watched' }
const times = (x: number) => `${x.toFixed(1).replace(/\.0$/, '')}x`

function NumbersPage({ me }: { me: Me }) {
  const [days, setDays] = useState(30)
  const { data: n, error } = useLoad(() => api<Numbers>(`/me/numbers?days=${days}`), [days])
  const [picked, setPicked] = useState<string | null>(null)
  const isWatch = n?.lead_metric === 'watch_share'
  const show = (v: number | null | undefined) => (v == null ? '–' : isWatch ? `${Math.round(v * 100)}%` : (v * 1000).toFixed(1))
  const rate = (v: number | null) => (v == null ? '–' : (v * 1000).toFixed(1))
  const pct = (v: number | null) => (v == null ? '–' : `${Math.round(v * 100)}%`)
  // "up from 8.9" for rates, "up 22%" for counts; nothing when there is no period before to compare with.
  const from = (now: number | null, was: number | null | undefined, fmt: (v: number | null) => string) =>
    now == null || was == null ? null : fmt(now) === fmt(was) ? 'same as before' : `${now > was ? 'up' : 'down'} from ${fmt(was)}`
  const change = (now: number, was: number | undefined) =>
    was == null || was === 0 ? null : now === was ? 'same as before' : `${now > was ? 'up' : 'down'} ${Math.abs(Math.round(((now - was) / was) * 100))}%`
  const down = (t: string | null) => (t?.startsWith('down') ? 'is-neutral' : '')
  const word = n ? metricWord(n.lead_metric) : 'shares'
  const leadKey = (n?.lead_metric ?? 'shares_per_reach') as 'shares_per_reach' | 'saves_per_reach' | 'watch_share'
  const lead = n ? from(n.now[leadKey], n.before?.[leadKey], isWatch ? pct : rate) : null
  const f = n?.followers
  const maxGain = Math.max(1, ...(f?.days.map((d) => d.gained ?? 0) ?? []))
  const marks = new Map(f?.markers.map((m) => [m.day, m.kind]) ?? [])
  const count = (k: string) => f?.markers.filter((m) => m.kind === k).length ?? 0
  const top = Math.max(n?.usual ?? 0, ...(n?.reels.map((r) => r.value) ?? [])) * 1.1 || 1
  const active = n?.reels.find((r) => r.id === picked) ?? n?.best[0]
  const bars = (groups: Group[], unit = 'reels') => {
    const best = Math.max(...groups.map((g) => g.value))
    const most = Math.max(best, n?.usual ?? 0) || 1
    return (
      <div className="compare-list">
        {groups.map((g) => (
          <div key={g.label} className="bar-row">
            <div className="bar-row-head">
              <div className="bar-row-left">
                <span className="bar-row-name">{g.label}</span>
                <span className="bar-row-count">
                  · {g.reels} {g.reels === 1 ? unit.replace(/s$/, '') : unit}
                </span>
              </div>
              <span className="bar-row-val">{show(g.value)}</span>
            </div>
            <div className="bar-track">
              <div className={`bar-fill ${g.value === best ? 'is-top' : ''}`} style={{ width: `${Math.max(3, (g.value / most) * 100)}%` }} />
            </div>
          </div>
        ))}
      </div>
    )
  }
  const others = (
    [
      ['shares_per_reach', 'Shares per 1,000', rate],
      ['saves_per_reach', 'Saves per 1,000', rate],
      ['watch_share', 'Avg. reel watched', pct],
    ] as const
  ).filter(([k]) => k !== leadKey)
  return (
    <div className="nums">
      <main className="app-shell">
        <header className="top-bar">
          <Link to="/" className="brand-mark">
            ← Creator testing
          </Link>
          <span className="top-handle">@{me.instagram?.username}</span>
        </header>
        <div className="screen-header">
          <div className="screen-title-row">
            <h1 className="screen-title">Your numbers</h1>
            <p className="screen-sub">
              Last {days} days · compared to the {days} days before
            </p>
          </div>
          <div className="period-switch" role="tablist" aria-label="Choose time period">
            {[7, 30, 90].map((d) => (
              <button key={d} type="button" role="tab" aria-selected={d === days} className={`btn-pill-sm ${d === days ? 'is-selected' : ''}`} onClick={() => setDays(d)}>
                {d} days
              </button>
            ))}
          </div>
        </div>
        <ErrorText error={error} />
        {n && f && (
          <>
            <section className="card" aria-label="Followers">
              <span className="card-label">Followers</span>
              <div className="follower-figure-row">
                <span className="follower-figure">{f.now?.toLocaleString() ?? '–'}</span>
                <span className="follower-total-label">Total followers</span>
              </div>
              {f.target && f.now != null && (
                <div className="goal-wrap">
                  <div className="goal-top">
                    <span className="goal-label">Goal: {f.target.toLocaleString()} followers</span>
                    <span className="goal-meta">
                      {Math.min(100, Math.round((f.now / f.target) * 100))}% · {Math.max(0, f.target - f.now).toLocaleString()} to go
                    </span>
                  </div>
                  <div className="goal-track" role="progressbar" aria-valuenow={f.now} aria-valuemin={0} aria-valuemax={f.target}>
                    <div className="goal-fill" style={{ width: `${Math.min(100, (f.now / f.target) * 100)}%` }} />
                  </div>
                </div>
              )}
              {f.days.length > 0 ? (
                <div className="chart-wrap" role="img" aria-label={`New followers per day over the last ${days} days`}>
                  <div className="chart-tooltip">New followers per day</div>
                  {f.days.map((d) => {
                    const h = Math.max(2, ((d.gained ?? 0) / maxGain) * 100)
                    return (
                      <div key={d.day} className="chart-bar-col" title={`${new Date(d.day).toLocaleDateString([], { day: 'numeric', month: 'short' })}: ${d.gained ?? 0}`}>
                        <div className="chart-bar is-ready" style={{ height: `${h}%` }} />
                        {marks.has(d.day) && <span className={`chart-dot is-ready ${marks.get(d.day) === 'winner' ? 'is-winner' : ''}`} style={{ bottom: `${h}%` }} />}
                      </div>
                    )
                  })}
                </div>
              ) : (
                <p className="empty-note">Instagram hasn’t given us daily follower numbers for this period yet.</p>
              )}
              <div className="follower-stats">
                <div className="stat-group">
                  <div className="stat-item">
                    <span className="stat-strong">
                      {f.gained == null ? '–' : `${f.gained >= 0 ? '+' : ''}${f.gained.toLocaleString()}`} in {f.days.length || days} days
                    </span>
                    {f.per_day != null && <span className="stat-sub">~{Math.round(f.per_day)} per day</span>}
                  </div>
                </div>
                <span className="chart-range">Last {days} days</span>
              </div>
              <div className="follower-marks">
                <span className="mark-item">
                  <span className="mark-dot" aria-hidden />
                  {count('test')} {count('test') === 1 ? 'test' : 'tests'} started
                </span>
                <span className="mark-item">
                  <span className="mark-dot is-winner" aria-hidden />
                  {count('winner')} {count('winner') === 1 ? 'winner' : 'winners'} found
                </span>
              </div>
            </section>

            <section className="card card-highlight" aria-label="Headline numbers">
              <div className="card-header-row">
                <span className="card-label">This period</span>
                <span className="tag tag-learn">{days} days</span>
              </div>
              <div className="headline-lead">
                <div className="headline-lead-left">
                  <span className="headline-big">{isWatch ? pct(n.now[leadKey]) : rate(n.now[leadKey])}</span>
                  <span className="headline-name">{LEAD_NAME[n.lead_metric]} · your main measure</span>
                </div>
                {lead && <span className={`delta-pill ${down(lead)}`}>{lead}</span>}
              </div>
              <div className="kpi-grid">
                <div className="kpi-cell">
                  <span className="kpi-val">{n.now.reach.toLocaleString()}</span>
                  <span className="kpi-lbl">People reached</span>
                  <span className={`kpi-change ${down(change(n.now.reach, n.before?.reach))}`}>{change(n.now.reach, n.before?.reach)}</span>
                </div>
                {others.map(([k, label, fmt]) => (
                  <div key={k} className="kpi-cell">
                    <span className="kpi-val">{fmt(n.now[k])}</span>
                    <span className="kpi-lbl">{label}</span>
                    <span className={`kpi-change ${down(from(n.now[k], n.before?.[k], fmt))}`}>{from(n.now[k], n.before?.[k], fmt)}</span>
                  </div>
                ))}
                <div className="kpi-cell">
                  <span className="kpi-val">{n.now.reels}</span>
                  <span className="kpi-lbl">Reels posted</span>
                  <span className="kpi-change is-neutral">
                    {n.before == null ? null : n.now.reels === n.before.reels ? 'same as before' : `${n.now.reels > n.before.reels ? 'up' : 'down'} ${Math.abs(n.now.reels - n.before.reels)} from before`}
                  </span>
                </div>
              </div>
            </section>

            <section className="card" aria-label="Each reel over time">
              <span className="card-label">{LEAD_NAME[n.lead_metric]} · each reel</span>
              <h2 className="card-title">How your reels did over time</h2>
              {n.reels.length === 0 ? (
                <p className="card-sub">No reels with results in this period yet.</p>
              ) : (
                <>
                  <p className="card-sub">Tap any bar to check the reel.{n.usual != null && ` Dashed line is your usual (${show(n.usual)}).`}</p>
                  <div className="shares-chart-box" role="img" aria-label={`Each reel in the last ${days} days on ${word}`}>
                    {active && (
                      <div className="shares-tooltip">
                        {(active.caption ?? 'Reel').slice(0, 26)} · {show(active.value)} ({active.trial ? 'Trial' : 'Reel'})
                      </div>
                    )}
                    {n.usual != null && (
                      <div className="usual-h-line" aria-hidden style={{ bottom: `calc(22px + (100% - 48px) * ${n.usual / top})` }}>
                        <span className="usual-h-label">Your usual: {show(n.usual)}</span>
                      </div>
                    )}
                    {n.reels.map((r, i) => (
                      <div key={r.id} className={`reel-bar-col ${active?.id === r.id ? 'is-active' : ''}`} role="button" tabIndex={0} onClick={() => setPicked(r.id)} onKeyDown={(e) => e.key === 'Enter' && setPicked(r.id)}>
                        <div className={`reel-bar ${r.trial ? 'is-trial' : ''}`} style={{ height: `${Math.max(3, Math.round((r.value / top) * 100))}%` }} />
                        <span className="reel-bar-date">{i === 0 && n.reels.length > 1 ? `${days}d ago` : i === n.reels.length - 1 ? 'Latest' : ''}</span>
                      </div>
                    ))}
                  </div>
                  <div className="chart-legend">
                    <span className="legend-item">
                      <span className="legend-swatch" aria-hidden />
                      Your reels
                    </span>
                    <span className="legend-item">
                      <span className="legend-swatch is-trial" aria-hidden />
                      Trial reels
                    </span>
                  </div>
                </>
              )}
            </section>

            {n.best.length > 0 && (
              <section className="card" aria-label="Best reels in the period">
                <div className="card-header-row">
                  <span className="card-label">Best reels</span>
                  <span className="tag tag-best">
                    <Line>{STAR}</Line>
                    Top {n.best.length}
                  </span>
                </div>
                <div className="reel-list">
                  {n.best.map((r) => (
                    <a key={r.id} className="reel-row" href={r.permalink ?? undefined} target="_blank" rel="noreferrer">
                      <div className={`reel-thumb ${r.thumbnail_url ? '' : 'is-empty'}`}>{r.thumbnail_url && <img src={r.thumbnail_url} alt="" />}</div>
                      <div className="reel-info">
                        <span className="reel-caption">{r.caption ? `“${r.caption}”` : 'A reel with no caption'}</span>
                        <div className="reel-metric-row">
                          <span className="reel-score">{isWatch ? `${show(r.value)} watched` : `${show(r.value)} ${word} per 1,000`}</span>
                          {r.times_usual != null && r.times_usual >= 1.1 && <span className="reel-mult">{times(r.times_usual)} usual</span>}
                        </div>
                      </div>
                    </a>
                  ))}
                </div>
              </section>
            )}

            {(n.works.opening.length > 0 || n.works.format.length > 0) && (
              <section className="card" aria-label="What works for you">
                <div className="card-header-row">
                  <span className="card-label">What works for you</span>
                  <span className="tag tag-learn">
                    <Line>{STAR}</Line>
                    Learn
                  </span>
                </div>
                <p className="card-sub" style={{ marginTop: 0 }}>
                  {isWatch ? 'Average share of the reel watched' : `Average ${word} per 1,000 reached`}, across all your reels.
                </p>
                {n.works.opening.length > 0 && (
                  <>
                    <span className="group-sublabel is-first">By opening type</span>
                    {bars(n.works.opening)}
                  </>
                )}
                {n.works.opening.length > 0 && n.works.format.length > 0 && <div className="divider" />}
                {n.works.format.length > 0 && (
                  <>
                    <span className={`group-sublabel ${n.works.opening.length ? '' : 'is-first'}`}>By format</span>
                    {bars(n.works.format)}
                  </>
                )}
              </section>
            )}

            {n.timing && (n.timing.daypart.length > 0 || n.timing.weekday.length > 0) && (
              <section className="card" aria-label="When you post">
                <div className="card-header-row">
                  <span className="card-label">When you post</span>
                  <span className="tag tag-learn">
                    <Line>{STAR}</Line>
                    {n.timing.enough ? 'Learn' : 'Early hint'}
                  </span>
                </div>
                <h2 className="card-title">
                  {(() => {
                    const best = [...n.timing.daypart].sort((a, b) => b.value - a.value)[0]
                    const day = [...n.timing.weekday].sort((a, b) => b.value - a.value)[0]
                    return best && n.timing.daypart.length > 1 ? `Your ${best.label.toLowerCase()} reels do best${day && n.timing.weekday.length > 1 ? `, and ${day.label}s lead the week` : ''}` : day && n.timing.weekday.length > 1 ? `${day.label}s lead your week so far` : 'Not enough spread in your posting times to compare yet'
                  })()}
                </h2>
                <p className="card-sub">
                  {isWatch ? 'Average share of the reel watched' : `Average ${word} per 1,000 reached`}, from {n.timing.reels} of your own reels.{' '}
                  {n.timing.enough ? 'Times and content move together, so treat this as a strong lead.' : 'That’s few enough for luck to play a part, so treat it as a hint until you’ve posted more.'}
                </p>
                {n.timing.daypart.length > 0 && (
                  <>
                    <span className="group-sublabel is-first" style={{ marginTop: 16 }}>
                      By time of day
                    </span>
                    {bars(n.timing.daypart)}
                  </>
                )}
                {n.timing.weekday.length > 0 && (
                  <>
                    <div className="divider" />
                    <span className="group-sublabel">By day of the week</span>
                    {bars(n.timing.weekday)}
                  </>
                )}
                {n.timing.often.length > 0 && (
                  <>
                    <div className="divider" />
                    <span className="group-sublabel">By how often you post</span>
                    {bars(n.timing.often.map((o) => ({ label: o.label, reels: o.weeks, value: o.value })), 'weeks')}
                    {n.timing.often_link != null && (
                      <p className="empty-note">
                        {Math.abs(n.timing.often_link) < 0.3
                          ? 'So far, posting more or less often hasn’t changed how each reel does.'
                          : n.timing.often_link > 0
                            ? 'So far, your busier weeks have also been your better weeks per reel.'
                            : 'So far, each reel has done better in weeks when you posted less.'}
                      </p>
                    )}
                  </>
                )}
                {n.timing.combo.length > 0 && n.timing.daypart.length > 1 && (
                  <>
                    <div className="divider" />
                    <span className="group-sublabel">Content and time together</span>
                    {bars(n.timing.combo)}
                  </>
                )}
                <p className="empty-note">Times are in your time zone ({n.timing.timezone.replace('_', ' ')}). Trial reels are left out, because they go to people who don’t follow you.</p>
              </section>
            )}

            {n.community && <CommunityCard c={n.community} />}

            <section className="card" aria-label="Tests">
              <div className="card-header-row">
                <span className="card-label">Tests</span>
                <span className="tag tag-test">Testing</span>
              </div>
              <h2 className="card-title">
                {n.tests.lift != null ? `Winners beat your usual by ${times(n.tests.lift)} on average` : n.tests.run ? 'No winner yet. Each test narrows it down.' : 'Run your first test to start this off'}
              </h2>
              <div className="test-stats-row">
                <div className="test-stat">
                  <span className="test-stat-val">{n.tests.run}</span>
                  <span className="test-stat-lbl">Tests run</span>
                </div>
                <div className="test-stat">
                  <span className="test-stat-val">{n.tests.winners}</span>
                  <span className="test-stat-lbl">Winners found</span>
                </div>
                <div className="test-stat">
                  <span className="test-stat-val">{n.tests.lift != null ? times(n.tests.lift) : '–'}</span>
                  <span className="test-stat-lbl">Avg. winner lift</span>
                </div>
              </div>
            </section>

            {n.trial.reels > 0 && (
              <section className="card" aria-label="Trial reels">
                <span className="card-label">Trial reels</span>
                <h2 className="card-title">{n.trial.reach.toLocaleString()} people who don’t follow you saw your trial reels</h2>
                <p className="card-sub">
                  That’s from {n.trial.reels} trial {n.trial.reels === 1 ? 'reel' : 'reels'} in this period. Trial reels go straight to new people, so you can test ideas without tiring your followers.
                </p>
              </section>
            )}
          </>
        )}
      </main>
    </div>
  )
}

// ---------- schedule an ordinary reel ----------

type Planned = { id: string; caption: string; status: string; scheduled_for: string | null; duration_s: number | null; notes: string[]; preview_url: string | null; permalink: string | null; problem: string | null; similar: Similar[]; held: boolean }
type Similar = { level: 'same' | 'close'; why: string[]; scheduled: boolean; caption: string | null; permalink: string | null; when: string | null; trial: boolean }
type PlannedList = { timezone: string; best_time: null | { daypart: string | null; hour: number | null; weekday: string | null; enough: boolean }; posts: Planned[] }

const WEEKDAY_NAMES = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
const pad = (n: number) => String(n).padStart(2, '0')
const toInput = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
const whenText = (iso: string) => new Date(iso).toLocaleString([], { weekday: 'long', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

// The next time the creator's best weekday and hour come round, at least an hour from now.
function nextBest(best: NonNullable<PlannedList['best_time']>) {
  const d = new Date()
  d.setMinutes(0, 0, 0)
  d.setHours(best.hour ?? 18)
  const want = best.weekday ? WEEKDAY_NAMES.indexOf(best.weekday) : -1
  for (let i = 0; i < 8; i++) {
    if ((want < 0 || d.getDay() === want) && d.getTime() > Date.now() + 3600_000) return d
    d.setDate(d.getDate() + 1)
  }
  return d
}

function PlannedCard({ p, best, reload }: { p: Planned; best: PlannedList['best_time']; reload: () => void }) {
  const [caption, setCaption] = useState(p.caption)
  const [when, setWhen] = useState(p.scheduled_for ? toInput(new Date(p.scheduled_for)) : '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [held, setHeld] = useState(false)
  const send = (body: object) => {
    setBusy(true)
    setError(null)
    return api<Planned>(`/planned/${p.id}`, { method: 'PATCH', body })
      .then(
        (out) => {
          setHeld(out.held)
          reload()
        },
        (e) => setError(e.message),
      )
      .finally(() => setBusy(false))
  }
  const remove = () => api(`/planned/${p.id}`, { method: 'DELETE' }).then(reload, (e) => setError(e.message))
  if (p.status === 'published')
    return (
      <div className="scard">
        <div className="stage-heading">
          <span className="stage-name">{p.scheduled_for ? whenText(p.scheduled_for) : 'Posted'}</span>
          <span className="tag tag-learn">Posted</span>
        </div>
        <p className="next-text">{p.caption || 'No caption'}</p>
        {p.permalink && (
          <a className="link-quiet" href={p.permalink} target="_blank" rel="noreferrer">
            Open on Instagram
          </a>
        )}
      </div>
    )
  const changed = caption !== p.caption || (when && (!p.scheduled_for || toInput(new Date(p.scheduled_for)) !== when))
  const bestWords = best && [best.weekday, best.daypart?.toLowerCase()].filter(Boolean).join(' ')
  return (
    <div className={`scard ${p.status === 'failed' ? 'card-ideas' : ''}`}>
      <div className="stage-heading">
        <span className="stage-name">{p.status === 'scheduled' && p.scheduled_for ? whenText(p.scheduled_for) : p.status === 'failed' ? 'This one didn’t post' : 'Needs a time'}</span>
        {p.status === 'scheduled' && <span className="tag tag-test">Scheduled</span>}
      </div>
      {p.problem && <p className="next-text">{p.problem}</p>}
      {p.similar.map((m, i) => (
        <SimilarNote key={i} m={m} />
      ))}
      <div className="version-edit">
        {p.preview_url && <video src={mediaPath(p.preview_url)} muted playsInline controls preload="metadata" style={{ maxHeight: 320, objectFit: 'contain', background: '#111' }} />}
        {p.notes.map((n) => (
          <span key={n} className="clip-check-note">
            {n}
          </span>
        ))}
        <div className="field-group">
          <label className="field-label" htmlFor={`pc-${p.id}`}>
            Caption
          </label>
          <textarea id={`pc-${p.id}`} className="text-area" rows={3} maxLength={2200} value={caption} onChange={(e) => setCaption(e.target.value)} />
        </div>
        <div className="field-group">
          <label className="field-label" htmlFor={`pw-${p.id}`}>
            When it goes out
          </label>
          <input id={`pw-${p.id}`} type="datetime-local" className="text-input" min={toInput(new Date())} value={when} onChange={(e) => setWhen(e.target.value)} />
          {best && bestWords && (
            <button type="button" className="link-quiet" onClick={() => setWhen(toInput(nextBest(best)))}>
              Use your best time so far: {bestWords}
              {best.enough ? '' : ' (an early hint)'}
            </button>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn-pill-sm is-selected" disabled={busy || !when || !changed} onClick={() => send({ caption, scheduled_for: new Date(when).toISOString() })}>
            {busy ? 'Saving…' : p.status === 'scheduled' ? 'Save changes' : 'Schedule it'}
          </button>
          {p.status === 'scheduled' && (
            <button type="button" className="btn-pill-sm" disabled={busy} onClick={() => send({ unschedule: true })}>
              Take off the schedule
            </button>
          )}
          <button type="button" className="btn-pill-sm" disabled={busy} onClick={() => confirm('Remove this reel from the app? It won’t be posted.') && remove()}>
            Remove
          </button>
        </div>
        {held && when && (
          <div className="similar-note is-same">
            <strong>We haven’t scheduled this.</strong>
            <span>It repeats something you’ve already posted. Change the video or the caption, or post it anyway.</span>
            <button type="button" className="link-quiet" disabled={busy} onClick={() => send({ caption, scheduled_for: new Date(when).toISOString(), anyway: true })}>
              Schedule it anyway
            </button>
          </div>
        )}
        <ErrorText error={error} />
      </div>
    </div>
  )
}

// A reel that repeats an earlier one: say what matches, and which post it was.
function SimilarNote({ m }: { m: Similar }) {
  const video = m.why.includes('video')
  const what = video ? 'the same video' : m.why.includes('caption') && m.level === 'same' ? 'the same caption and length' : m.why.includes('caption') ? 'the same caption' : 'almost the same caption'
  const which = m.scheduled ? 'a reel you’ve already scheduled' : `${m.trial ? 'a trial reel' : 'a reel'} you posted${m.when ? ` on ${new Date(m.when).toLocaleDateString([], { day: 'numeric', month: 'short' })}` : ''}`
  return (
    <div className={`similar-note ${m.level === 'same' ? 'is-same' : ''}`}>
      <strong>{m.level === 'same' ? 'This looks like a repeat.' : 'This is close to an earlier reel.'}</strong>
      <span>
        It has {what} as {which}
        {m.caption ? `: “${m.caption}”` : ''}. Instagram shows repeats to fewer people, and accounts that keep reposting can stop being recommended.{' '}
        {m.level === 'same' ? (video ? 'Use different footage, or leave this one out.' : 'Change the caption, or leave this one out.') : 'A fresh caption is enough.'}
      </span>
      {m.permalink && (
        <a className="link-quiet" href={m.permalink} target="_blank" rel="noreferrer">
          See the earlier reel
        </a>
      )}
    </div>
  )
}

function SchedulePage() {
  const { data, error, reload } = useLoad(() => api<PlannedList>('/me/planned'))
  const [pct, setPct] = useState<number | null>(null)
  const [waiting, setWaiting] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const pick = async (file: File) => {
    setMsg(null)
    try {
      const { id, upload_url } = await api<{ id: string; upload_url: string }>('/me/planned', { method: 'POST' })
      setPct(0)
      await upload(upload_url, file, setPct, setWaiting)
      await api(`/planned/${id}/uploaded`, { method: 'POST' })
      reload()
    } catch (e) {
      setMsg((e as Error).message)
    } finally {
      setPct(null)
      setWaiting(false)
    }
  }
  const open = data?.posts.filter((p) => p.status !== 'published') ?? []
  const done = data?.posts.filter((p) => p.status === 'published') ?? []
  return (
    <Flow back="/" title="Schedule a reel" sub="Add a finished reel and pick when it goes out. It posts as an ordinary reel, so your followers see it.">
      <ErrorText error={error} />
      <div className="scard">
        <span className="card-label">Add a reel</span>
        {pct !== null ? (
          <div>
            <div className="bar-track">
              <div className="bar-fill is-winner" style={{ width: `${pct}%` }} />
            </div>
            <p className="helper-note">{waiting ? 'Connection dropped. Picking up where it left off…' : `Uploading ${pct}%`}</p>
          </div>
        ) : (
          <label className="btn-pill-outline">
            <span>Choose a video</span>
            {ARROW}
            <input type="file" accept="video/*" className="hidden" onChange={(e) => e.target.files?.[0] && pick(e.target.files[0])} />
          </label>
        )}
        <p className="helper-note">Upright video, at least 3 seconds. Nothing posts until you give it a time.</p>
        <ErrorText error={msg} />
      </div>
      {open.map((p) => (
        <PlannedCard key={p.id} p={p} best={data!.best_time} reload={reload} />
      ))}
      {done.length > 0 && <span className="card-label" style={{ padding: '4px 4px 0' }}>Already posted</span>}
      {done.map((p) => (
        <PlannedCard key={p.id} p={p} best={null} reload={reload} />
      ))}
    </Flow>
  )
}

// ---------- settings and privacy ----------

// Reviewers only: put someone on the pilot list so they can sign in.
function InviteCard() {
  const [email, setEmail] = useState('')
  const [done, setDone] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const invite = () => {
    setError(null)
    api<{ email: string }>('/review/invites', { method: 'POST', body: { email: email.trim() } }).then(
      (r) => {
        setDone(r.email)
        setEmail('')
      },
      (e) => setError(e.message),
    )
  }
  return (
    <div className="scard">
      <div className="field-group">
        <label className="field-label" htmlFor="set-invite">
          Invite someone to the pilot
        </label>
        <input id="set-invite" className="text-input" type="email" inputMode="email" autoCapitalize="none" placeholder="Their email address" value={email} onChange={(e) => (setEmail(e.target.value), setDone(null))} />
      </div>
      <p className="helper-note">{done ? `${done} can now sign in with that email. We don’t send them anything, so tell them yourself.` : 'Only you see this. They sign in with this exact email, by Google or by email link.'}</p>
      <button type="button" className="btn-pill-sm is-selected" disabled={!/^\S+@\S+\.\S+$/.test(email.trim())} onClick={invite}>
        Add them
      </button>
      <ErrorText error={error} />
    </div>
  )
}

function SettingsPage({ me, reloadMe }: { me: Me; reloadMe: () => void }) {
  const [name, setName] = useState(me.display_name ?? '')
  const [goal, setGoal] = useState(me.goal)
  const [target, setTarget] = useState(me.follower_goal ? String(me.follower_goal) : '')
  const [voice, setVoice] = useState(me.onboarding?.voice ?? '')
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const number = Number(target.replace(/[^0-9]/g, '')) || 0
  const followers = me.instagram?.followers_count ?? 0
  const save = () => {
    setError(null)
    api('/me', { method: 'PATCH', body: { display_name: name, goal, follower_goal: number, voice } }).then(
      () => {
        setSaved(true)
        reloadMe()
      },
      (e) => setError(e.message),
    )
  }
  return (
    <Flow back="/" title="Settings">
      <div className="scard">
        <div className="field-group">
          <label className="field-label" htmlFor="set-name">
            Your first name
          </label>
          <input id="set-name" className="text-input" value={name} onChange={(e) => (setName(e.target.value), setSaved(false))} />
        </div>
      </div>
      <div className="scard">
        <span className="field-label">What do you want most from Instagram right now?</span>
        <div className="choice-list" role="radiogroup" aria-label="What do you want most from Instagram right now?">
          {GOALS.map(([g, head, hint]) => (
            <Choice key={g} on={goal === g} onClick={() => (setGoal(g), setSaved(false))} head={head} hint={hint} />
          ))}
        </div>
        <p className="helper-note">Changing this changes how new tests are judged. Finished tests keep their results.</p>
      </div>
      <div className="scard">
        <div className="field-group">
          <label className="field-label" htmlFor="set-goal">
            The follower number you’re aiming for
          </label>
          <input id="set-goal" className="text-input" inputMode="numeric" placeholder="For example 2,000" value={target} onChange={(e) => (setTarget(e.target.value), setSaved(false))} />
        </div>
        <p className="helper-note">
          {number > 0 && number <= followers
            ? `You’re already at ${followers.toLocaleString()}. Pick a number above that.`
            : `You’re at ${followers.toLocaleString()} today. Leave this empty and we’ll aim for the next round number.`}
        </p>
      </div>
      <div className="scard">
        <div className="field-group">
          <label className="field-label" htmlFor="set-voice">
            How you write
          </label>
          <textarea id="set-voice" className="text-area" rows={3} maxLength={400} placeholder="For example: dry and a bit sarcastic, short sentences, no exclamation marks" value={voice} onChange={(e) => (setVoice(e.target.value), setSaved(false))} />
        </div>
        <p className="helper-note">We use this, your past captions and the wording you approve to write opening lines and captions that sound like you.</p>
      </div>
      <div className="action-area">
        <button type="button" className="btn-pill-dark is-wide" disabled={name.trim().length < 1 || (number > 0 && number <= followers)} onClick={save}>
          <span>{saved ? 'Saved' : 'Save'}</span>
          {ARROW}
        </button>
        <ErrorText error={error} />
      </div>

      {me.reviewer && <InviteCard />}

      <div className="scard">
        <span className="card-label">Instagram</span>
        <p className="next-text">
          Connected as @{me.instagram?.username}
          {me.instagram?.followers_count != null ? `, ${me.instagram.followers_count.toLocaleString()} followers` : ''}.
        </p>
        <div style={{ marginTop: 14 }}>
          <button
            type="button"
            className="btn-pill-outline"
            onClick={() => {
              if (!confirm('Disconnect Instagram? Tests that are running will pause until you connect again.')) return
              api('/me/instagram/disconnect', { method: 'POST' }).then(reloadMe, (e) => setError(e.message))
            }}
          >
            <span>Disconnect Instagram</span>
            {ARROW}
          </button>
        </div>
        <p className="helper-note">Nothing is deleted. Connect again to carry on.</p>
      </div>

      <div className="scard">
        <span className="card-label">Your account</span>
        {me.email && <p className="next-text">Signed in as {me.email}</p>}
        <div className="wait-list">
          <Link to="/privacy" className="wait-item">
            <span>What we read, post and keep</span>
            {ARROW}
          </Link>
          <button type="button" className="wait-item" onClick={() => api('/auth/logout', { method: 'POST' }).then(reloadMe)}>
            <span>Sign out</span>
            {ARROW}
          </button>
          <button
            type="button"
            className="wait-item"
            onClick={async () => {
              if (!confirm('Delete your account and all your data? This cannot be undone.')) return
              await api('/me', { method: 'DELETE' })
              reloadMe()
            }}
          >
            <span>Delete my account and all my data</span>
            {ARROW}
          </button>
        </div>
      </div>
    </Flow>
  )
}

const PRIVACY: [string, string[]][] = [
  ['What we read from Instagram', ['Your reels and how each one did: reach, shares, saves and watch time.', 'The comments on your reels, to spot what your viewers ask for.', 'Your follower count, day by day.', 'Group counts of who follows and engages with you: age, gender, city and country. Never individual people.']],
  ['What we post', ['Only versions you have looked at and approved, at the times shown on screen.', 'Test versions go out as trial reels, which Instagram shows to people who don’t follow you.', 'A winner is posted to your followers only when you tap the button.', 'A reel you schedule yourself is posted once, at the time you chose.']],
  ['What we keep', ['Your name, email address and the answers you gave when you set up.', 'The clips you upload and the versions we cut from them.', 'The results of your tests and what they taught us about your account.']],
  ['How we work it out', ['An AI model reads your captions, comments and videos to describe them and to suggest ideas.', 'The results themselves are counted from Instagram’s own numbers.', 'We never keep the names of the people who comment, and never send them to the AI.']],
  ['Who else handles it', ['Google Cloud runs the app and stores your data and videos in London.', 'Google’s Gemini AI reads captions, comments and videos for us. It does not train on them, and may process them outside the UK.', 'Brevo sends our emails, so it sees your email address.', 'Meta, through Instagram’s official API.']],
  ['Leaving', ['Disconnecting Instagram in Settings stops us reading or posting straight away.', 'Removing the app inside Instagram does the same as disconnecting.', 'Deleting your account in Settings removes your data and your videos from our systems at once. Backup copies are gone within 7 days.', 'Asking Meta to delete your data from inside Instagram or Facebook does the same as deleting your account.']],
]

function PrivacyPage() {
  return (
    <Flow back="/" title="What we read, post and keep" sub="In plain words.">
      {PRIVACY.map(([head, lines]) => (
        <div key={head} className="scard">
          <span className="card-label">{head}</span>
          <div className="wait-list">
            {lines.map((l) => (
              <div key={l} className="wait-item is-tip">
                <span>{l}</span>
              </div>
            ))}
          </div>
        </div>
      ))}
    </Flow>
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
    // Everyone confirms they are 18 or over once, including people who joined before it was asked.
    if (!me.display_name || !me.adult_confirmed) return <Profile onDone={loadMe} initialName={me.display_name} />
    // Instagram before the questions: it is the step most likely to need fixing, so find out early.
    if (!me.instagram) return <Connect />
    if (!me.onboarding?.viewer) return <Onboarding name={me.display_name} me={me} onDone={loadMe} />
    return (
      <Routes>
        <Route path="/" element={<Home me={me} reloadMe={loadMe} />} />
        <Route path="/reels" element={<ReelsPage me={me} />} />
        <Route path="/insights" element={<InsightsPage me={me} />} />
        <Route path="/ideas" element={<IdeasPage me={me} />} />
        <Route path="/numbers" element={<NumbersPage me={me} />} />
        <Route path="/schedule" element={<SchedulePage />} />
        <Route path="/settings" element={<SettingsPage me={me} reloadMe={loadMe} />} />
        <Route path="/concepts/:id" element={<ConceptPage />} />
        <Route path="/plans/:id" element={<PlanPage />} />
        <Route path="/briefs/:id" element={<BriefPage />} />
        <Route path="/tests/:id" element={<TestPage />} />
      </Routes>
    )
  }
  return (
    <Routes>
      <Route path="/signin" element={<SignInLink onDone={loadMe} />} />
      <Route path="/deletion" element={<DeletionStatus />} />
      <Route path="/privacy" element={<PrivacyPage />} />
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
