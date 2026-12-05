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

// Upload a file to a signed URL with progress (Cloud Storage resumable uploads replace this in prod).
export function upload(url: string, file: File, onProgress: (pct: number) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('PUT', new URL(url).pathname + new URL(url).search)
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(Math.round((e.loaded / e.total) * 100))
    xhr.onload = () => (xhr.status < 300 ? resolve() : reject(new Error('Upload failed')))
    xhr.onerror = () => reject(new Error('Upload failed. Check your connection and try again.'))
    xhr.send(file)
  })
}

export type Me = {
  id: string
  display_name: string | null
  goal: 'grow' | 'sell' | 'brand'
  mode: 'explore' | 'stretch'
  onboarding: Record<string, string>
  instagram: null | { username: string; followers_count: number; trial_eligible: string }
}
export type Concept = { id: string; idea: string; status: string }
export type Slot = {
  id: string
  kind: string
  position: number
  instruction: string
  clip: null | { id: string; status: string; reject_reason: string | null }
}
export type Brief = { id: string; concept_id: string; format: string; mode: string; hooks: string[]; slots: Slot[] }
export type Variant = {
  id: string
  kind: string
  recipe: { hook_text: string; caption: string }
  render_path: string | null
  approved_at: string | null
  preview_url: string | null
  publish: null | { scheduled_for: string; status: string; as_trial: boolean; error: string | null }
}
export type TestT = { id: string; status: string; paused_reason: string | null; round_number: number; variants: Variant[] }
export type Alert = { id: string; kind: string; message: string; context: Record<string, string> }
export type VerdictT = { id: string; test_id: string; call: string; confidence: string; explanation: string | null }
