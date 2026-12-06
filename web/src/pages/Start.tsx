import { useState } from 'react'
import { api, setCreatorId } from '../api'
import { ErrorText, Shell, Steps } from '../shared'

const GOALS = {
  grow: { label: 'Grow', note: 'We look for what people share, and write hooks that reach new viewers.' },
  sell: { label: 'Sell', note: 'We look for what people save, and write openings that lead with the problem you solve.' },
  brand: { label: 'Brand deals', note: 'We look for what holds attention, so you can show brands you carry a message.' },
} as const

export function Welcome({ onDone }: { onDone: () => void }) {
  const [name, setName] = useState('')
  const [goal, setGoal] = useState<keyof typeof GOALS>('grow')
  const [error, setError] = useState<string | null>(null)
  return (
    <Shell title="Find your audience faster">
      <Steps step={1} of={3} />
      <p className="lead">
        Film one short clip. We turn it into a few versions, test them on people who don't follow you yet, and tell you what to do next.
      </p>
      <div className="card flex flex-col gap-4">
        <div>
          <label className="label" htmlFor="name">
            Your first name
          </label>
          <input id="name" className="input" autoComplete="given-name" value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div>
          <span className="label">What do you want most right now?</span>
          <div className="segmented" role="radiogroup">
            {(Object.keys(GOALS) as (keyof typeof GOALS)[]).map((g) => (
              <button
                key={g}
                type="button"
                role="radio"
                aria-checked={goal === g}
                onClick={() => setGoal(g)}
                className={goal === g ? 'is-on' : ''}
              >
                {GOALS[g].label}
              </button>
            ))}
          </div>
          <p className="hint">{GOALS[goal].note} You can change this later.</p>
        </div>
        <button
          className="btn btn-wide"
          onClick={async () => {
            try {
              const r = await api<{ id: string }>('/creators', { body: { display_name: name.trim() || null, goal } })
              setCreatorId(r.id)
              onDone()
            } catch (e) {
              setError((e as Error).message)
            }
          }}
        >
          Next
        </button>
        <ErrorText error={error} />
      </div>
    </Shell>
  )
}

export function Onboarding({ onDone }: { onDone: () => void }) {
  const [viewer, setViewer] = useState('')
  const [feeling, setFeeling] = useState('')
  const [suggestions, setSuggestions] = useState<string[] | null>(null)
  const [picked, setPicked] = useState<Record<number, string>>({})
  const [own, setOwn] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [thinking, setThinking] = useState(false)

  if (suggestions) {
    const chosen = Object.values(picked)
      .map((s) => s.trim())
      .filter(Boolean)
    const toggle = (i: number, s: string) =>
      setPicked((p) => {
        const next = { ...p }
        if (i in next) delete next[i]
        else if (Object.keys(next).length < 3) next[i] = s
        return next
      })
    return (
      <Shell title="Who should we test first?">
        <Steps step={2} of={3} />
        <p className="lead">
          Pick up to three. Your first tests try them against each other, so you find out who responds. Tap a picked one to change its
          wording.
        </p>
        {suggestions.map((s, i) => {
          const on = i in picked
          return (
            <div key={i} className={`pick-card ${on ? 'is-on' : ''}`}>
              <button type="button" className="pick-toggle" aria-pressed={on} onClick={() => toggle(i, s)}>
                <span className="pick-box" aria-hidden="true">
                  {on ? '✓' : ''}
                </span>
                {!on && <span>{s}</span>}
              </button>
              {on && (
                <textarea
                  className="input"
                  rows={2}
                  aria-label="Audience wording"
                  value={picked[i]}
                  onChange={(e) => setPicked((p) => ({ ...p, [i]: e.target.value }))}
                />
              )}
            </div>
          )
        })}
        <div className="pick-card">
          <label className="label" htmlFor="own">
            Or describe your own
          </label>
          <div className="flex gap-2">
            <input id="own" className="input" placeholder="e.g. new runners over 40" value={own} onChange={(e) => setOwn(e.target.value)} />
            <button
              type="button"
              className="btn-ghost"
              disabled={own.trim().length < 2 || Object.keys(picked).length >= 3}
              onClick={() => {
                setSuggestions([...suggestions, own.trim()])
                setPicked((p) => ({ ...p, [suggestions.length]: own.trim() }))
                setOwn('')
              }}
            >
              Add
            </button>
          </div>
        </div>
        <button
          className="btn btn-wide"
          disabled={!chosen.length}
          onClick={() => api('/me/hypotheses', { body: { labels: chosen } }).then(onDone, (e) => setError(e.message))}
        >
          {chosen.length ? `Test ${chosen.length === 1 ? 'this audience' : `these ${chosen.length}`}` : 'Pick at least one'}
        </button>
        <ErrorText error={error} />
      </Shell>
    )
  }

  return (
    <Shell title="Who is it for?">
      <Steps step={2} of={3} />
      <div className="card flex flex-col gap-4">
        <div>
          <label className="label" htmlFor="viewer">
            The one viewer your content is for
          </label>
          <input
            id="viewer"
            className="input"
            placeholder="e.g. women who started running after 40"
            value={viewer}
            onChange={(e) => setViewer(e.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="feeling">
            What do they feel but rarely say out loud?
          </label>
          <textarea
            id="feeling"
            className="input"
            rows={3}
            placeholder="e.g. too slow to join a running club, and a bit embarrassed to be seen running"
            value={feeling}
            onChange={(e) => setFeeling(e.target.value)}
          />
          <p className="hint">A sentence is plenty. It shapes the hooks we suggest.</p>
        </div>
        <button
          className="btn btn-wide"
          disabled={viewer.trim().length < 2 || feeling.trim().length < 2 || thinking}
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

export function Connect({ minFollowers }: { minFollowers: number }) {
  const [error, setError] = useState<string | null>(null)
  return (
    <Shell title="Connect Instagram">
      <Steps step={3} of={3} />
      <div className="card flex flex-col gap-3">
        <p className="font-bold">What we do with your account</p>
        <ul className="ticks">
          <li>Read your last 50 reels and their results, for your free audit.</li>
          <li>Read comments to spot who's watching. We never store commenters' names.</li>
          <li>Post the versions you approve as trial reels. Nothing posts without your OK.</li>
        </ul>
        <p className="hint">
          Needs a professional (creator or business) account. To switch, open Instagram and go to Settings, then Account type and tools.
          Trial reels also need at least {minFollowers} followers; under that, tests can still run as normal reels.
        </p>
        <p className="hint">You can disconnect and delete everything at any time in Settings.</p>
        <button
          className="btn btn-wide"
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
