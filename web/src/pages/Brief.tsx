import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, upload, type Brief, type Slot, type TestT } from '../api'
import { ErrorText, Shell, useLoad } from '../shared'

// Shot-list order: film the openings, then the main part, the endings, and any extras.
const ORDER = ['light_clip', 'opener', 'core', 'ending', 'cutaway']
const NAME: Record<string, string> = {
  light_clip: 'Your clip',
  opener: 'Opening',
  core: 'Main part',
  ending: 'Ending',
  cutaway: 'Extra shot',
}
// What the full brief needs to build (backend: coach.FULL_REQUIRED). The rest are optional.
const REQUIRED: Record<string, number> = { light_clip: 1, opener: 2, core: 1, ending: 1, cutaway: 0 }

const sortSlots = (slots: Slot[]) => [...slots].sort((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind) || a.position - b.position)

const isOptional = (s: Slot) => s.position + 1 > REQUIRED[s.kind]

async function sendClip(slot: Slot, file: File, onPct: (n: number) => void, onWait: (w: boolean) => void) {
  const { clip_id, upload_url } = await api<{ clip_id: string; upload_url: string }>(`/slots/${slot.id}/clips`, { method: 'POST' })
  await upload(upload_url, file, onPct, onWait)
  return api<{ status: string; reject_reason: string | null }>(`/clips/${clip_id}/complete`, { method: 'POST' })
}

function SlotCard({ slot, light, primary, onChange }: { slot: Slot; light: boolean; primary: boolean; onChange: () => void }) {
  const [pct, setPct] = useState<number | null>(null)
  const [waiting, setWaiting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const pick = async (file: File) => {
    setError(null)
    setPct(0)
    try {
      await sendClip(slot, file, setPct, setWaiting)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setPct(null)
      setWaiting(false)
      onChange()
    }
  }
  const status = slot.clip?.status
  const landscape = slot.clip?.reject_reason?.toLowerCase().includes('landscape')
  const label = `${NAME[slot.kind] ?? slot.kind}${slot.kind === 'opener' || slot.kind === 'ending' || slot.kind === 'cutaway' ? ` ${slot.position + 1}` : ''}`
  return (
    <div className={`card flex flex-col gap-2 ${status === 'ready' ? 'is-done' : ''}`}>
      <div className="flex items-center justify-between gap-2">
        <p className="slot-label">{label}</p>
        {status === 'ready' ? (
          <span className="pill-won">Done ✓</span>
        ) : (
          !light && isOptional(slot) && <span className="pill-queued">Optional</span>
        )}
      </div>
      <p>{slot.instruction}</p>
      {status === 'rejected' && (
        <p className="error-text">
          {slot.clip?.reject_reason}
          {landscape && ' Hold your phone upright and film it again, or crop the clip to 9:16 in your Photos app first.'}
        </p>
      )}
      {pct !== null ? (
        <div>
          <div className="progress">
            <div style={{ width: `${pct}%` }} />
          </div>
          <p className="hint">{waiting ? 'Connection dropped. Picking up where it left off…' : `Uploading ${pct}%`}</p>
        </div>
      ) : (
        <label className={`${primary ? 'btn' : 'btn-ghost'} btn-wide cursor-pointer`}>
          {status === 'ready' ? (light ? 'Add another take' : 'Replace this clip') : 'Film or choose a clip'}
          <input type="file" accept="video/*" className="hidden" onChange={(e) => e.target.files?.[0] && pick(e.target.files[0])} />
        </label>
      )}
      <ErrorText error={error} />
    </div>
  )
}

function HookEditor({ brief, onSaved }: { brief: Brief; onSaved: (b: Brief) => void }) {
  const [hooks, setHooks] = useState(brief.hooks)
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  useEffect(() => setHooks(brief.hooks), [brief.hooks])
  const dirty = JSON.stringify(hooks) !== JSON.stringify(brief.hooks)
  return (
    <div className="card flex flex-col gap-3">
      <div>
        <p className="font-bold">The hooks we'll test</p>
        <p className="hint">Each version gets one of these as text on screen in the first seconds. Make them sound like you.</p>
      </div>
      {hooks.map((h, i) => (
        <div key={i} className="flex items-center gap-2">
          <textarea
            className="input"
            rows={Math.max(2, Math.ceil(h.length / 30))}
            aria-label={`Hook ${i + 1}`}
            maxLength={80}
            value={h}
            disabled={brief.tested}
            onChange={(e) => setHooks(hooks.map((x, j) => (j === i ? e.target.value : x)))}
          />
          {!brief.tested && hooks.length > 2 && (
            <button
              type="button"
              className="link-quiet"
              aria-label={`Remove hook ${i + 1}`}
              onClick={() => setHooks(hooks.filter((_, j) => j !== i))}
            >
              Remove
            </button>
          )}
        </div>
      ))}
      {!brief.tested && (
        <div className="flex items-center justify-between gap-2">
          {hooks.length < 6 ? (
            <button type="button" className="link-quiet" onClick={() => setHooks([...hooks, ''])}>
              + Add a hook
            </button>
          ) : (
            <span />
          )}
          {dirty && (
            <button
              type="button"
              className="btn"
              disabled={saving}
              onClick={() => {
                setSaving(true)
                setError(null)
                api<Brief>(`/briefs/${brief.id}`, { method: 'PATCH', body: { hooks } })
                  .then(onSaved, (e) => setError(e.message))
                  .finally(() => setSaving(false))
              }}
            >
              Save hooks
            </button>
          )}
        </div>
      )}
      <ErrorText error={error} />
    </div>
  )
}

export function BriefPage() {
  const { id } = useParams()
  const nav = useNavigate()
  const { data, error, reload } = useLoad(() => api<Brief>(`/briefs/${id}`), [id])
  const [brief, setBrief] = useState<Brief | null>(null)
  const [buildError, setBuildError] = useState<string | null>(null)
  const [building, setBuilding] = useState(false)
  const [bulk, setBulk] = useState<string | null>(null)
  useEffect(() => {
    setBrief(data)
    setBuildError(null) // a fresh look at the brief replaces any old complaint
  }, [data])

  if (!brief)
    return (
      <Shell title=" " back="/">
        <ErrorText error={error} />
      </Shell>
    )

  const light = brief.format === 'light'
  const slots = sortSlots(brief.slots)
  const missing = Object.entries(REQUIRED)
    .filter(([kind, n]) => n > 0 && slots.some((s) => s.kind === kind))
    .map(([kind, n]) => ({ kind, n, have: slots.filter((s) => s.kind === kind && s.clip?.status === 'ready').length }))
    .filter((m) => m.have < m.n)
    .map((m) => (m.kind === 'light_clip' ? 'your clip' : `${m.n - m.have} ${NAME[m.kind].toLowerCase()}${m.n - m.have > 1 ? 's' : ''}`))

  // Only the next clip to film gets the bold button, so the shot list reads as one step at a time.
  const nextUp = slots.find((s) => s.clip?.status !== 'ready' && (light || !isOptional(s))) ?? slots.find((s) => s.clip?.status !== 'ready')

  // Several clips at once: they fill the empty slots in shot-list order.
  const addMany = async (files: FileList) => {
    const empty = slots.filter((s) => s.clip?.status !== 'ready')
    const pairs = Array.from(files).slice(0, empty.length)
    for (let i = 0; i < pairs.length; i++) {
      setBulk(`Uploading clip ${i + 1} of ${pairs.length}…`)
      try {
        await sendClip(
          empty[i],
          pairs[i],
          () => {},
          () => {},
        )
      } catch (e) {
        setBuildError((e as Error).message)
      }
    }
    setBulk(null)
    reload()
  }

  return (
    <Shell
      title={brief.concept_idea}
      kicker={light ? 'Quick test · shot list' : 'Full shoot · shot list'}
      back={`/concepts/${brief.concept_id}`}
    >
      {light && brief.hooks.length > 0 && <HookEditor brief={brief} onSaved={setBrief} />}

      {!light && (
        <div className="card flex flex-col gap-2">
          <p className="font-bold">
            {brief.filled} of {brief.total} clips done
          </p>
          <div className="progress">
            <div style={{ width: `${(brief.filled / Math.max(1, brief.total)) * 100}%` }} />
          </div>
          <p className="hint">Film them in this order, in one go. Clips marked optional add variety but aren't needed.</p>
          <label className="btn-ghost btn-wide cursor-pointer">
            {bulk ?? 'Add several clips from your camera roll'}
            <input
              type="file"
              accept="video/*"
              multiple
              className="hidden"
              disabled={!!bulk}
              onChange={(e) => e.target.files?.length && addMany(e.target.files)}
            />
          </label>
          <p className="hint">They fill the empty slots in order. You can replace any of them afterwards.</p>
        </div>
      )}

      {slots.map((s) => (
        <SlotCard key={s.id} slot={s} light={light} primary={s.id === nextUp?.id} onChange={reload} />
      ))}

      <div className="sticky-foot">
        {!brief.can_build && missing.length > 0 && <p className="hint">Still needed: {missing.join(', ')}.</p>}
        <button
          className="btn btn-wide"
          disabled={building || !brief.can_build}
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
          {building ? 'Building your versions…' : brief.tested ? 'Make another round from these clips' : 'Build my versions'}
        </button>
        <ErrorText error={buildError} />
      </div>
    </Shell>
  )
}
