import { useEffect, useRef, useState } from 'react'
import { alertsWsUrl, fetchAlerts, type Alert } from '../lib/api'

export default function AlertsPage() {
  const [alerts, setAlerts] = useState<Alert[]>([])
  const [connected, setConnected] = useState(false)
  const [flashId, setFlashId] = useState<number | null>(null)
  const flashTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    fetchAlerts()
      .then(setAlerts)
      .catch(() => {})
  }, [])

  useEffect(() => {
    const ws = new WebSocket(alertsWsUrl())
    ws.onopen = () => setConnected(true)
    ws.onclose = () => setConnected(false)
    ws.onerror = () => setConnected(false)
    ws.onmessage = (event) => {
      const alert: Alert = JSON.parse(event.data)
      setAlerts((prev) => [alert, ...prev])
      setFlashId(alert.id)
      if (flashTimer.current) clearTimeout(flashTimer.current)
      flashTimer.current = setTimeout(() => setFlashId(null), 2500)
    }
    return () => ws.close()
  }, [])

  return (
    <div style={{ padding: 12, height: '100%', overflowY: 'auto', boxSizing: 'border-box' }}>
      <h2 style={{ margin: '0 0 8px', display: 'flex', alignItems: 'center', gap: 10 }}>
        Alerts
        <span style={{ fontSize: 12, fontWeight: 400, color: connected ? '#22c55e' : '#ef4444' }}>
          {connected ? '● live' : '● disconnected'}
        </span>
      </h2>

      {alerts.length === 0 && <p style={{ color: '#666' }}>No alerts yet.</p>}

      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14 }}>
        <thead>
          <tr style={{ textAlign: 'left', borderBottom: '2px solid #ddd' }}>
            <th style={{ padding: '6px 8px' }}>Plate</th>
            <th style={{ padding: '6px 8px' }}>Matched</th>
            <th style={{ padding: '6px 8px' }}>List</th>
            <th style={{ padding: '6px 8px' }}>FIR</th>
            <th style={{ padding: '6px 8px' }}>Camera</th>
            <th style={{ padding: '6px 8px' }}>Score</th>
            <th style={{ padding: '6px 8px' }}>Time</th>
          </tr>
        </thead>
        <tbody>
          {alerts.map((a) => (
            <tr
              key={a.id}
              style={{
                borderBottom: '1px solid #eee',
                background: a.id === flashId ? '#fecaca' : undefined,
                transition: 'background 1.5s ease',
              }}
            >
              <td style={{ padding: '6px 8px', fontWeight: 700 }}>{a.plate_text}</td>
              <td style={{ padding: '6px 8px' }}>{a.matched_plate}</td>
              <td style={{ padding: '6px 8px', textTransform: 'uppercase' }}>{a.list_type}</td>
              <td style={{ padding: '6px 8px' }}>{a.fir_no}</td>
              <td style={{ padding: '6px 8px' }}>#{a.camera_id}</td>
              <td style={{ padding: '6px 8px' }}>{(a.match_score * 100).toFixed(0)}%</td>
              <td style={{ padding: '6px 8px' }}>{new Date(a.created_at).toLocaleTimeString()}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
