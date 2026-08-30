import { useState } from 'react'
import MapPage from './pages/Map'
import WallPage from './pages/Wall'
import AlertsPage from './pages/Alerts'
import SearchPage from './pages/Search'

type Tab = 'map' | 'wall' | 'alerts' | 'search'

export default function App() {
  const [tab, setTab] = useState<Tab>('map')
  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100vh', width: '100vw' }}>
      <nav style={{ display: 'flex', gap: 8, padding: 8, borderBottom: '1px solid #ddd', flex: '0 0 auto' }}>
        <button onClick={() => setTab('map')} disabled={tab === 'map'}>
          Map
        </button>
        <button onClick={() => setTab('wall')} disabled={tab === 'wall'}>
          Video Wall
        </button>
        <button onClick={() => setTab('alerts')} disabled={tab === 'alerts'}>
          Alerts
        </button>
        <button onClick={() => setTab('search')} disabled={tab === 'search'}>
          Search
        </button>
      </nav>
      <div style={{ flex: '1 1 auto', minHeight: 0 }}>
        {tab === 'map' && <MapPage />}
        {tab === 'wall' && <WallPage />}
        {tab === 'alerts' && <AlertsPage />}
        {tab === 'search' && <SearchPage />}
      </div>
    </div>
  )
}
