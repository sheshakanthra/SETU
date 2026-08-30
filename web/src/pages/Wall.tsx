import { useEffect, useState } from 'react'
import { fetchCameras, type Camera } from '../lib/api'
import VideoTile from '../components/VideoTile'

// H.264 cameras — lightest to decode, most reliable in-browser default set.
const DEFAULT_WALL_EXT_REFS = ['13', '14', '15', '16', '29']

export default function WallPage() {
  const [cameras, setCameras] = useState<Camera[]>([])
  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    fetchCameras()
      .then((cams) => {
        setCameras(cams)
        const defaults = DEFAULT_WALL_EXT_REFS
          .map((ref) => cams.find((c) => c.ext_ref === ref))
          .filter((c): c is Camera => !!c)
        setSelectedIds(defaults.map((c) => c.id))
      })
      .catch((e) => setError(String(e)))
  }, [])

  const selected = selectedIds
    .map((id) => cameras.find((c) => c.id === id))
    .filter((c): c is Camera => !!c)
  const available = cameras.filter((c) => !selectedIds.includes(c.id))

  return (
    <div style={{ padding: 12, height: '100%', boxSizing: 'border-box', overflowY: 'auto' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 12 }}>
        <h2 style={{ margin: 0 }}>Video Wall</h2>
        <select
          value=""
          onChange={(e) => {
            const id = Number(e.target.value)
            if (id) setSelectedIds((ids) => [...ids, id])
          }}
        >
          <option value="">+ add camera…</option>
          {available.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name} — {c.location_raw}
            </option>
          ))}
        </select>
      </div>
      {error && <p style={{ color: 'crimson' }}>{error}</p>}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 10 }}>
        {selected.map((cam) => (
          <VideoTile key={cam.id} camera={cam} />
        ))}
      </div>
    </div>
  )
}
