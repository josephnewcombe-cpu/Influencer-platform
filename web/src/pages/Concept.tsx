import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, type Brief, type Concept, type StageInfo } from '../api'
import { CALL_LABEL, dayDate, ErrorText, Shell, StatusPill, useLoad } from '../shared'

type ConceptDetail = Concept &
  StageInfo & {
    briefs: { id: string; format: string; tested: boolean; filled: number; total: number; can_build: boolean }[]
    tests: { id: string; brief_id: string; round_number: number; status: string; call: string | null; results_due: string | null }[]
  }

const ROUND_STATUS: Record<string, string> = {
  building: 'Approve the versions',
  scheduled: 'Scheduled',
  live: 'Live',
  paused: 'Needs you · paused',
  read: 'Verdict being checked',
}

export function ConceptPage() {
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
  const open = data?.briefs.filter((b) => !b.tested) ?? []
  const won = data?.status === 'won'
  return (
    <Shell title={data?.idea ?? ' '} kicker="Idea" back="/">
      <ErrorText error={error} />
      {data && (
        <div>
          <StatusPill stage={data} />
        </div>
      )}

      {[...(data?.tests ?? [])].reverse().map((t) => (
        <Link key={t.id} to={`/tests/${t.id}`} className="concept-card">
          <span className="concept-name">Round {t.round_number}</span>
          <span className="pill-queued">
            {t.call
              ? CALL_LABEL[t.call]
              : t.results_due && (t.status === 'live' || t.status === 'scheduled')
                ? `${ROUND_STATUS[t.status]} · verdict ${dayDate(t.results_due)}`
                : (ROUND_STATUS[t.status] ?? t.status)}
          </span>
        </Link>
      ))}

      {open.map((b) => (
        <Link key={b.id} to={`/briefs/${b.id}`} className="concept-card">
          <span className="concept-name">{b.format === 'light' ? 'Quick test shot list' : 'Full shoot shot list'}</span>
          <span className="pill-needs">{b.can_build ? 'Ready to build' : `${b.filled} of ${b.total} clips`}</span>
        </Link>
      ))}

      {!open.length && (
        <div className="card flex flex-col gap-3">
          <p className="font-bold">{won ? 'Build on your winner' : data?.tests.length ? 'Film the next round' : 'Choose how to film it'}</p>
          {won && <p className="hint">The next shot list keeps what won and changes one thing at a time.</p>}
          <button className="option-card" disabled={busy} onClick={() => newBrief('light')}>
            <span className="option-title">Quick test</span>
            <span className="option-meta">About 2 minutes to film</span>
            <span className="option-body">One 5 to 10 second clip. We put a different hook on each version.</span>
          </button>
          <button className="option-card" disabled={busy} onClick={() => newBrief('full')}>
            <span className="option-title">Full shoot</span>
            <span className="option-meta">10 to 15 minutes to film</span>
            <span className="option-body">Three openings, the main part, two endings. Tests more at once, so you learn faster.</span>
          </button>
          {busy && <p className="hint">Writing your shot list…</p>}
          <ErrorText error={briefError} />
        </div>
      )}
    </Shell>
  )
}
