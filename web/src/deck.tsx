// The morning deck: today's suggestions one card at a time. Swipe right (or tap Keep) to work on it,
// left (or Pass) to skip it. Every swipe is remembered, so later suggestions learn what she likes.
import { useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from './api'
import { ClipPreview, Evidence, NOT_FOR_ME, TodayCard, type ProofReel, type Reason, type Style, type Today } from './today'

export type DeckCard = {
  id: string
  kind: 'today' | 'idea'
  label: string
  title: string
  line: string
  why: string
  thumbnail_url: string | null
  shows: string
  style?: Style
  versions?: number
  format?: string | null
  idea?: { idea: string; first_line: string; format: string | null; why: string; kind: string; reels?: ProofReel[]; comments?: string[] }
}
export type Deck = { cards: DeckCard[]; kept: DeckCard[]; passed: number; refreshing?: boolean }

const SHOOT: Record<string, string> = {
  clip_with_text: 'Footage with words on screen',
  talking_to_camera: 'Talking to camera',
  voiceover: 'Footage with a voiceover',
}
const THROW = 110 // px of drag that counts as a swipe

function ideaReasons(c: DeckCard): Reason[] {
  const i = c.idea
  if (!i) return []
  return [{ kind: i.kind, line: i.why, reels: i.reels ?? [], comments: i.comments ?? [] }]
}

function CardFace({ c }: { c: DeckCard }) {
  return (
    <>
      <div className="deck-visual">
        <ClipPreview clip={{ thumbnail_url: c.thumbnail_url, shows: c.shows }} text={c.line} style={c.style ?? 'classic'} size="lg" />
      </div>
      <div className="deck-text">
        <span className={`deck-label ${c.kind === 'today' ? 'is-ready' : ''}`}>{c.label}</span>
        <h3 className="deck-title">{c.title}</h3>
        <p className="deck-why">{c.why}</p>
        <span className="deck-meta">
          {c.kind === 'today' ? `Nothing to film · ${c.versions ?? 5} trial versions` : c.format ? SHOOT[c.format] : 'New reel to film'}
        </span>
      </div>
    </>
  )
}

// The card's evidence, over the deck. For today's pick it is the full card, with its five openings.
function Detail({ c, today, onClose, onSwipe }: { c: DeckCard; today: Today | null; onClose: () => void; onSwipe: (liked: boolean, why?: string) => void }) {
  return (
    <div className="deck-sheet" role="dialog" aria-label="Why this card">
      <div className="deck-sheet-inner">
        <button type="button" className="deck-close" onClick={onClose}>
          Back to the deck
        </button>
        {c.kind === 'today' && today ? (
          <TodayCard t={today} onAnother={(why) => Promise.resolve(onSwipe(false, why))} />
        ) : (
          <section className="today-card">
            <span className="today-kicker">{c.label}</span>
            <h2 className="today-headline">{c.title}</h2>
            <span className="today-step-label">Open with</span>
            <p className="deck-sheet-line">“{c.line}”</p>
            {c.format && <span className="today-step-note">{SHOOT[c.format]}</span>}
            <span className="today-step-label">Why we suggest this</span>
            <Evidence reasons={ideaReasons(c)} />
          </section>
        )}
        <div className="deck-buttons">
          <button type="button" className="deck-btn is-pass" onClick={() => onSwipe(false)}>
            Pass
          </button>
          <button type="button" className="deck-btn is-keep" onClick={() => onSwipe(true)}>
            Keep
          </button>
        </div>
      </div>
    </div>
  )
}

export function MorningDeck({ deck, today, onChange }: { deck: Deck; today: Today | null; onChange: (d: Deck) => void }) {
  const nav = useNavigate()
  const [dx, setDx] = useState(0)
  const [leaving, setLeaving] = useState<'left' | 'right' | null>(null)
  const [open, setOpen] = useState<DeckCard | null>(null)
  const [last, setLast] = useState<{ card: DeckCard; liked: boolean } | null>(null)
  const [reason, setReason] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const [more, setMore] = useState(false)
  const [planning, setPlanning] = useState<string | null>(null)
  const start = useRef<{ x: number; y: number; moved: boolean } | null>(null)
  const top = deck.cards[0]
  const total = deck.cards.length + deck.kept.length + deck.passed

  const send = (card: DeckCard, liked: boolean, why = '') =>
    api<Deck>('/me/deck/swipe', { body: { card_id: card.id, liked, reason: why } })
      .then(onChange)
      .catch((e) => setError(e.message))

  const swipe = (liked: boolean, why = '') => {
    if (!top || leaving) return
    setOpen(null)
    setLeaving(liked ? 'right' : 'left')
    setLast({ card: top, liked })
    setReason([])
    setError(null)
    setTimeout(() => {
      send(top, liked, why).finally(() => {
        setLeaving(null)
        setDx(0)
      })
    }, 220)
  }

  const undo = () => {
    if (!last) return
    api<Deck>('/me/deck/undo', { body: { card_id: last.card.id, liked: last.liked } })
      .then(onChange)
      .then(() => setLast(null))
      .catch((e) => setError(e.message))
  }

  const plan = (c: DeckCard) => {
    if (c.kind === 'today') return nav('/today')
    setPlanning(c.id)
    api<{ id: string }>('/me/plans', { body: { idea: c.title, first_line: c.line, format: c.format ?? null, why: c.why } })
      .then((p) => nav(`/plans/${p.id}`))
      .catch((e) => {
        setError(e.message)
        setPlanning(null)
      })
  }

  return (
    <section className="deck" aria-label="This morning's ideas">
      <div className="deck-head">
        <span className="deck-kicker">This morning</span>
        {top && (
          <span className="deck-count">
            {total - deck.cards.length + 1} of {total}
          </span>
        )}
      </div>

      {last && !last.liked && (
        <div className="deck-why-not">
          <span className="today-step-label">Why not? Optional, and it helps us learn</span>
          <div className="today-nudges">
            {NOT_FOR_ME.map((r) => (
              <button
                key={r}
                type="button"
                className={`btn-pill-sm ${reason.includes(r) ? 'is-selected' : ''}`}
                onClick={() => {
                  const next = reason.includes(r) ? reason.filter((x) => x !== r) : [...reason, r]
                  setReason(next)
                  send(last.card, false, next.join('. '))
                }}
              >
                {r}
              </button>
            ))}
          </div>
        </div>
      )}
      {last && (
        <button type="button" className="today-another" onClick={undo}>
          Undo “{last.card.title.length > 40 ? `${last.card.title.slice(0, 40)}…` : last.card.title}”
        </button>
      )}
      {top ? (
        <>
          <p className="deck-hint">Keep what you’d make, pass on what isn’t you. Tap a card for the evidence.</p>
          <div className="deck-stack">
            {deck.cards[1] && (
              <div className="deck-card is-under" aria-hidden>
                <CardFace c={deck.cards[1]} />
              </div>
            )}
            <div
              key={top.id}
              className={`deck-card ${leaving ? `is-leaving-${leaving}` : ''} ${dx ? 'is-dragging' : ''}`}
              style={leaving ? undefined : { transform: `translateX(${dx}px) rotate(${dx / 18}deg)` }}
              role="button"
              tabIndex={0}
              aria-label={`${top.title}. Tap for the evidence.`}
              onKeyDown={(e) => {
                if (e.key === 'ArrowRight') swipe(true)
                if (e.key === 'ArrowLeft') swipe(false)
                if (e.key === 'Enter') setOpen(top)
              }}
              onPointerDown={(e) => {
                start.current = { x: e.clientX, y: e.clientY, moved: false }
                ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
              }}
              onPointerMove={(e) => {
                if (!start.current) return
                const mx = e.clientX - start.current.x
                if (Math.abs(mx) > 6) start.current.moved = true
                if (start.current.moved) setDx(mx)
              }}
              onPointerUp={() => {
                const s = start.current
                start.current = null
                if (!s) return
                if (!s.moved) return setOpen(top)
                if (Math.abs(dx) > THROW) swipe(dx > 0)
                else setDx(0)
              }}
              onPointerCancel={() => {
                start.current = null
                setDx(0)
              }}
            >
              <span className="deck-stamp is-keep" style={{ opacity: Math.max(0, Math.min(1, dx / THROW)) }}>
                Keep
              </span>
              <span className="deck-stamp is-pass" style={{ opacity: Math.max(0, Math.min(1, -dx / THROW)) }}>
                Pass
              </span>
              <CardFace c={top} />
            </div>
          </div>
          <div className="deck-buttons">
            <button type="button" className="deck-btn is-pass" onClick={() => swipe(false)} aria-label="Pass on this one">
              ✕ Pass
            </button>
            <button type="button" className="deck-btn is-look" onClick={() => setOpen(top)}>
              Why?
            </button>
            <button type="button" className="deck-btn is-keep" onClick={() => swipe(true)} aria-label="Keep this one">
              ♥ Keep
            </button>
          </div>
        </>
      ) : (
        <div className="deck-done">
          <p className="deck-done-title">{deck.kept.length ? 'That’s this morning’s deck.' : total ? 'Nothing caught your eye today.' : 'Your first ideas are on their way.'}</p>
          <p className="deck-hint">
            {total
              ? 'Each keep and pass teaches us what you like, so tomorrow’s deck fits you better.'
              : 'We’re reading your reels and comments. This takes a few minutes.'}
          </p>
          {total > 0 && (
            <button
              type="button"
              className="btn-pill-sm"
              disabled={more}
              onClick={() => {
                setMore(true)
                api('/me/deck/more', { method: 'POST' })
                  .then(() => setTimeout(() => api<Deck>('/me/deck').then(onChange).finally(() => setMore(false)), 40000))
                  .catch((e) => {
                    setError(e.message)
                    setMore(false)
                  })
              }}
            >
              {more ? 'Finding more. About 40 seconds…' : 'Show me more'}
            </button>
          )}
        </div>
      )}

      {error && <p className="today-error">{error}</p>}

      {deck.kept.length > 0 && (
        <div className="deck-kept">
          <span className="today-step-label">You kept</span>
          {deck.kept.map((c) => (
            <div key={c.id} className="deck-kept-row">
              <div className="deck-kept-thumb">
                <ClipPreview clip={{ thumbnail_url: c.thumbnail_url, shows: c.shows }} size="sm" />
              </div>
              <div className="deck-kept-text">
                <span className="deck-kept-title">{c.title}</span>
                <span className="deck-meta">“{c.line}”</span>
              </div>
              {c.kind === 'today' ? (
                <Link to="/today" className="deck-go">
                  Make it now
                </Link>
              ) : (
                <button type="button" className="deck-go" disabled={planning !== null} onClick={() => plan(c)}>
                  {planning === c.id ? 'Planning…' : 'Plan it'}
                </button>
              )}
            </div>
          ))}
        </div>
      )}

      {open && <Detail c={open} today={today} onClose={() => setOpen(null)} onSwipe={swipe} />}
    </section>
  )
}
