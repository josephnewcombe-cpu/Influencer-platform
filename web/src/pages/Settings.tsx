import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, setCreatorId, type Me } from '../api'
import { ErrorText, Shell } from '../shared'

const GOAL: Record<string, string> = { grow: 'Grow', sell: 'Sell', brand: 'Brand deals' }

export function Settings({ me, reloadMe }: { me: Me; reloadMe: () => void }) {
  const nav = useNavigate()
  const [confirm, setConfirm] = useState(false)
  const [confirmRestart, setConfirmRestart] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const ig = me.instagram
  return (
    <Shell title="Settings" back="/">
      <section className="card flex flex-col gap-2">
        <p className="font-bold">Instagram</p>
        {ig ? (
          <>
            <p>@{ig.username}</p>
            {ig.followers_count != null && <p className="hint">{ig.followers_count.toLocaleString()} followers</p>}
            <p className="hint">
              {ig.trial_eligible === 'yes'
                ? 'Trial reels work on this account.'
                : ig.trial_eligible === 'no'
                  ? `Instagram refused trial reels for this account. It needs at least ${me.trial_min_followers} followers.`
                  : `Trial reels need at least ${me.trial_min_followers} followers. We find out for sure on your first test.`}
            </p>
          </>
        ) : (
          <p className="hint">Not connected.</p>
        )}
      </section>
      <section className="card flex flex-col gap-2">
        <p className="font-bold">Goal for new series</p>
        <p>{GOAL[me.goal] ?? me.goal}</p>
        <p className="hint">Each series keeps its own goal. Change it from the series page.</p>
      </section>
      <section className="card flex flex-col gap-3">
        <p className="font-bold">Start again</p>
        <p className="hint">
          Answer the setup questions again and start a fresh series. Your current series are wrapped up, with their results and learnings
          kept. Tests already scheduled still post.
        </p>
        <button
          type="button"
          className={confirmRestart ? 'btn btn-wide' : 'btn-ghost btn-wide'}
          onClick={async () => {
            if (!confirmRestart) return setConfirmRestart(true)
            try {
              await api('/me/start-again', { method: 'POST' })
              nav('/')
              reloadMe()
            } catch (e) {
              setError((e as Error).message)
            }
          }}
        >
          {confirmRestart ? 'Yes, start again' : 'Start again'}
        </button>
        {confirmRestart && (
          <button type="button" className="link-quiet self-center" onClick={() => setConfirmRestart(false)}>
            Keep things as they are
          </button>
        )}
      </section>
      <section className="card flex flex-col gap-3">
        <p className="font-bold">Delete your data</p>
        <p className="hint">
          Disconnects Instagram and deletes your account, clips, tests and results from our servers. Posts already on Instagram stay there.
          This can't be undone.
        </p>
        <button
          type="button"
          className={confirm ? 'btn btn-danger btn-wide' : 'btn-ghost btn-wide'}
          onClick={async () => {
            if (!confirm) return setConfirm(true)
            try {
              await api('/me', { method: 'DELETE' })
              setCreatorId(null)
              reloadMe()
            } catch (e) {
              setError((e as Error).message)
            }
          }}
        >
          {confirm ? 'Yes, delete everything' : 'Delete my data'}
        </button>
        {confirm && (
          <button type="button" className="link-quiet self-center" onClick={() => setConfirm(false)}>
            Keep my data
          </button>
        )}
        <ErrorText error={error} />
      </section>
    </Shell>
  )
}
