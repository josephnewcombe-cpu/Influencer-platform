import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, type Brief, type StageInfo, type TestT, type VerdictT } from './api'

// ---------- layout and loading ----------

export function Shell({ title, kicker, back, children }: { title: string; kicker?: string; back?: string; children: ReactNode }) {
  return (
    <div className="app">
      <header className="page-head">
        {back && (
          <Link to={back} className="back-link" aria-label="Back">
            ‹ Back
          </Link>
        )}
        {kicker && <span className="stage-kicker">{kicker}</span>}
        <h1 className="page-title">{title}</h1>
      </header>
      <div className="flex flex-col gap-4">{children}</div>
    </div>
  )
}

export function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const reload = useCallback(() => {
    fn().then(
      (d) => {
        setData(d)
        setError(null)
      },
      (e) => setError(e.message),
    )
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  useEffect(reload, [reload])
  return { data, error, reload }
}

export function ErrorText({ error }: { error: string | null }) {
  return error ? (
    <p className="error-text" role="alert">
      {error}
    </p>
  ) : null
}

export function Steps({ step, of }: { step: number; of: number }) {
  return (
    <div className="steps" aria-label={`Step ${step} of ${of}`}>
      <span>
        Step {step} of {of}
      </span>
      <span className="steps-bar" aria-hidden="true">
        {Array.from({ length: of }, (_, i) => (
          <i key={i} className={i < step ? 'is-done' : ''} />
        ))}
      </span>
    </div>
  )
}

// ---------- dates, in the creator's own time zone ----------

export const dayTime = (iso: string) => new Date(iso).toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' })

export const dayDate = (iso: string) => new Date(iso).toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' })

// ---------- plain-language status ----------

export const CALL_LABEL: Record<string, string> = { winner: 'Winner', keep_testing: 'Keep testing', pivot: 'Try a new idea' }

/** One short status for an idea, and whether it needs the creator. */
export function stageLabel(s: Partial<StageInfo>): { text: string; tone: 'win' | 'needs' | 'plain' } {
  switch (s.stage) {
    case 'no_brief':
      return { text: 'Not filmed yet', tone: 'needs' }
    case 'to_film':
      return { text: s.total ? `Filming · ${s.filled} of ${s.total} clips` : 'Not filmed yet', tone: 'needs' }
    case 'ready_to_build':
      return { text: 'Clips in · build versions', tone: 'needs' }
    case 'to_approve':
      return { text: `Approve ${s.to_approve ?? ''} versions`.replace('  ', ' '), tone: 'needs' }
    case 'paused':
      return { text: 'Needs you · paused', tone: 'needs' }
    case 'scheduled':
      return { text: s.results_due ? `Scheduled · verdict ${dayDate(s.results_due)}` : 'Scheduled', tone: 'plain' }
    case 'live':
      return { text: s.results_due ? `Live · verdict ${dayDate(s.results_due)}` : 'Live', tone: 'plain' }
    case 'checking':
      return { text: 'Verdict being checked', tone: 'plain' }
    case 'verdict':
      return { text: s.call === 'pivot' ? 'Verdict · try a new idea' : 'Verdict · keep testing', tone: 'needs' }
    case 'won':
      return { text: 'Won', tone: 'win' }
    case 'retired':
      return { text: 'Retired', tone: 'plain' }
    default:
      return { text: 'Not filmed yet', tone: 'needs' }
  }
}

export function StatusPill({ stage }: { stage: Partial<StageInfo> }) {
  const { text, tone } = stageLabel(stage)
  return <span className={tone === 'win' ? 'pill-won' : tone === 'needs' ? 'pill-needs' : 'pill-queued'}>{text}</span>
}

// ---------- verdicts ----------

const CONFIDENCE_LABEL: Record<string, string> = { low: 'Early read', medium: 'Solid result', high: 'Strong result' }

/** Runs the one thing a verdict says to do next. */
export function VerdictActionButton({ v, ghost = false }: { v: VerdictT; ghost?: boolean }) {
  const nav = useNavigate()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const run = async () => {
    setBusy(true)
    setError(null)
    try {
      if (v.action.kind === 'new_concept') return nav('/?new=1#new-idea')
      if (v.action.kind === 'rerun' && v.brief_id) {
        const t = await api<TestT>(`/briefs/${v.brief_id}/tests`, { method: 'POST' })
        return nav(`/tests/${t.id}`)
      }
      const b = await api<Brief>(`/concepts/${v.concept_id}/briefs`, { body: { format: 'light' } })
      nav(`/briefs/${b.id}`)
    } catch (e) {
      setError((e as Error).message)
      setBusy(false)
    }
  }
  return (
    <div className="flex flex-col gap-2">
      <button type="button" className={ghost ? 'btn-ghost' : 'btn btn-wide'} disabled={busy} onClick={run}>
        {busy ? 'One moment…' : v.action.label}
      </button>
      <ErrorText error={error} />
    </div>
  )
}

export function VerdictPanel({ v, compact = false, kicker }: { v: VerdictT; compact?: boolean; kicker?: string }) {
  const [open, setOpen] = useState(!compact)
  return (
    <article className="verdict-panel" aria-label={`Verdict on ${v.concept_idea}`}>
      <div className="flex flex-col gap-1">
        <span className="stage-kicker">{kicker ?? `${v.concept_idea} · round ${v.round_number}`}</span>
        <h2 className="verdict-headline">{v.headline}</h2>
      </div>
      <div className="verdict-badges">
        <span className={v.call === 'winner' ? 'pill-winner' : 'pill-queued'}>{CALL_LABEL[v.call] ?? v.call}</span>
        {v.call === 'winner' && (
          <span className={`chip-confidence ${v.confidence === 'low' ? '' : 'is-strong'}`}>{CONFIDENCE_LABEL[v.confidence]}</span>
        )}
      </div>
      <div className="verdict-card">
        <p className="verdict-copy">{v.body}</p>
      </div>
      {v.variants.length > 0 &&
        (open ? (
          <ol className="rank-list" aria-label="How each version did">
            {v.variants.map((r, i) => (
              <li key={r.variant_id} className="rank-row">
                <span className="rank-n">{i + 1}</span>
                <span className="rank-body">
                  <span className="rank-hook">“{r.hook}”</span>
                  <span className="rank-result">{r.too_few_viewers ? 'Too few viewers to read' : (r.result ?? 'No reading yet')}</span>
                </span>
                {r.winner && <span className="pill-winner pill-sm">Winner</span>}
                {!r.winner && v.lean === r.hook && <span className="pill-queued">Ahead</span>}
              </li>
            ))}
          </ol>
        ) : (
          <button type="button" className="link-quiet self-start" onClick={() => setOpen(true)}>
            See how each version did
          </button>
        ))}
      <VerdictActionButton v={v} />
    </article>
  )
}
