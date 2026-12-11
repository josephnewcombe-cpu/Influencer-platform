// Ask about your reels: a question in her own words ("does a white background do better?"),
// answered from her past reels with the evidence and an honest confidence, and settled by a
// trial-reel test that changes only that one thing, where the app can make it.
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, type TestT } from './api'
import { ClipPreview, FlowShell } from './today'

type Example = { post_id: string; caption: string | null; thumbnail_url: string | null; permalink: string | null; result: string }
type Side = { value: string; label: string; reels: number; typical: number | null; typical_text: string | null; examples: Example[] }
type Answer = {
  measure: string
  note: string | null
  sides: Side[]
  reels_read: number
  watched_only: boolean
  best: string | null
  caveat: string | null
  confidence: 'clear' | 'hint' | 'even' | 'too_few'
  confidence_label: string
  line: string
}
type Offer =
  | { possible: false; why_not: string }
  | {
      possible: boolean
      why_not: string | null
      factor: 'style' | 'font'
      looks: { value: string; label: string }[]
      openings: number
      versions: number
      reels: { post_id: string; label: string; thumbnail_url: string | null; views: number | null }[]
    }
type Result = { outcome: 'winner' | 'no_winner'; line: string; best: string | null; best_label: string | null; confidence: string }
export type QuestionT = {
  id: string
  text: string
  restated: string | null
  status: 'unclear' | 'answered' | 'testing' | 'settled'
  about?: string
  test_id: string | null
  result: Result | null
  answer: Answer | null
  offer: Offer | null
  unclear: string | null
}
type QuestionList = { questions: { id: string; text: string; status: QuestionT['status']; result: string | null }[]; examples: string[] }

const STATUS: Record<QuestionT['status'], string> = { unclear: 'Couldn’t tell', answered: 'Answered', testing: 'Testing', settled: 'Settled by a test' }
const SURE_TAG: Record<Answer['confidence'], string> = { clear: 'tag-best', hint: 'tag-test', even: 'tag-learn', too_few: 'tag-idea' }
const FONT_CLASS: Record<string, string> = { plain: 'is-font-plain', bold: 'is-font-bold', serif: 'is-font-serif', typewriter: 'is-font-typewriter', handwritten: 'is-font-handwritten' }

// The box on Home: ask in your own words, see your last few questions.
export function AskCard() {
  const nav = useNavigate()
  const [list, setList] = useState<QuestionList | null>(null)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    api<QuestionList>('/me/questions').then(setList, () => setList({ questions: [], examples: [] }))
  }, [])
  const ask = (q: string) => {
    setBusy(true)
    setError(null)
    api<QuestionT>('/me/questions', { body: { text: q } })
      .then((r) => nav(`/questions/${r.id}`))
      .catch((e) => {
        setError(e.message)
        setBusy(false)
      })
  }
  const recent = list?.questions.slice(0, 3) ?? []
  return (
    <section className="jcard" aria-label="Ask about your reels">
      <span className="card-label">Ask about your reels</span>
      <p className="card-sub">Wondering whether something works? Ask in your own words. We’ll check your reels, and set up a test if they can’t say.</p>
      <form
        className="idea-form"
        onSubmit={(e) => {
          e.preventDefault()
          if (text.trim().length >= 6 && !busy) ask(text.trim())
        }}
      >
        <input className="idea-input" placeholder="Does a white background do better?" aria-label="Your question" value={text} maxLength={300} onChange={(e) => setText(e.target.value)} />
        <button type="submit" className="btn-pill-sm" disabled={busy || text.trim().length < 6}>
          {busy ? 'Checking…' : 'Ask'}
        </button>
      </form>
      {error && <p className="today-error">{error}</p>}
      {recent.length === 0 && list && list.examples.length > 0 && (
        <div className="ask-examples">
          {list.examples.slice(0, 3).map((x) => (
            <button key={x} type="button" className="btn-pill-sm" disabled={busy} onClick={() => (setText(x), ask(x))}>
              {x}
            </button>
          ))}
        </div>
      )}
      {recent.length > 0 && (
        <div className="mt-2">
          {recent.map((q) => (
            <Link key={q.id} to={`/questions/${q.id}`} className="idea-row">
              <div className="idea-left">
                <span className={`tag ${q.status === 'settled' ? 'tag-learn' : q.status === 'testing' ? 'tag-test' : 'tag-idea'}`}>{STATUS[q.status]}</span>
                <span className="idea-title">{q.text}</span>
              </div>
            </Link>
          ))}
        </div>
      )}
    </section>
  )
}

function SideBars({ a }: { a: Answer }) {
  const top = Math.max(...a.sides.map((s) => s.typical ?? 0), 0)
  return (
    <div className="ask-sides">
      {a.sides.map((s) => (
        <div key={s.value} className={`ask-side ${a.best === s.value ? 'is-best' : ''}`}>
          <div className="ask-side-head">
            <span className="ask-side-label">{s.label}</span>
            <span className="ask-side-meta">
              {s.typical_text ? `${s.typical_text} typically` : 'No reels yet'} · {s.reels} {s.reels === 1 ? 'reel' : 'reels'}
            </span>
          </div>
          <div className="ask-bar" aria-hidden>
            <span style={{ width: `${top && s.typical ? Math.max(4, (s.typical / top) * 100) : 0}%` }} />
          </div>
          {s.examples.length > 0 && (
            <div className="reel-strip">
              {s.examples.map((x) => {
                const inner = (
                  <>
                    <ClipPreview clip={{ thumbnail_url: x.thumbnail_url, shows: x.caption ?? '' }} size="sm" />
                    {x.caption && <span className="reel-tile-line">“{x.caption}”</span>}
                    <span className="reel-tile-meta">{x.result}</span>
                  </>
                )
                return x.permalink ? (
                  <a key={x.post_id} className="reel-tile" href={x.permalink} target="_blank" rel="noreferrer">
                    {inner}
                  </a>
                ) : (
                  <div key={x.post_id} className="reel-tile">
                    {inner}
                  </div>
                )
              })}
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

function TestOffer({ q, onStarted }: { q: QuestionT; onStarted: (t: TestT) => void }) {
  const o = q.offer
  const [pick, setPick] = useState<string | null>(o && 'reels' in o ? (o.reels[0]?.post_id ?? null) : null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  if (!o) return null
  if (!('factor' in o) || !o.possible)
    return (
      <section className="jcard" aria-label="Settle it">
        <span className="card-label">Settle it</span>
        <p className="card-sub">{o.why_not}</p>
      </section>
    )
  const settledAlready = q.status === 'settled'
  const reel = o.reels.find((r) => r.post_id === pick) ?? o.reels[0]
  const start = () => {
    if (!pick) return
    setBusy(true)
    setError(null)
    api<TestT>(`/me/questions/${q.id}/test`, { body: { post_id: pick } })
      .then(onStarted)
      .catch((e) => {
        setError(e.message)
        setBusy(false)
      })
  }
  return (
    <section className="jcard card-highlight" aria-label="Settle it with a test">
      <span className="card-label">{settledAlready ? 'Test it again' : 'Settle it with a test'}</span>
      <h2 className="card-title" style={{ fontSize: 20, lineHeight: '26px' }}>
        {o.versions} trial versions of one reel, with only the {o.factor === 'style' ? 'background' : 'font'} changing
      </h2>
      <p className="card-sub">
        Same clip, same caption, {o.openings === 1 ? 'the same opening words' : `${o.openings} openings`}, each drawn {o.looks.length} ways. Trial reels go to people who don’t follow you yet, so your feed stays as it is.
      </p>
      <div className="ask-looks">
        {o.looks.map((lk) => (
          <div key={lk.value} className="ask-look">
            <ClipPreview
              clip={{ thumbnail_url: reel?.thumbnail_url ?? null, shows: reel?.label ?? '' }}
              text="Your words here"
              style={(o.factor === 'style' ? lk.value : 'classic') as 'classic' | 'label' | 'shade'}
              size="sm"
              textClass={o.factor === 'font' ? FONT_CLASS[lk.value] : undefined}
            />
            <span className="reel-tile-line">{lk.label}</span>
          </div>
        ))}
      </div>
      {o.reels.length > 1 && (
        <>
          <span className="card-label" style={{ marginTop: 16 }}>
            Use this reel
          </span>
          <div className="reel-strip">
            {o.reels.map((r) => (
              <button key={r.post_id} type="button" className={`reel-tile is-pick ${pick === r.post_id ? 'is-on' : ''}`} onClick={() => setPick(r.post_id)} aria-pressed={pick === r.post_id}>
                <ClipPreview clip={{ thumbnail_url: r.thumbnail_url, shows: r.label }} size="sm" />
                <span className="reel-tile-line">{r.label}</span>
                {r.views != null && <span className="reel-tile-meta">{r.views.toLocaleString()} views</span>}
              </button>
            ))}
          </div>
        </>
      )}
      {error && <p className="today-error">{error}</p>}
      <button type="button" className="btn-pill-dark mt-4" disabled={busy || !pick} onClick={start}>
        {busy ? 'Making the versions…' : `Make ${o.versions} versions`}
      </button>
    </section>
  )
}

export function QuestionPage() {
  const { id } = useParams()
  const nav = useNavigate()
  const [q, setQ] = useState<QuestionT | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    api<QuestionT>(`/me/questions/${id}`).then(setQ, (e) => setError(e.message))
  }, [id])
  if (!q)
    return (
      <FlowShell title="Your question" kicker="Ask about your reels">
        {error ? <p className="today-error">{error}</p> : <p className="screen-sub">Checking your reels…</p>}
      </FlowShell>
    )
  const a = q.answer
  return (
    <FlowShell title={q.text} kicker="Ask about your reels">
      {q.unclear && (
        <section className="jcard" aria-label="We couldn’t tell">
          <span className="card-label">We couldn’t tell what to compare</span>
          <p className="card-sub">{q.unclear}</p>
        </section>
      )}
      {q.result && (
        <section className="jcard card-win" aria-label="What the test showed">
          <span className="tag tag-best">Settled by your test</span>
          <h2 className="card-title" style={{ fontSize: 22, lineHeight: '28px' }}>
            {q.result.line}
          </h2>
          {q.result.outcome === 'winner' && <p className="card-sub">Your next versions will use this look unless you pick another.</p>}
          {q.test_id && (
            <Link to={`/tests/${q.test_id}`} className="btn-pill-sm mt-3 w-fit">
              See the test
            </Link>
          )}
        </section>
      )}
      {q.status === 'testing' && q.test_id && (
        <Link to={`/tests/${q.test_id}`} className="jcard card-highlight" style={{ textDecoration: 'none' }}>
          <span className="card-label">Test under way</span>
          <span className="card-title" style={{ fontSize: 19, lineHeight: '25px' }}>
            Your test will settle this
          </span>
          <span className="card-sub">Check the versions, then they go out as trial reels. The answer lands here when the results are in.</span>
        </Link>
      )}
      {a && (
        <section className="jcard" aria-label="What your reels say">
          <span className="card-label">{q.result ? 'What your past reels said' : 'What your reels say'}</span>
          <span className={`tag ${SURE_TAG[a.confidence]}`}>{a.confidence_label}</span>
          <p className="finding-text mt-2">{a.line}</p>
          {a.sides.length > 0 && <SideBars a={a} />}
          {a.note && <p className="card-sub mt-3">{a.note}</p>}
          {a.caveat && <p className="card-sub mt-2">{a.caveat}</p>}
          {a.watched_only && <p className="finding-meta mt-2">Only reels we’ve watched count, because the look of the words can’t be read from a caption.</p>}
        </section>
      )}
      {q.status !== 'testing' && <TestOffer q={q} onStarted={(t) => nav(`/tests/${t.id}`)} />}
      <button
        type="button"
        className="btn-pill-sm w-fit"
        onClick={() => api(`/me/questions/${q.id}`, { method: 'DELETE' }).then(() => nav('/'))}
      >
        Remove this question
      </button>
    </FlowShell>
  )
}
