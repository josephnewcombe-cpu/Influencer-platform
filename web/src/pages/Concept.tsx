import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, type Brief, type Concept, type Series, type StageInfo } from '../api'
import { CALL_LABEL, dayDate, ErrorText, Shell, StatusPill, useLoad } from '../shared'

type ConceptDetail = Concept &
  StageInfo & {
    series_name: string
    archived: boolean
    can_move: boolean
    can_delete: boolean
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

/** Rename, move, duplicate, archive or delete an idea. Moving and deleting stop once it has been tested. */
function IdeaOptions({ c, onChanged }: { c: ConceptDetail; onChanged: () => void }) {
  const nav = useNavigate()
  const series = useLoad(() => api<Series[]>('/series'))
  const [name, setName] = useState(c.idea)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const others = series.data?.filter((s) => s.id !== c.series_id && s.status !== 'wrapped') ?? []
  const run = (p: Promise<unknown>, then: () => void = onChanged) => p.then(then, (e) => setError(e.message))
  return (
    <details className="fold">
      <summary>Idea options</summary>
      <div className="card mt-3 flex flex-col gap-4">
        <div>
          <label className="label" htmlFor="rename-idea">
            Name
          </label>
          <div className="flex gap-2">
            <input id="rename-idea" className="input" value={name} onChange={(e) => setName(e.target.value)} />
            <button
              type="button"
              className="btn-ghost"
              disabled={name.trim().length < 2 || name.trim() === c.idea}
              onClick={() => run(api(`/concepts/${c.id}`, { method: 'PATCH', body: { idea: name } }))}
            >
              Rename
            </button>
          </div>
        </div>
        {others.length > 0 && (
          <div>
            <label className="label" htmlFor="move-idea">
              Move to another series
            </label>
            {c.can_move ? (
              <select
                id="move-idea"
                className="input"
                value=""
                onChange={(e) => e.target.value && run(api(`/concepts/${c.id}`, { method: 'PATCH', body: { series_id: e.target.value } }))}
              >
                <option value="">Choose a series</option>
                {others.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            ) : (
              <p className="hint">
                This idea has been tested, so its results stay in {c.series_name}. Duplicate it to try it in another series.
              </p>
            )}
          </div>
        )}
        <div className="audience-actions">
          <button
            type="button"
            className="btn-ghost"
            onClick={() =>
              api<Concept>(`/concepts/${c.id}/duplicate`, { method: 'POST' }).then(
                (copy) => nav(`/concepts/${copy.id}`),
                (e) => setError(e.message),
              )
            }
          >
            Duplicate
          </button>
          {c.archived ? (
            <button type="button" className="btn-ghost" onClick={() => run(api(`/concepts/${c.id}/restore`, { method: 'POST' }))}>
              Restore
            </button>
          ) : (
            <button type="button" className="btn-ghost" onClick={() => run(api(`/concepts/${c.id}/archive`, { method: 'POST' }))}>
              Archive
            </button>
          )}
        </div>
        {c.can_delete ? (
          <button
            type="button"
            className={confirmDelete ? 'btn btn-danger btn-wide' : 'link-quiet self-start'}
            onClick={() =>
              confirmDelete
                ? run(api(`/concepts/${c.id}`, { method: 'DELETE' }), () => nav(`/series/${c.series_id}`))
                : setConfirmDelete(true)
            }
          >
            {confirmDelete ? 'Yes, delete this idea' : 'Delete idea'}
          </button>
        ) : (
          <p className="hint">Tested ideas can be archived but not deleted, so what they taught stays in your learnings.</p>
        )}
        <ErrorText error={error} />
      </div>
    </details>
  )
}

export function ConceptPage() {
  const { id } = useParams()
  const nav = useNavigate()
  const { data, error, reload } = useLoad(() => api<ConceptDetail>(`/concepts/${id}`), [id])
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
    <Shell title={data?.idea ?? ' '} kicker={data ? `Idea in ${data.series_name}` : 'Idea'} back={data ? `/series/${data.series_id}` : '/'}>
      <ErrorText error={error} />
      {data && (
        <div className="flex items-center gap-3">
          <StatusPill stage={data} />
          {data.archived && <span className="pill-queued">Archived</span>}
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

      {data && <IdeaOptions key={`${data.idea}-${data.series_id}-${data.archived}`} c={data} onChanged={reload} />}
    </Shell>
  )
}
