import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, type Concept, type Goal, type Hypothesis, type Me, type Series, type SeriesDetail } from '../api'
import { ErrorText, Shell, StatusPill, useLoad } from '../shared'
import { GOALS, seriesMeta } from '../series'

const TESTING = ['to_approve', 'scheduled', 'live', 'paused', 'checking']
const FINISHED = ['won', 'retired']
const OUTCOME: Record<string, string> = { works: 'Works', spent: 'Used up', avoid: "Didn't work" }

export function GoalPicker({ goal, onChange }: { goal: Goal; onChange: (g: Goal) => void }) {
  return (
    <div>
      <span className="label">What is this series for?</span>
      <div className="segmented" role="radiogroup">
        {(Object.keys(GOALS) as Goal[]).map((g) => (
          <button
            key={g}
            type="button"
            role="radio"
            aria-checked={goal === g}
            onClick={() => onChange(g)}
            className={goal === g ? 'is-on' : ''}
          >
            {GOALS[g].label}
          </button>
        ))}
      </div>
      <p className="hint">{GOALS[goal].note}</p>
    </div>
  )
}

/** Pick the audience a series is aimed at: one you have, every one you have, or someone new. */
function AudiencePicker({
  audiences,
  value,
  onChange,
  allowNew,
  fresh,
  onFresh,
}: {
  audiences: Hypothesis[]
  value: string | null | 'new'
  onChange: (v: string | null | 'new') => void
  allowNew?: boolean
  fresh?: string
  onFresh?: (s: string) => void
}) {
  const option = (key: string, on: boolean, text: string, pick: () => void) => (
    <button key={key} type="button" className={`pick-card ${on ? 'is-on' : ''}`} aria-pressed={on} onClick={pick}>
      <span className="pick-toggle">
        <span className="pick-box" aria-hidden="true">
          {on ? '✓' : ''}
        </span>
        <span>{text}</span>
      </span>
    </button>
  )
  return (
    <div className="flex flex-col gap-2">
      <span className="label">Who is it for?</span>
      {audiences.map((h) => option(h.id, value === h.id, h.label, () => onChange(h.id)))}
      {option('all', value === null, 'Not sure yet: test my audiences against each other', () => onChange(null))}
      {allowNew && option('new', value === 'new', 'Someone new', () => onChange('new'))}
      {allowNew && value === 'new' && (
        <input
          className="input"
          aria-label="Describe the new audience"
          placeholder="e.g. new runners over 40"
          value={fresh}
          onChange={(e) => onFresh?.(e.target.value)}
        />
      )}
    </div>
  )
}

// ---------- a new series ----------

export function NewSeriesPage({ me }: { me: Me }) {
  const nav = useNavigate()
  const audiences = useLoad(() => api<Hypothesis[]>('/me/hypotheses'))
  const [name, setName] = useState('')
  const [goal, setGoal] = useState<Goal>(me.goal)
  const [audience, setAudience] = useState<string | null | 'new'>(null)
  const [fresh, setFresh] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const live = audiences.data?.filter((h) => h.status !== 'dropped') ?? []

  const create = () => {
    setBusy(true)
    const body =
      audience === 'new'
        ? { name: name.trim() || null, goal, audience: fresh.trim() }
        : { name: name.trim() || null, goal, hypothesis_id: audience }
    api<Series>('/series', { body }).then(
      (s) => nav(`/series/${s.id}`),
      (e) => {
        setError(e.message)
        setBusy(false)
      },
    )
  }

  return (
    <Shell title="New series" back="/">
      <p className="lead">A series is one audience and one goal. Its ideas share what they learn, so each brief builds on the last.</p>
      <div className="card flex flex-col gap-4">
        <div>
          <label className="label" htmlFor="series-name">
            Name
          </label>
          <input
            id="series-name"
            className="input"
            placeholder="e.g. Runners over 40"
            maxLength={120}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <p className="hint">Leave it empty to name it after the audience.</p>
        </div>
        <GoalPicker goal={goal} onChange={setGoal} />
        <AudiencePicker audiences={live} value={audience} onChange={setAudience} allowNew fresh={fresh} onFresh={setFresh} />
        <button className="btn btn-wide" disabled={busy || (audience === 'new' && fresh.trim().length < 2)} onClick={create}>
          {busy ? 'Starting…' : 'Start this series'}
        </button>
        <ErrorText error={error} />
      </div>
    </Shell>
  )
}

// ---------- one series ----------

function IdeaList({ title, ideas }: { title: string; ideas: Concept[] }) {
  if (!ideas.length) return null
  return (
    <section className="section" aria-label={title}>
      <div className="section-head">
        <h2 className="section-title">{title}</h2>
        <span className="section-meta">{ideas.length}</span>
      </div>
      <div className="concepts-list">
        {ideas.map((c) => (
          <Link key={c.id} to={`/concepts/${c.id}`} className="concept-card">
            <span className="concept-name">{c.idea}</span>
            <StatusPill stage={c} />
          </Link>
        ))}
      </div>
    </section>
  )
}

function EditSeries({ s, audiences, onSaved }: { s: SeriesDetail; audiences: Hypothesis[]; onSaved: () => void }) {
  const [name, setName] = useState(s.name)
  const [goal, setGoal] = useState<Goal>(s.goal)
  const [audience, setAudience] = useState<string | null | 'new'>(s.hypothesis_id)
  const [error, setError] = useState<string | null>(null)
  const save = (body: Record<string, unknown>) =>
    api(`/series/${s.id}`, { method: 'PATCH', body }).then(onSaved, (e) => setError(e.message))
  return (
    <details className="fold">
      <summary>Edit this series</summary>
      <div className="card mt-3 flex flex-col gap-4">
        <div>
          <label className="label" htmlFor="rename-series">
            Name
          </label>
          <input id="rename-series" className="input" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <GoalPicker goal={goal} onChange={setGoal} />
        <p className="hint">A new goal applies to the next round. Rounds already set up keep the measure they started with.</p>
        <AudiencePicker audiences={audiences} value={audience} onChange={setAudience} />
        <button className="btn btn-wide" disabled={name.trim().length < 1} onClick={() => save({ name, goal, hypothesis_id: audience })}>
          Save changes
        </button>
        <div className="audience-actions">
          {s.status === 'active' && (
            <button type="button" className="btn-ghost" onClick={() => save({ status: 'paused' })}>
              Pause series
            </button>
          )}
          {s.status === 'paused' && (
            <button type="button" className="btn-ghost" onClick={() => save({ status: 'active' })}>
              Resume series
            </button>
          )}
          {s.status !== 'wrapped' ? (
            <button type="button" className="link-quiet" onClick={() => save({ status: 'wrapped' })}>
              Wrap up
            </button>
          ) : (
            <button type="button" className="btn-ghost" onClick={() => save({ status: 'active' })}>
              Reopen series
            </button>
          )}
        </div>
        <p className="hint">Wrapping up hides the series from home and keeps everything it learned.</p>
        <ErrorText error={error} />
      </div>
    </details>
  )
}

function Archived({ seriesId, count, onRestored }: { seriesId: string; count: number; onRestored: () => void }) {
  const [ideas, setIdeas] = useState<Concept[] | null>(null)
  if (!count) return null
  return (
    <details
      className="fold"
      onToggle={(e) => {
        if ((e.target as HTMLDetailsElement).open && !ideas) api<Concept[]>(`/concepts?archived=true&series_id=${seriesId}`).then(setIdeas)
      }}
    >
      <summary>Archived ({count})</summary>
      <div className="concepts-list pt-3">
        {ideas?.map((c) => (
          <div key={c.id} className="concept-card">
            <Link to={`/concepts/${c.id}`} className="concept-name">
              {c.idea}
            </Link>
            <button
              type="button"
              className="link-quiet"
              onClick={() =>
                api(`/concepts/${c.id}/restore`, { method: 'POST' }).then(() => {
                  setIdeas(ideas.filter((i) => i.id !== c.id))
                  onRestored()
                })
              }
            >
              Restore
            </button>
          </div>
        ))}
      </div>
    </details>
  )
}

export function SeriesPage() {
  const { id } = useParams()
  const nav = useNavigate()
  const { data, error, reload } = useLoad(() => api<SeriesDetail>(`/series/${id}`), [id])
  const audiences = useLoad(() => api<Hypothesis[]>('/me/hypotheses'))
  const [idea, setIdea] = useState('')
  const [addError, setAddError] = useState<string | null>(null)

  const add = () =>
    api<Concept>('/concepts', { body: { idea: idea.trim(), series_id: id } }).then(
      (c) => nav(`/concepts/${c.id}`),
      (e) => setAddError(e.message),
    )

  const ideas = data?.ideas.filter((c) => !c.archived) ?? []
  const testing = ideas.filter((c) => TESTING.includes(c.stage ?? ''))
  const finished = ideas.filter((c) => FINISHED.includes(c.stage ?? ''))
  const todo = ideas.filter((c) => !testing.includes(c) && !finished.includes(c))
  const live = audiences.data?.filter((h) => h.status !== 'dropped') ?? []

  return (
    <Shell title={data?.name ?? ' '} kicker="Series" back="/">
      <ErrorText error={error} />
      {data && (
        <>
          <p className="hint">
            {seriesMeta(data)} · {data.audience ?? 'testing every audience you have'}
          </p>

          <section className="card flex flex-col gap-2" aria-labelledby="works-heading">
            <p id="works-heading" className="font-bold">
              What works here
            </p>
            {data.learnings.length === 0 && <p className="hint">Nothing proven yet. Each verdict in this series adds to this list.</p>}
            {data.learnings.map((p) => (
              <div key={p.id} className="playbook-card">
                <span className={`playbook-tag ${p.outcome === 'works' ? '' : 'is-muted'}`}>{OUTCOME[p.outcome] ?? 'No difference'}</span>
                <p className="playbook-copy">{p.finding}</p>
              </div>
            ))}
            {data.shared_learnings.length > 0 && (
              <>
                <p className="hint">Worked in {data.shared_learnings.length > 1 ? 'several' : 'two'} of your other series:</p>
                {data.shared_learnings.map((p) => (
                  <div key={`${p.element_type}-${p.label}-${p.outcome}`} className="playbook-card">
                    <span className={`playbook-tag ${p.outcome === 'works' ? '' : 'is-muted'}`}>
                      {OUTCOME[p.outcome] ?? 'No difference'}
                    </span>
                    <p className="playbook-copy">{p.finding}</p>
                  </div>
                ))}
              </>
            )}
          </section>

          <IdeaList title="Testing" ideas={testing} />
          <IdeaList title="To do" ideas={todo} />
          <IdeaList title="Finished" ideas={finished} />

          {data.status !== 'wrapped' && (
            <form
              className="concept-form"
              onSubmit={(e) => {
                e.preventDefault()
                if (idea.trim().length >= 2) add()
              }}
            >
              <label className="label" htmlFor="series-idea">
                A new idea for this series
              </label>
              <input
                id="series-idea"
                className="input"
                autoComplete="off"
                placeholder="e.g. what I wish I knew before my first 5k"
                value={idea}
                onChange={(e) => setIdea(e.target.value)}
              />
              <div className="concept-form-actions">
                <button type="submit" className="btn" disabled={idea.trim().length < 2}>
                  Add idea
                </button>
              </div>
              <ErrorText error={addError} />
            </form>
          )}

          <Archived seriesId={data.id} count={data.archived_count} onRestored={reload} />
          <EditSeries key={`${data.name}-${data.goal}-${data.hypothesis_id}-${data.status}`} s={data} audiences={live} onSaved={reload} />
        </>
      )}
    </Shell>
  )
}
