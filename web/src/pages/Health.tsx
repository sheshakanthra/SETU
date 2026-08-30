import { useEffect, useState } from 'react'
import { fetchCameraHealth, type CameraHealth } from '../lib/api'

const REFRESH_MS = 10000

export default function HealthPage() {
  const [cameras, setCameras] = useState<CameraHealth[]>([])
  const [error, setError] = useState<string | null>(null)
  const [lastRefresh, setLastRefresh] = useState<Date | null>(null)

  useEffect(() => {
    function load() {
      fetchCameraHealth()
        .then((data) => {
          setCameras(data)
          setLastRefresh(new Date())
        })
        .catch((e) => setError(String(e)))
    }
    load()
    const id = setInterval(load, REFRESH_MS)
    return () => clearInterval(id)
  }, [])

  const reachableCount = cameras.filter((c) => c.reachable).length

  return (
    <div style={{ padding: 12, height: '100%', overflowY: 'auto', boxSizing: 'border-box' }}>
      <h2 style={{ margin: '0 0 4px' }}>
        Health <span style={{ fontSize: 13, fontWeight: 400, color: '#666' }}>({reachableCount}/{cameras.length} reachable)</span>
      </h2>
      {lastRefresh && (
        <p style={{ margin: '0 0 10px', fontSize: 12, color: '#888' }}>
          auto-refreshes every {REFRESH_MS / 1000}s — last refresh {lastRefresh.toLocaleTimeString()}
        </p>
      )}
      {error && <p style={{ color: 'crimson' }}>{error}</p>}

      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14 }}>
        <thead>
          <tr style={{ textAlign: 'left', borderBottom: '2px solid #ddd' }}>
            <th style={{ padding: '6px 8px' }}>Camera</th>
            <th style={{ padding: '6px 8px' }}>Reachable</th>
            <th style={{ padding: '6px 8px' }}>Last Checked</th>
            <th style={{ padding: '6px 8px' }}>Worker</th>
            <th style={{ padding: '6px 8px' }}>Frames</th>
            <th style={{ padding: '6px 8px' }}>Events</th>
            <th style={{ padding: '6px 8px' }}>Uptime</th>
          </tr>
        </thead>
        <tbody>
          {cameras.map((c) => (
            <tr key={c.camera_id} style={{ borderBottom: '1px solid #eee' }}>
              <td style={{ padding: '6px 8px' }}>
                #{c.camera_id} {c.camera_name}
              </td>
              <td style={{ padding: '6px 8px' }}>
                <span
                  style={{
                    display: 'inline-block',
                    padding: '2px 8px',
                    borderRadius: 4,
                    fontSize: 12,
                    fontWeight: 700,
                    color: '#000',
                    background: c.reachable ? '#22c55e' : c.reachable === false ? '#ef4444' : '#9ca3af',
                  }}
                >
                  {c.reachable ? 'REACHABLE' : c.reachable === false ? 'UNREACHABLE' : 'UNKNOWN'}
                </span>
              </td>
              <td style={{ padding: '6px 8px' }}>
                {c.last_checked_at ? new Date(c.last_checked_at).toLocaleTimeString() : '—'}
              </td>
              <td style={{ padding: '6px 8px' }}>
                {c.worker ? (
                  <span style={{ color: c.worker.running ? '#22c55e' : '#888' }}>
                    {c.worker.running ? `running (${c.worker.transport ?? '...'})` : 'stopped'}
                  </span>
                ) : (
                  '—'
                )}
              </td>
              <td style={{ padding: '6px 8px' }}>{c.worker?.frames_processed ?? '—'}</td>
              <td style={{ padding: '6px 8px' }}>{c.worker?.events_emitted ?? '—'}</td>
              <td style={{ padding: '6px 8px' }}>{c.worker?.uptime_sec != null ? `${Math.round(c.worker.uptime_sec)}s` : '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
