// Thin client for the backend API. Dev auth: the creator id is kept in localStorage and sent
// as X-Creator-Id; this is replaced by Meta login and a session cookie before any real user.

const KEY = 'ctp.creatorId'
export const getCreatorId = () => localStorage.getItem(KEY)
export const setCreatorId = (id: string | null) => (id ? localStorage.setItem(KEY, id) : localStorage.removeItem(KEY))

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function api<T = unknown>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> {
  const headers: Record<string, string> = {}
  const id = getCreatorId()
  if (id) headers['X-Creator-Id'] = id
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json'
  const res = await fetch(`/api${path}`, {
    method: opts.method ?? (opts.body !== undefined ? 'POST' : 'GET'),
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  })
  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new ApiError(res.status, typeof data.detail === 'string' ? data.detail : 'Something went wrong.')
  return data as T
}

// Resumable upload in chunks, speaking Cloud Storage's resumable protocol (the dev server
// mimics it). If the connection drops, it waits, asks the server how much arrived, and carries
// on from there, so a clip never restarts from zero.
const CHUNK = Number(localStorage.getItem('ctp.chunk')) || 4 * 1024 * 1024
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

function received(res: Response, total: number): number | null {
  if (res.status === 200 || res.status === 201 || res.status === 204) return total
  if (res.status === 308) {
    const m = /bytes=0-(\d+)/.exec(res.headers.get('Range') ?? '')
    return m ? Number(m[1]) + 1 : 0
  }
  return null
}

export async function upload(
  url: string,
  file: File,
  onProgress: (pct: number) => void,
  onWaiting: (waiting: boolean) => void = () => {},
): Promise<void> {
  const target = new URL(url, window.location.origin)
  const path = target.origin === window.location.origin || target.hostname === 'localhost' ? target.pathname + target.search : url
  const total = file.size
  let offset = 0
  let failures = 0
  while (offset < total) {
    try {
      const end = Math.min(offset + CHUNK, total)
      const res = await fetch(path, {
        method: 'PUT',
        headers: { 'Content-Range': `bytes ${offset}-${end - 1}/${total}` },
        body: file.slice(offset, end),
      })
      const got = received(res, total)
      if (got === null) {
        if (res.status === 403) throw new ApiError(403, 'This upload link expired. Choose the clip again.')
        if (res.status === 413) throw new ApiError(413, 'That clip is too large.')
        throw new Error(`upload ${res.status}`)
      }
      offset = got
      failures = 0
      onWaiting(false)
      onProgress(Math.round((offset / total) * 100))
    } catch (e) {
      if (e instanceof ApiError) throw e
      failures += 1
      if (failures > 8) throw new Error('The upload keeps failing. Check your connection and try again.')
      onWaiting(true)
      if (!navigator.onLine) await new Promise((r) => window.addEventListener('online', r, { once: true }))
      await sleep(Math.min(30000, 500 * 2 ** failures))
      try {
        const res = await fetch(path, { method: 'PUT', headers: { 'Content-Range': `bytes */${total}` } })
        offset = received(res, total) ?? offset
      } catch {
        /* still offline: loop and try again */
      }
    }
  }
}

export type Goal = 'grow' | 'sell' | 'brand'

export type Me = {
  id: string
  display_name: string | null
  goal: Goal
  onboarding: Record<string, string>
  instagram: null | { username: string; followers_count: number | null; trial_eligible: string }
  trial_min_followers: number
}

// Where one idea stands. The backend works it out (services/coach.py) so every screen agrees.
export type Stage =
  | 'no_brief'
  | 'to_film'
  | 'ready_to_build'
  | 'to_approve'
  | 'scheduled'
  | 'live'
  | 'paused'
  | 'checking'
  | 'verdict'
  | 'won'
  | 'retired'
export type StageInfo = {
  stage: Stage
  test_id: string | null
  brief_id: string | null
  results_due?: string | null
  call?: string
  to_approve?: number
  filled?: number
  total?: number
  can_build?: boolean
}
export type Concept = { id: string; idea: string; status: string; series_id: string; archived?: boolean } & Partial<StageInfo>

// A series: one audience and one goal, holding several ideas and its own learnings.
export type Series = {
  id: string
  name: string
  goal: Goal
  mode: 'explore' | 'stretch'
  status: 'active' | 'paused' | 'wrapped'
  hypothesis_id: string | null
  audience: string | null
  idea_count: number
  testing_count: number
  won_count: number
  archived_count: number
}
export type SharedLearning = { element_type: string; label: string; outcome: string; finding: string; series_count: number }
export type SeriesDetail = Series & { ideas: Concept[]; learnings: PlaybookItem[]; shared_learnings: SharedLearning[] }
export type Slot = {
  id: string
  kind: string
  position: number
  instruction: string
  clip: null | { id: string; status: string; reject_reason: string | null }
}
export type Brief = {
  id: string
  concept_id: string
  concept_idea: string
  format: string
  mode: string
  hooks: string[]
  slots: Slot[]
  tested: boolean
  filled: number
  total: number
  can_build: boolean
}
export type Variant = {
  id: string
  kind: string
  recipe: { hook_text: string; caption: string; text_style?: string }
  render_path: string | null
  approved_at: string | null
  preview_url: string | null
  publish: null | { scheduled_for: string; status: string; as_trial: boolean; error: string | null }
}
export type RankedVariant = {
  variant_id: string
  hook: string
  value: number | null
  reach: number
  result: string | null
  too_few_viewers: boolean
  winner: boolean
}
export type VerdictAction = { kind: 'stretch' | 'new_brief' | 'rerun' | 'new_concept'; label: string }
export type VerdictT = {
  id: string
  test_id: string
  brief_id: string | null
  concept_id: string
  concept_idea: string
  round_number: number
  call: 'winner' | 'keep_testing' | 'pivot'
  confidence: 'low' | 'medium' | 'high'
  headline: string
  body: string
  lean: string | null
  action: VerdictAction
  variants: RankedVariant[]
  explanation: string | null
  released_at: string | null
}
export type PauseChoice = { kind: 'ordinary' | 'wait' | 'reconnect'; label: string; primary: boolean }
export type Pause = { reason: string; title: string; body: string; choices: PauseChoice[] }
export type Timeline = {
  posts: { at: string; status: string }[]
  first_post_at: string | null
  last_post_at: string | null
  results_due: string | null
}
export type TestT = {
  id: string
  concept_id: string
  concept_idea: string
  brief_id: string | null
  status: string
  paused_reason: string | null
  round_number: number
  text_style: string | null
  verdict: VerdictT | null
  timeline: Timeline
  pause: Pause | null
  timezone: string | null
  variants: Variant[]
}
export type NextStep = StageInfo & {
  kind: 'paused' | 'approve' | 'verdict' | 'build' | 'film' | 'brief' | 'waiting' | 'start'
  concept_id: string | null
  concept_idea: string | null
  pause?: Pause
  verdict?: VerdictT
  timeline?: Timeline
  waiting_count?: number
  first?: boolean
}
export type Hypothesis = {
  id: string
  label: string
  source: 'onboarding' | 'comments'
  status: 'possible' | 'confirmed' | 'dropped'
  support_score: number
  comment_posts: number
  comment_count: number
  tests_won: number
  tests_flat: number
}
export type PlaybookItem = {
  id: string
  element_type: string
  label: string
  outcome: string
  finding: string
  tests: number
  series_id?: string | null
  series_name?: string | null
}
export type Alert = { id: string; kind: string; message: string; context: Record<string, string>; concept_idea: string | null }
