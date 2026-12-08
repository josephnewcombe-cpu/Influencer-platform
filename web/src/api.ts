// Thin client for the backend API. Sign-in is a session cookie the server sets (HttpOnly, so
// this code never sees it); the browser sends it along with every same-origin request.

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function api<T = unknown>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> {
  const headers: Record<string, string> = {}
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

export type Me = {
  id: string
  email: string | null
  reviewer: boolean
  adult_confirmed: boolean
  display_name: string | null
  goal: 'grow' | 'sell' | 'brand'
  mode: 'explore' | 'stretch'
  onboarding: Record<string, string>
  follower_goal: number | null
  instagram: null | { username: string; followers_count: number | null; trial_eligible: string; trial_min_followers: number }
}
export type Concept = { id: string; idea: string; status: string; test_status?: string | null }
export type Slot = {
  id: string
  kind: string
  position: number
  instruction: string
  clip: null | { id: string; status: string; reject_reason: string | null; looks?: string | null; notes?: string[] }
}
export type Brief = { id: string; concept_id: string; format: string; mode: string; hooks: string[]; slots: Slot[] }
export type Variant = {
  id: string
  kind: string
  recipe: { hook_text: string; caption: string; text_style?: string }
  render_path: string | null
  approved_at: string | null
  preview_url: string | null
  publish: null | { scheduled_for: string; status: string; as_trial: boolean; error: string | null }
  result: null | { post_id: string; permalink: string | null; value: number | null; reach: number | null; shares: number | null; saves: number | null; watched: number | null }
}
export type TestT = {
  id: string
  concept_id: string
  status: string
  paused_reason: string | null
  round_number: number
  text_style: string | null
  idea: string
  lead_metric: string
  verdict: null | { call: string; confidence: string; explanation: string | null; winner_variant_id: string | null; winner_hook: string | null; next_step: string | null }
  variants: Variant[]
  usual: number | null
  followers_gained: number | null
  learned: string[]
  winner_post: null | { status: string; error: string | null; permalink: string | null }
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
export type PlaybookItem = { id: string; element_type: string; label: string; outcome: string; finding: string; tests: number }
export type Alert = { id: string; kind: string; message: string; context: Record<string, string> }
export type VerdictT = { id: string; test_id: string; call: string; confidence: string; explanation: string | null }
