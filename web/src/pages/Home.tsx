import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import {
  api,
  type Alert,
  type Brief,
  type Concept,
  type Hypothesis,
  type Me,
  type NextStep,
  type PlaybookItem,
  type Series,
  type VerdictT,
} from '../api'
import { dayDate, dayTime, ErrorText, StatusPill, useLoad, VerdictPanel } from '../shared'
import { seriesMeta } from '../series'

type Audit =
  | { status: 'waiting'; message: string }
  | {
      status: 'ready'
      lead_metric: string
      reels_read: number
      typical: number
      stand_outs: { post_id: string; caption: string | null; value: number; permalink: string | null }[]
    }

const VERB: Record<string, string> = { shares_per_reach: 'shared', saves_per_reach: 'saved', watch_share: 'watched through' }
const per100 = (v: number) => `${(v * 100).toFixed(1).replace(/\.0$/, '')} in every 100 viewers`

/** One line about where the creator is, in their terms rather than the engine's. */
function stageLine(series: Series[] | null, concepts: Concept[] | null): string {
  if (!concepts || !series) return ' '
  if (!concepts.length) return "Let's find your audience"
  const testing = concepts.filter((c) => ['to_approve', 'scheduled', 'live', 'paused', 'checking'].includes(c.stage ?? '')).length
  if (series.some((s) => s.mode === 'stretch')) return 'Building on a winner'
  if (testing) return `Testing ${testing} idea${testing > 1 ? 's' : ''}`
  return 'Looking for your winner'
}

// ---------- the next step ----------

function NextStepCard({ step, onStart }: { step: NextStep; onStart: () => void }) {
  const nav = useNavigate()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const idea = step.concept_idea ? `‘${step.concept_idea}’` : ''

  if (step.kind === 'verdict' && step.verdict) return <VerdictPanel v={step.verdict} compact kicker={`Your verdict on ${idea} is in`} />

  const newBrief = async () => {
    setBusy(true)
    try {
      const b = await api<Brief>(`/concepts/${step.concept_id}/briefs`, { body: { format: 'light' } })
      nav(`/briefs/${b.id}`)
    } catch (e) {
      setError((e as Error).message)
      setBusy(false)
    }
  }

  let title = ''
  let body = ''
  let action: { label: string; to?: string; run?: () => void } | null = null
  switch (step.kind) {
    case 'paused':
      title = step.pause?.title ?? 'A test is paused'
      body = `${idea} is on hold until you choose what to do.`
      action = { label: 'Choose what to do', to: `/tests/${step.test_id}` }
      break
    case 'approve':
      title = `${step.to_approve} versions are ready to check`
      body = `Watch each version of ${idea}, change the words if you like, then approve. About two minutes.`
      action = { label: 'Review them', to: `/tests/${step.test_id}` }
      break
    case 'build':
      title = 'Your clips are in'
      body = `Turn your clips for ${idea} into versions to test.`
      action = { label: 'Build the versions', to: `/briefs/${step.brief_id}` }
      break
    case 'film':
      title = `Film ${idea}`
      body =
        step.total && step.total > 1
          ? `${step.filled} of ${step.total} clips done. Open the shot list to carry on.`
          : 'One short clip, about two minutes. The shot list says what to film.'
      action = { label: 'Open the shot list', to: `/briefs/${step.brief_id}` }
      break
    case 'brief':
      title = `Ready to film ${idea}?`
      body = "We'll tell you exactly what to film. A quick test is one 5 to 10 second clip."
      action = { label: 'Get my shot list', run: newBrief }
      break
    case 'waiting': {
      const t = step.timeline
      const upcoming = t?.posts.filter((p) => p.status === 'scheduled') ?? []
      title = step.results_due ? `Your verdict arrives ${dayDate(step.results_due)}` : 'Your test is running'
      body = upcoming.length
        ? `${idea} goes out ${dayTime(upcoming[0].at)}${upcoming.length > 1 ? `, then ${upcoming.length - 1} more` : ''}. Nothing to do until then.`
        : `${idea} is out. Instagram needs three days to show who it reached, then we check the result.`
      if ((step.waiting_count ?? 1) > 1)
        body += ` ${step.waiting_count! - 1} other test${step.waiting_count! > 2 ? 's are' : ' is'} running too.`
      action = { label: 'See the schedule', to: `/tests/${step.test_id}` }
      break
    }
    default:
      title = step.first ? 'Film your first test' : 'Ready for the next idea?'
      body = 'Type an idea below, or test one of your audiences. A quick test is one 5 to 10 second clip.'
      action = { label: 'Start with an idea', run: onStart }
  }

  return (
    <section className="next-card" aria-label="Your next step">
      <span className="next-kicker">Next step</span>
      <h2 className="next-title">{title}</h2>
      <p className="next-body">{body}</p>
      {action &&
        (action.to ? (
          <Link to={action.to} className="btn btn-wide">
            {action.label}
          </Link>
        ) : (
          <button type="button" className="btn btn-wide" disabled={busy} onClick={action.run}>
            {busy ? 'Writing your shot list…' : action.label}
          </button>
        ))}
      <ErrorText error={error} />
    </section>
  )
}

// ---------- home ----------

export function Home({ me }: { me: Me }) {
  const nav = useNavigate()
  const loc = useLocation()
  const next = useLoad(() => api<NextStep>('/me/next-step'))
  const audit = useLoad(() => api<Audit>('/me/audit'))
  const concepts = useLoad(() => api<Concept[]>('/concepts'))
  const series = useLoad(() => api<Series[]>('/series'))
  const alerts = useLoad(() => api<Alert[]>('/me/alerts'))
  const verdicts = useLoad(() => api<VerdictT[]>('/me/verdicts'))
  const audiences = useLoad(() => api<Hypothesis[]>('/me/hypotheses'))
  const playbook = useLoad(() => api<PlaybookItem[]>('/me/playbook'))
  const [idea, setIdea] = useState('')
  const [forAudience, setForAudience] = useState<Hypothesis | null>(null)
  const [intoSeries, setIntoSeries] = useState<string>('')
  const [reading, setReading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const ideaRef = useRef<HTMLInputElement>(null)

  const focusIdea = () => {
    ideaRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    setTimeout(() => ideaRef.current?.focus(), 300)
  }
  useEffect(() => {
    if (new URLSearchParams(loc.search).get('new')) focusIdea()
  }, [loc.search])

  useEffect(() => {
    if (audit.data?.status !== 'waiting') return
    const t = setTimeout(audit.reload, 5000)
    return () => clearTimeout(t)
  }, [audit])

  const addConcept = () =>
    api<Concept>('/concepts', { body: { idea: idea.trim(), hypothesis_id: forAudience?.id, series_id: targetSeries } }).then(
      (c) => nav(`/concepts/${c.id}`),
      (e) => setError(e.message),
    )

  const name = me.display_name || 'there'
  const allSeries = series.data ?? []
  const openSeries = allSeries.filter((s) => s.status === 'active')
  // New ideas go to the chosen series, or the newest active one (the server's default too).
  const targetSeries = intoSeries || openSeries.at(-1)?.id || undefined
  const manySeries = allSeries.length > 1
  const ready = audit.data?.status === 'ready' ? audit.data : null
  const verb = ready ? (VERB[ready.lead_metric] ?? 'shared') : 'shared'
  const top = ready?.stand_outs[0]
  const lift = ready && top && ready.typical > 0 ? top.value / ready.typical : null
  const liveAudiences = audiences.data?.filter((h) => h.status !== 'dropped')
  const shownVerdict = next.data?.kind === 'verdict' ? next.data.verdict?.id : null
  const earlier = verdicts.data?.filter((v) => v.id !== shownVerdict) ?? []
  const pausedTest = next.data?.kind === 'paused' ? next.data.test_id : null
  const otherAlerts = alerts.data?.filter((a) => a.context.test_id !== pausedTest) ?? []
  const fewFollowers =
    me.instagram?.followers_count != null && me.instagram.followers_count < me.trial_min_followers && me.instagram.trial_eligible !== 'yes'

  return (
    <main className="app">
      <header className="topbar">
        <Link to="/" className="brand" aria-label="Home">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-wordmark">Creator testing</span>
        </Link>
        <Link to="/settings" className="creator-chip" aria-label="Your account and settings">
          <span className="creator-avatar" aria-hidden="true">
            {(me.display_name || '?').charAt(0).toUpperCase()}
          </span>
          <span className="creator-meta">
            <span className="creator-name">{me.display_name || 'You'}</span>
            {me.instagram && <span className="creator-handle">@{me.instagram.username}</span>}
          </span>
        </Link>
      </header>

      <section className="stage-head">
        <span className="stage-kicker">Hi {name}</span>
        <h1 className="stage-title">{stageLine(series.data, concepts.data)}</h1>
      </section>

      {next.data && <NextStepCard step={next.data} onStart={focusIdea} />}

      {fewFollowers && (
        <div className="note-card">
          <p>
            Instagram only allows trial reels from {me.trial_min_followers} followers, and you have {me.instagram!.followers_count}. Until
            then, your tests can post as normal reels, which your followers will see.
          </p>
        </div>
      )}

      {otherAlerts.map((a) => (
        <div key={a.id} className="note-card">
          {a.concept_idea && <span className="stage-kicker">{a.concept_idea}</span>}
          <p>{a.message}</p>
          <div className="audience-actions">
            {a.context.test_id && (
              <Link to={`/tests/${a.context.test_id}`} className="btn">
                Open the test
              </Link>
            )}
            <button className="btn-ghost" onClick={() => api(`/alerts/${a.id}/resolve`, { method: 'POST' }).then(alerts.reload)}>
              Dismiss
            </button>
          </div>
        </div>
      ))}

      {allSeries.map((sr) => {
        const ideas = concepts.data?.filter((c) => c.series_id === sr.id) ?? []
        return (
          <section key={sr.id} className="section" aria-labelledby={`series-${sr.id}`}>
            <div className="section-head">
              <h2 id={`series-${sr.id}`} className="section-title">
                <Link to={`/series/${sr.id}`}>{sr.name}</Link>
              </h2>
              <Link to={`/series/${sr.id}`} className="section-meta">
                {seriesMeta(sr)}
              </Link>
            </div>
            {ideas.length > 0 ? (
              <div className="concepts-list">
                {ideas.map((c) => (
                  <Link key={c.id} to={`/concepts/${c.id}`} className="concept-card">
                    <span className="concept-name">{c.idea}</span>
                    <StatusPill stage={c} />
                  </Link>
                ))}
              </div>
            ) : (
              <p className="audience-source">No ideas yet. Add one below.</p>
            )}
          </section>
        )
      })}

      <section className="section" aria-labelledby="ideas-heading">
        <div className="section-head">
          <h2 id="ideas-heading" className="section-title">
            {allSeries.length ? 'Add an idea' : 'Your ideas'}
          </h2>
          <Link to="/series/new" className="link-quiet">
            New series
          </Link>
        </div>
        <form
          id="new-idea"
          className="concept-form"
          onSubmit={(e) => {
            e.preventDefault()
            if (idea.trim().length >= 2) addConcept()
          }}
        >
          <label className="label" htmlFor="concept-input">
            {forAudience ? `A video idea for ${forAudience.label}` : 'A new video idea to test'}
          </label>
          <input
            id="concept-input"
            ref={ideaRef}
            className="input"
            type="text"
            placeholder="e.g. what I wish I knew before my first 5k"
            autoComplete="off"
            value={idea}
            onChange={(e) => setIdea(e.target.value)}
          />
          {manySeries && openSeries.length > 0 && (
            <>
              <label className="label" htmlFor="idea-series">
                In series
              </label>
              <select id="idea-series" className="input" value={targetSeries} onChange={(e) => setIntoSeries(e.target.value)}>
                {openSeries.map((sr) => (
                  <option key={sr.id} value={sr.id}>
                    {sr.name}
                  </option>
                ))}
              </select>
            </>
          )}
          <div className="concept-form-actions">
            {forAudience && (
              <button type="button" className="btn-ghost" onClick={() => setForAudience(null)}>
                Not for an audience
              </button>
            )}
            <button type="submit" className="btn" disabled={idea.trim().length < 2}>
              Add idea
            </button>
          </div>
          <ErrorText error={error} />
        </form>
      </section>

      {earlier.length > 0 && (
        <details className="fold">
          <summary>Earlier results ({earlier.length})</summary>
          <div className="flex flex-col gap-3 pt-3">
            {earlier.map((v) => (
              <VerdictPanel key={v.id} v={v} compact />
            ))}
          </div>
        </details>
      )}

      <section className="section" aria-labelledby="audit-heading">
        <div className="section-head">
          <h2 id="audit-heading" className="section-title">
            Your free audit
          </h2>
          {ready && <span className="section-meta">{ready.reels_read} reels read</span>}
        </div>
        <div className="audit-panel">
          {!audit.data && <p className="audit-unit">Loading…</p>}
          {audit.data?.status === 'waiting' && <p className="audit-unit">{audit.data.message}</p>}
          {ready && (
            <>
              <p className="audit-takeaway">
                {top && lift && lift >= 1.3
                  ? `Your best reels were ${verb} ${lift.toFixed(1).replace(/\.0$/, '')} times as often as usual. Make more like them.`
                  : 'Nothing stands clearly above your usual results yet, which is exactly what testing is for.'}
              </p>
              <p className="audit-unit">
                Usually {verb} by {per100(ready.typical)}.
              </p>
              {ready.stand_outs.length > 0 && (
                <div className="reels-list" aria-label="Your best reels">
                  {ready.stand_outs.map((s) => (
                    <div key={s.post_id} className="reel-row flex-col !items-start">
                      <span className="flex min-w-0 flex-col gap-1">
                        {s.permalink ? (
                          <a className="reel-title underline" href={s.permalink} target="_blank" rel="noreferrer">
                            {s.caption ? s.caption.slice(0, 80) : 'Open this reel'}
                          </a>
                        ) : (
                          <span className="reel-title">{s.caption ? s.caption.slice(0, 80) : 'Untitled reel'}</span>
                        )}
                        <span className="reel-score">{`${verb[0].toUpperCase()}${verb.slice(1)} by ${per100(s.value)}`}</span>
                      </span>
                      <button
                        type="button"
                        className="link-quiet"
                        onClick={() => {
                          setIdea(`More like: ${(s.caption ?? 'my best reel').slice(0, 60)}`)
                          focusIdea()
                        }}
                      >
                        More like this
                      </button>
                    </div>
                  ))}
                </div>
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
            className="link-quiet"
            disabled={reading}
            onClick={() => {
              setReading(true)
              api('/me/hypotheses/refresh', { method: 'POST' })
                .then(audiences.reload, () => {})
                .finally(() => setReading(false))
            }}
          >
            {reading ? 'Reading comments…' : 'Check comments again'}
          </button>
        </div>
        {liveAudiences?.length === 0 && <p className="audience-source">No audiences yet.</p>}
        <div className="audience-list">
          {liveAudiences?.map((h) => (
            <article key={h.id} className="audience-card">
              <p className="audience-desc">{h.label}</p>
              <p className="audience-source">
                {h.status === 'confirmed'
                  ? 'Confirmed by a winning test'
                  : h.source === 'comments'
                    ? 'Spotted in your comments'
                    : 'Your guess'}
                {h.comment_posts >= 2 && ` · ${h.comment_count} comments on ${h.comment_posts} reels`}
                {h.tests_won > 0 && ` · won ${h.tests_won} test${h.tests_won > 1 ? 's' : ''}`}
                {h.tests_flat > 0 && ` · ${h.tests_flat} flat test${h.tests_flat > 1 ? 's' : ''}`}
              </p>
              <div className="audience-actions">
                <button
                  type="button"
                  className="btn-ghost"
                  onClick={() => {
                    setForAudience(h)
                    focusIdea()
                  }}
                >
                  Make a video for them
                </button>
                <button
                  type="button"
                  className="link-quiet"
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
              What you've learned
            </h2>
          </div>
          {playbook.data.map((p) => (
            <div key={p.id} className="playbook-card">
              {manySeries && p.series_name && <span className="stage-kicker">{p.series_name}</span>}
              <span className={`playbook-tag ${p.outcome === 'works' ? '' : 'is-muted'}`}>
                {p.outcome === 'works'
                  ? 'Works'
                  : p.outcome === 'spent'
                    ? 'Used up'
                    : p.outcome === 'avoid'
                      ? "Didn't work"
                      : 'No difference'}
              </span>
              <p className="playbook-copy">{p.finding}</p>
            </div>
          ))}
        </section>
      )}
    </main>
  )
}
