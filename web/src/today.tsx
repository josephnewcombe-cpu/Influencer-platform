// "Try this today": the one thing to make, at the top of Home, and the guided flow that builds it
// into trial reels. Kept in its own file so Home stays readable.
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom'
import { api, type TestT } from './api'

export type ProofReel = { line: string; views: number; shares: number; saves: number; trial: boolean; published_at: string; permalink: string | null; thumbnail_url?: string | null }
export type TodayClip = {
  post_id: string
  shows: string
  about: string
  format: string | null
  views: number
  shares: number
  saves: number
  times_usual: number
  first_line: string
  permalink: string | null
  thumbnail_url: string | null
  published_at: string
  seconds: number | null
  times_posted?: number
}
export type Style = 'classic' | 'label' | 'shade'
export type Reason = { kind: string; line: string; reels: ProofReel[]; comments: string[] }
export type OpeningDetail = { line: string; type: string | null; type_name: string | null; why: string; evidence: Reason[] }
export type Today = {
  headline: string
  summary?: string
  why: string
  clip: TodayClip
  openings: string[]
  opening_details?: OpeningDetail[]
  style: Style
  style_name: string
  style_why: string
  caption: string
  versions: number
  reasons: Reason[]
  other_clips: TodayClip[]
  made_at: string
  day: string
  started_test_id: string | null
}

export const STYLE_NAMES: Record<Style, string> = {
  classic: 'Bold with an outline',
  label: 'White label',
  shade: 'Dark panel',
}
const REASON_LABEL: Record<string, string> = {
  clip: 'The clip',
  hooks: 'How your openings do',
  winner: 'A reel that travelled',
  same_clip: 'Same clip, different words',
  comments: 'What your followers ask',
  pattern: 'From your trials',
  subject: 'A subject that travels',
}

const ARROW = (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
    <line x1="5" y1="12" x2="19" y2="12" />
    <polyline points="12 5 19 12 12 19" />
  </svg>
)

const gaps = (text: string) => text.match(/\[[^\]]*\]/g) ?? []
const shortDate = (iso: string) => new Date(iso).toLocaleDateString([], { day: 'numeric', month: 'short' })

// A phone-shaped frame showing the clip with the opening drawn on it the way the render will.
export function ClipPreview({ clip, text, style, size = 'md', textClass }: { clip: Pick<TodayClip, 'thumbnail_url' | 'shows'>; text?: string; style?: Style; size?: 'sm' | 'md' | 'lg'; textClass?: string }) {
  const [broken, setBroken] = useState(false)
  return (
    <div className={`clip-frame is-${size}`}>
      {clip.thumbnail_url && !broken ? (
        <img src={clip.thumbnail_url} alt={clip.shows || 'Your clip'} loading="lazy" referrerPolicy="no-referrer" onError={() => setBroken(true)} />
      ) : (
        <div className="clip-empty">
          <span>{clip.shows || 'Your clip'}</span>
        </div>
      )}
      {text && (
        <div className="clip-words">
          <span className={`clip-text is-${style ?? 'classic'} ${textClass ?? ''}`}>{text}</span>
        </div>
      )}
    </div>
  )
}

const PLAY = (
  <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden>
    <path d="M8 5.5v13a1 1 0 0 0 1.5.86l10.5-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5Z" />
  </svg>
)

// The clip itself, tap to play it here with the opening drawn on top. Instagram's video links
// expire, so a fresh one is fetched on tap; if Instagram won't give one, it opens on Instagram.
export function PlayableClip({ clip, text, style, size = 'lg' }: { clip: TodayClip; text?: string; style?: Style; size?: 'sm' | 'md' | 'lg' }) {
  const [url, setUrl] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const play = () => {
    setBusy(true)
    api<{ url: string }>(`/me/posts/${clip.post_id}/video`)
      .then((r) => setUrl(r.url))
      .catch(() => {
        setFailed(true)
        if (clip.permalink) window.open(clip.permalink, '_blank', 'noreferrer')
      })
      .finally(() => setBusy(false))
  }
  if (url)
    return (
      <div className={`clip-frame is-${size}`}>
        <video src={url} poster={clip.thumbnail_url ?? undefined} autoPlay playsInline loop muted controls onError={() => (setUrl(null), setFailed(true))} />
        {text && (
          <div className="clip-words">
            <span className={`clip-text is-${style ?? 'classic'}`}>{text}</span>
          </div>
        )}
      </div>
    )
  return (
    <button type="button" className="clip-play" onClick={play} disabled={busy || (failed && !clip.permalink)} aria-label="Play this clip">
      <ClipPreview clip={clip} text={text} style={style} size={size} />
      <span className="clip-play-btn">{busy ? '…' : PLAY}</span>
      {failed && <span className="clip-play-note">Opens on Instagram</span>}
    </button>
  )
}

function ReelTile({ r }: { r: ProofReel }) {
  const inner = (
    <>
      <ClipPreview clip={{ thumbnail_url: r.thumbnail_url ?? null, shows: r.line }} size="sm" />
      <span className="reel-tile-line">“{r.line}”</span>
      <span className="reel-tile-meta">
        {r.views.toLocaleString()} views · {r.shares} shares · {r.saves} saves
      </span>
      <span className="reel-tile-meta">
        {r.trial ? 'Trial' : 'Main reel'} · {shortDate(r.published_at)}
      </span>
    </>
  )
  return r.permalink ? (
    <a className="reel-tile" href={r.permalink} target="_blank" rel="noreferrer">
      {inner}
    </a>
  ) : (
    <div className="reel-tile">{inner}</div>
  )
}

// The evidence behind a recommendation: reels as tiles you can open, comments word for word.
export function Evidence({ reasons }: { reasons: Today['reasons'] }) {
  return (
    <div className="today-evidence">
      {reasons.map((r) => (
        <div key={r.line} className="today-reason">
          <span className="finding-meta">{REASON_LABEL[r.kind] ?? 'From your account'}</span>
          <p className="finding-text">{r.line}</p>
          {r.comments.length > 0 && (
            <div className="today-quotes">
              {r.comments.map((c) => (
                <p key={c} className="evidence-quote">
                  “{c}”
                </p>
              ))}
            </div>
          )}
          {r.reels.length > 0 && (
            <div className="reel-strip">
              {r.reels.map((x) => (
                <ReelTile key={(x.permalink ?? '') + x.line + x.views} r={x} />
              ))}
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

export const NOT_FOR_ME = ['Not true for me', 'Not how I talk', 'Wrong subject', 'Too clickbaity', 'Done this before']

// Saying why something doesn't fit. Her words are kept and every later suggestion is told to avoid the same miss.
function TurnDown({ label, busyLabel, onSend, dark = false }: { label: string; busyLabel: string; onSend: (reason: string) => Promise<unknown>; dark?: boolean }) {
  const [chips, setChips] = useState<string[]>([])
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const reason = [...chips, note.trim()].filter(Boolean).join('. ')
  return (
    <div className={`turn-down ${dark ? 'is-dark' : ''}`}>
      <span className="today-step-label">Why doesn’t it fit?</span>
      <div className="today-nudges">
        {NOT_FOR_ME.map((c) => (
          <button key={c} type="button" className={`btn-pill-sm ${chips.includes(c) ? 'is-selected' : ''}`} onClick={() => setChips(chips.includes(c) ? chips.filter((x) => x !== c) : [...chips, c])}>
            {c}
          </button>
        ))}
      </div>
      <input className="today-input" placeholder="In your own words (optional)" value={note} maxLength={250} onChange={(e) => setNote(e.target.value)} aria-label="Why it doesn't fit" />
      <button
        type="button"
        className="btn-pill-sm"
        disabled={busy || reason.length < 2}
        onClick={() => {
          setBusy(true)
          setError(null)
          onSend(reason)
            .catch((e) => setError(e.message))
            .finally(() => setBusy(false))
        }}
      >
        {busy ? busyLabel : label}
      </button>
      {error && <p className="today-error">{error}</p>}
      <span className="today-step-note">We remember this, so we don’t suggest the same kind of thing again.</span>
    </div>
  )
}

// Top of Home: one thing to make today, with the reasons a tap away and the evidence a tap further.
export function TodayCard({ t, onAnother }: { t: Today; onAnother: (reason?: string) => Promise<unknown> }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [why, setWhy] = useState(false)
  const [shown, setShown] = useState(0)
  const clip = t.clip
  const details = t.openings.map((line, i) => t.opening_details?.[i] ?? { line, type: null, type_name: null, why: '', evidence: [] })
  const fresh = t.day === new Date().toISOString().slice(0, 10)
  const holes = gaps(t.caption).length
  return (
    <section className="today-card" aria-label="Try this today">
      <div className="today-top">
        <span className="today-kicker">Try this today</span>
        <span className="today-fresh">{fresh ? 'New this morning' : `From ${shortDate(t.made_at)}`}</span>
      </div>
      <h2 className="today-headline">{t.headline}</h2>

      <div className="today-hero">
        <PlayableClip clip={clip} text={t.openings[shown]} style={t.style} />
        <div className="today-hero-side">
          <span className="today-step-label">Use this clip</span>
          <p className="today-clip-stats">
            <strong>{clip.views.toLocaleString()}</strong> views
            {clip.times_usual >= 1.2 && (
              <>
                {' · '}
                <strong>{clip.times_usual}x</strong> your usual
              </>
            )}
          </p>
          <p className="today-clip-stats">
            Posted {shortDate(clip.published_at)}
            {(clip.times_posted ?? 1) > 1 && ` · used ${clip.times_posted} times`}
          </p>
          <span className="today-step-label" style={{ marginTop: 8 }}>
            Overlay
          </span>
          <span className="today-step-value">
            <span className={`style-chip is-${t.style}`}>Aa</span> {t.style_name}
          </span>
        </div>
      </div>

      <div className="today-openings">
        <span className="today-step-label">
          {t.versions} openings to test, one per trial reel
        </span>
        <ol className="today-opening-list">
          {details.map((d, i) => (
            <li key={d.line}>
              <button type="button" className={`today-opening ${i === shown ? 'is-on' : ''}`} onClick={() => setShown(i)} aria-pressed={i === shown}>
                <span className="today-opening-n">{i + 1}</span>
                <span className="today-opening-line">“{d.line}”</span>
                {d.type_name && <span className="today-opening-type">{d.type_name}</span>}
              </button>
            </li>
          ))}
        </ol>
        <span className="today-step-note">Same clip and caption on each, so you learn which words work. Tap one to see it on the clip.</span>
      </div>

      <div className="today-caption-row">
        <span className="today-step-label">Caption</span>
        <span className="today-step-value today-caption">{t.caption.split('\n')[0]}</span>
        {holes > 0 && <span className="today-step-note">Has {holes === 1 ? 'one gap' : `${holes} gaps`} for you to fill in. We never guess your details.</span>}
      </div>

      {t.started_test_id ? (
        <Link to={`/tests/${t.started_test_id}`} className="today-go">
          <span>You’ve started this. Check your versions</span>
          {ARROW}
        </Link>
      ) : (
        <Link to="/today" className="today-go">
          <span>Make it now</span>
          {ARROW}
        </Link>
      )}

      <div className="today-why-box">
        <span className="today-step-label">Why we suggest this</span>
        <p className="today-why-lead">{t.summary || t.reasons[0]?.line}</p>
        <details className="today-why">
          <summary>Show the numbers, reels and comments</summary>
          {t.why && <p className="today-why-text">{t.why}</p>}
          <Evidence reasons={t.reasons} />
        </details>
      </div>

      {why ? (
        <TurnDown dark label="Suggest something else" busyLabel="Finding another. About 20 seconds…" onSend={(reason) => onAnother(reason)} />
      ) : (
        <div style={{ display: 'flex', gap: 16 }}>
          <button type="button" className="today-another" onClick={() => setWhy(true)}>
            Not right for me
          </button>
          <button
            type="button"
            className="today-another"
            disabled={busy}
            onClick={() => {
              setBusy(true)
              setError(null)
              onAnother()
                .catch((e) => setError(e.message))
                .finally(() => setBusy(false))
            }}
          >
            {busy ? 'Finding another. About 20 seconds…' : 'Just show me another'}
          </button>
        </div>
      )}
      {error && <p className="today-error">{error}</p>}
    </section>
  )
}

// ---------- the guided flow ----------

const STEPS = ['Clip', 'Words', 'Overlay', 'Caption', 'Make'] as const

type Draft = { post_id: string; openings: string[]; style: Style; caption: string }

function Options({ kind, current, about, onPick }: { kind: 'hook' | 'caption'; current: string; about: string; onPick: (s: string) => void }) {
  const [opts, setOpts] = useState<string[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const ask = (nudge?: string) => {
    setBusy(true)
    setError(null)
    api<{ options: string[] }>('/me/today/options', { body: { kind, current, about, nudge } })
      .then((r) => setOpts(r.options), (e) => setError(e.message))
      .finally(() => setBusy(false))
  }
  return (
    <div className="today-options">
      <div className="today-nudges">
        <button type="button" className="btn-pill-sm" disabled={busy} onClick={() => ask()}>
          {busy ? 'Writing…' : 'Write it another way'}
        </button>
        {(['shorter', 'bolder', 'warmer'] as const).map((n) => (
          <button key={n} type="button" className="btn-pill-sm" disabled={busy} onClick={() => ask(n)}>
            {n[0].toUpperCase() + n.slice(1)}
          </button>
        ))}
      </div>
      {error && <p className="today-error">{error}</p>}
      {opts?.map((o) => (
        <button
          key={o}
          type="button"
          className="today-option"
          onClick={() => {
            onPick(o)
            setOpts(null)
          }}
        >
          {o}
        </button>
      ))}
    </div>
  )
}

export function TodayPage() {
  const nav = useNavigate()
  const [t, setT] = useState<Today | null | undefined>(undefined)
  const [error, setError] = useState<string | null>(null)
  const [step, setStep] = useState(0)
  const [d, setD] = useState<Draft | null>(null)
  const [open, setOpen] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [details, setDetails] = useState<Record<string, OpeningDetail>>({})
  const [rejecting, setRejecting] = useState<number | null>(null)

  useEffect(() => {
    api<{ today: Today | null }>('/me/today').then(
      (r) => {
        setT(r.today)
        if (!r.today) return
        setDetails(Object.fromEntries((r.today.opening_details ?? []).map((o) => [o.line, o])))
        const saved = localStorage.getItem(`ctp.today.${r.today.made_at}`)
        setD(saved ? (JSON.parse(saved) as Draft) : { post_id: r.today.clip.post_id, openings: r.today.openings, style: r.today.style, caption: r.today.caption })
      },
      (e) => setError(e.message),
    )
  }, [])
  // Keep her edits if she leaves and comes back the same day.
  useEffect(() => {
    if (t && d) localStorage.setItem(`ctp.today.${t.made_at}`, JSON.stringify(d))
  }, [t, d])
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [step])

  const clips = useMemo(() => (t ? [t.clip, ...t.other_clips] : []), [t])
  const clip = clips.find((c) => c.post_id === d?.post_id) ?? t?.clip
  const set = useCallback((p: Partial<Draft>) => setD((x) => (x ? { ...x, ...p } : x)), [])

  if (t === undefined || (t && !d))
    return (
      <FlowShell title="Try this today">
        {error ? <p className="today-error">{error}</p> : <p className="screen-sub">Loading…</p>}
      </FlowShell>
    )
  if (t === null || !d || !clip)
    return (
      <FlowShell title="Try this today">
        <p className="screen-sub">We need a few more reels we can watch before we can suggest one. Check back once your reels have been read.</p>
      </FlowShell>
    )

  const openings = d.openings
  const caption = d.caption
  const left = gaps(caption)
  const cleanOpenings = openings.map((o) => o.trim()).filter(Boolean)
  const canNext = [true, cleanOpenings.length >= 2, true, left.length === 0 && caption.trim().length > 1, true][step]

  const start = () => {
    setBusy(true)
    setError(null)
    api<TestT>('/me/today/start', { body: { post_id: d.post_id, openings: cleanOpenings, caption: caption.trim(), style: d.style, idea: t.headline } })
      .then((test) => nav(`/tests/${test.id}`))
      .catch((e) => {
        setError(e.message)
        setBusy(false)
      })
  }

  return (
    <FlowShell title={t.headline} back={step === 0 ? '/' : undefined} onBack={step > 0 ? () => setStep(step - 1) : undefined}>
      <div className="today-steps" role="list">
        {STEPS.map((s, i) => (
          <button key={s} type="button" role="listitem" className={`today-dot ${i === step ? 'is-now' : i < step ? 'is-done' : ''}`} onClick={() => i < step && setStep(i)} aria-current={i === step}>
            <span>{i + 1}</span>
            {s}
          </button>
        ))}
      </div>

      {step === 0 && (
        <section className="scard">
          <span className="card-label">1. The clip to use</span>
          <p className="screen-sub" style={{ marginTop: 0 }}>
            We’ll reuse this reel’s footage, so there’s nothing to film. Your new words go over the first three seconds.
          </p>
          <div className="today-hero">
            <PlayableClip clip={clip} text={cleanOpenings[0]} style={d.style} />
            <div className="today-hero-side">
              <p className="today-clip-shows">{clip.shows || clip.about}</p>
              <p className="today-clip-stats">
                <strong>{clip.views.toLocaleString()}</strong> views · <strong>{clip.times_usual}x</strong> your usual
              </p>
              <p className="today-clip-stats">It opened with “{clip.first_line}”</p>
              {(clip.times_posted ?? 1) > 1 && (
                <p className="today-clip-stats">
                  You’ve posted this footage {clip.times_posted} times. Instagram shows reused footage less, so we won’t suggest it again after this.
                </p>
              )}
              {clip.permalink && (
                <a className="today-watch" href={clip.permalink} target="_blank" rel="noreferrer">
                  Watch it on Instagram
                </a>
              )}
            </div>
          </div>
          {clips.length > 1 && (
            <>
              <span className="card-label" style={{ marginTop: 20 }}>
                Or pick a different clip
              </span>
              <div className="reel-strip">
                {clips.map((c) => (
                  <button key={c.post_id} type="button" className={`reel-tile is-pick ${c.post_id === d.post_id ? 'is-on' : ''}`} onClick={() => set({ post_id: c.post_id })}>
                    <ClipPreview clip={c} size="sm" />
                    <span className="reel-tile-line">{c.shows || c.about}</span>
                    <span className="reel-tile-meta">
                      {c.views.toLocaleString()} views · {c.times_usual}x usual
                    </span>
                    {c.post_id === t.clip.post_id && <span className="reel-tile-tag">Suggested</span>}
                  </button>
                ))}
              </div>
            </>
          )}
          <p className="card-sub">We only suggest reels we’ve been able to watch, and footage you’ve already posted three times or more is left out, because Instagram shows reused footage less. Reels with licensed music can’t be downloaded, so they don’t appear here.</p>
        </section>
      )}

      {step === 1 && (
        <section className="scard">
          <span className="card-label">2. Words on screen</span>
          <p className="screen-sub" style={{ marginTop: 0 }}>
            Each line becomes one trial reel. Keep them clearly different so the test tells you something. Edit any of them.
          </p>
          <div className="today-openings">
            {openings.map((o, i) => (
              <div key={i} className="today-opening">
                <div className="today-opening-row">
                  <span className="today-num">{i + 1}</span>
                  <textarea
                    className="today-input"
                    rows={2}
                    maxLength={90}
                    value={o}
                    aria-label={`Opening ${i + 1}`}
                    onChange={(e) => set({ openings: openings.map((x, j) => (j === i ? e.target.value : x)) })}
                  />
                </div>
                {details[o] ? (
                  <details className="opening-why">
                    <summary>
                      {details[o].type_name ? details[o].type_name[0].toUpperCase() + details[o].type_name!.slice(1) : 'Why this one'} · why this one
                    </summary>
                    {details[o].why && <p className="finding-text">{details[o].why}</p>}
                    <Evidence reasons={details[o].evidence} />
                  </details>
                ) : (
                  o.trim() && <span className="opening-own">Your own words</span>
                )}
                <div className="today-opening-actions">
                  <button type="button" className="link-quiet" onClick={() => setOpen(open === i ? null : i)}>
                    {open === i ? 'Close' : 'Reword with AI'}
                  </button>
                  <button type="button" className="link-quiet" onClick={() => setRejecting(rejecting === i ? null : i)}>
                    {rejecting === i ? 'Keep it' : 'Doesn’t fit'}
                  </button>
                  {openings.length > 2 && (
                    <button type="button" className="link-quiet" onClick={() => set({ openings: openings.filter((_, j) => j !== i) })}>
                      Remove
                    </button>
                  )}
                </div>
                {rejecting === i && (
                  <div className="today-options">
                    <TurnDown
                      label="Replace it"
                      busyLabel="Writing another…"
                      onSend={(reason) =>
                        api<{ opening: OpeningDetail }>('/me/today/openings/replace', { body: { line: o, reason, current: openings } }).then((r) => {
                          setDetails((x) => ({ ...x, [r.opening.line]: r.opening }))
                          set({ openings: openings.map((x, j) => (j === i ? r.opening.line : x)) })
                          setRejecting(null)
                        })
                      }
                    />
                  </div>
                )}
                {open === i && <Options kind="hook" current={o} about={t.headline} onPick={(s) => set({ openings: openings.map((x, j) => (j === i ? s.slice(0, 90) : x)) })} />}
              </div>
            ))}
          </div>
          {openings.length < 6 && (
            <button type="button" className="btn-pill-sm" style={{ marginTop: 12, alignSelf: 'flex-start' }} onClick={() => set({ openings: [...openings, ''] })}>
              Add another opening
            </button>
          )}
        </section>
      )}

      {step === 2 && (
        <section className="scard">
          <span className="card-label">3. How the words look</span>
          {t.style_why && <p className="screen-sub" style={{ marginTop: 0 }}>{t.style_why}</p>}
          <div className="style-grid">
            {(['classic', 'label', 'shade'] as const).map((s) => (
              <button key={s} type="button" className={`style-pick ${d.style === s ? 'is-on' : ''}`} onClick={() => set({ style: s })}>
                <ClipPreview clip={clip} text={cleanOpenings[0]} style={s} size="sm" />
                <span className="reel-tile-line">{STYLE_NAMES[s]}</span>
                {s === t.style && <span className="reel-tile-tag">Suggested</span>}
              </button>
            ))}
          </div>
          <p className="card-sub">Every version uses the same look, so the words are the only thing that changes.</p>
        </section>
      )}

      {step === 3 && (
        <section className="scard">
          <span className="card-label">4. Your caption</span>
          <p className="screen-sub" style={{ marginTop: 0 }}>
            Written in your voice from your strongest captions. It goes on every version.
          </p>
          {left.length > 0 && (
            <div className="today-gaps">
              <strong>Fill in {left.length === 1 ? 'the gap' : `the ${left.length} gaps`} in square brackets.</strong> We leave these for you rather than make up details about your life: {left.join(', ')}
            </div>
          )}
          <textarea className="today-input today-caption-input" rows={9} maxLength={2200} value={caption} aria-label="Caption" onChange={(e) => set({ caption: e.target.value })} />
          <Options kind="caption" current={caption} about={t.headline} onPick={(s) => set({ caption: s })} />
        </section>
      )}

      {step === 4 && (
        <section className="scard card-highlight">
          <span className="card-label">5. Make {cleanOpenings.length} trial reels</span>
          <div className="reel-strip">
            {cleanOpenings.map((o, i) => (
              <div key={i} className="reel-tile">
                <ClipPreview clip={clip} text={o} style={d.style} size="sm" />
                <span className="reel-tile-meta">Version {i + 1}</span>
              </div>
            ))}
          </div>
          <p className="today-caption-preview">{caption}</p>
          <p className="card-sub">Next you’ll watch each version, tweak anything, then schedule them as trial reels. They go to people who don’t follow you yet, and we tell you which opening won.</p>
        </section>
      )}

      {error && <p className="today-error">{error}</p>}
      {step < 4 ? (
        <button type="button" className="btn-pill-dark is-wide" disabled={!canNext} onClick={() => setStep(step + 1)}>
          <span>{step === 3 && left.length > 0 ? 'Fill in the gaps to carry on' : `Next: ${STEPS[step + 1]}`}</span>
          {ARROW}
        </button>
      ) : (
        <button type="button" className="btn-pill-dark is-wide" disabled={busy} onClick={start}>
          <span>{busy ? 'Building your versions. About 30 seconds…' : `Make ${cleanOpenings.length} trial versions`}</span>
          {ARROW}
        </button>
      )}
    </FlowShell>
  )
}

export function FlowShell({ title, back = '/', onBack, kicker = 'Try this today', children }: { title: ReactNode; back?: string; onBack?: () => void; kicker?: string; children: ReactNode }) {
  const arrow = (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <line x1="19" y1="12" x2="5" y2="12" />
      <polyline points="12 19 5 12 12 5" />
    </svg>
  )
  return (
    <main className="jshell is-flow">
      <header className="top-bar">
        {onBack ? (
          <button type="button" className="brand-mark top-back" onClick={onBack}>
            {arrow}
            Back
          </button>
        ) : (
          <Link to={back} className="brand-mark top-back" aria-label="Back">
            {arrow}
            Home
          </Link>
        )}
      </header>
      <div className="screen-header">
        <span className="today-kicker">{kicker}</span>
        <h1 className="screen-title">{title}</h1>
      </div>
      {children}
    </main>
  )
}

// ---------- menu ----------

const TABS: { to: string; label: string; icon: ReactNode }[] = [
  { to: '/', label: 'Today', icon: <path d="M12 2v3M12 19v3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M2 12h3M19 12h3M4.9 19.1 7 17M17 7l2.1-2.1M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z" /> },
  { to: '/ideas', label: 'Ideas', icon: <path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5M9 18h6M10 22h4" /> },
  { to: '/insights', label: 'Insights', icon: <path d="M3 3v18h18M7 15l4-4 3 3 5-6" /> },
  { to: '/numbers', label: 'Numbers', icon: <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" /> },
  { to: '/settings', label: 'Settings', icon: <path d="M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z" /> },
]

// A menu along the bottom on the main screens, so exploring never means scrolling through everything.
export function TabBar() {
  const { pathname } = useLocation()
  if (!TABS.some((t) => t.to === pathname) && pathname !== '/reels') return null
  return (
    <nav className="tab-bar" aria-label="Main">
      {TABS.map((t) => (
        <NavLink key={t.to} to={t.to} end className={({ isActive }) => `tab ${isActive || (t.to === '/insights' && pathname === '/reels') ? 'is-on' : ''}`}>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
            {t.icon}
          </svg>
          <span>{t.label}</span>
        </NavLink>
      ))}
    </nav>
  )
}

// Everything to explore, as places rather than a long scroll.
export function ExploreGrid() {
  const items = [
    { to: '/insights', title: 'Insights', body: 'What’s working, your comments, your audiences, and the evidence for each.' },
    { to: '/numbers', title: 'Numbers', body: 'Followers, reach and every reel’s results.' },
    { to: '/reels', title: 'Your reels', body: 'Every reel, with how it did against your usual.' },
    { to: '/ideas', title: 'Ideas', body: 'Everything you’re planning, filming and testing.' },
    { to: '/schedule', title: 'Schedule a reel', body: 'Line up an ordinary reel at your best time.' },
  ]
  return (
    <section aria-label="Explore">
      <h2 className="explore-title">Explore</h2>
      <div className="explore-grid">
        {items.map((i) => (
          <Link key={i.to} to={i.to} className="explore-tile">
            <span className="explore-tile-title">{i.title}</span>
            <span className="explore-tile-body">{i.body}</span>
          </Link>
        ))}
      </div>
    </section>
  )
}
