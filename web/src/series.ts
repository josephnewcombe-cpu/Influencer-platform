import type { Goal, Series } from './api'

export const GOALS: Record<Goal, { label: string; note: string }> = {
  grow: { label: 'Grow', note: 'Judged on shares, with hooks that reach new viewers.' },
  sell: { label: 'Sell', note: 'Judged on saves, with openings that lead with the problem you solve.' },
  brand: { label: 'Brand deals', note: 'Judged on watch time, to show brands you carry a message.' },
}

/** One line on what a series is aiming at and where it stands. */
export function seriesMeta(s: Series): string {
  const parts = [GOALS[s.goal]?.label ?? s.goal, s.mode === 'stretch' ? 'building on a winner' : 'exploring']
  if (s.status === 'paused') parts.push('paused')
  if (s.status === 'wrapped') parts.push('wrapped up')
  return parts.join(' · ')
}
