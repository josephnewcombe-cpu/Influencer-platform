import { useCallback, useEffect, useState } from 'react'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { api, getCreatorId, setCreatorId, type Me } from './api'
import { BriefPage } from './pages/Brief'
import { ConceptPage } from './pages/Concept'
import { Home } from './pages/Home'
import { NewSeriesPage, SeriesPage } from './pages/Series'
import { Settings } from './pages/Settings'
import { Connect, Onboarding, Welcome } from './pages/Start'
import { TestPage } from './pages/Test'

function Root() {
  const [me, setMe] = useState<Me | null | 'none'>(null)
  const loadMe = useCallback(() => {
    if (!getCreatorId()) return setMe('none')
    api<Me>('/me').then(setMe, () => {
      setCreatorId(null)
      setMe('none')
    })
  }, [])
  useEffect(loadMe, [loadMe])

  if (me === null) return null
  if (me === 'none') return <Welcome onDone={loadMe} />
  if (!me.onboarding?.viewer) return <Onboarding onDone={loadMe} />
  if (!me.instagram) return <Connect minFollowers={me.trial_min_followers} />
  return (
    <Routes>
      <Route path="/" element={<Home me={me} />} />
      <Route path="/settings" element={<Settings me={me} reloadMe={loadMe} />} />
      <Route path="/series/new" element={<NewSeriesPage me={me} />} />
      <Route path="/series/:id" element={<SeriesPage />} />
      <Route path="/concepts/:id" element={<ConceptPage />} />
      <Route path="/briefs/:id" element={<BriefPage />} />
      <Route path="/tests/:id" element={<TestPage />} />
    </Routes>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <Root />
    </BrowserRouter>
  )
}
