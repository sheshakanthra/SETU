import { useEffect, useState } from 'react'
import { fetchAuditLog, verifyAuditChain, type AuditEntry, type AuditVerifyResult } from '../lib/api'

export default function AuditPage() {
  const [entries, setEntries] = useState<AuditEntry[]>([])
  const [error, setError] = useState<string | null>(null)
  const [verifyResult, setVerifyResult] = useState<AuditVerifyResult | null>(null)
  const [verifying, setVerifying] = useState(false)

  function load() {
    fetchAuditLog()
      .then(setEntries)
      .catch((e) => setError(String(e)))
  }

  useEffect(() => {
    load()
  }, [])

  async function runVerify() {
    setVerifying(true)
    setVerifyResult(null)
    try {
      setVerifyResult(await verifyAuditChain())
    } catch (e) {
      setError(String(e))
    } finally {
      setVerifying(false)
    }
  }

  return (
    <div style={{ padding: 12, height: '100%', overflowY: 'auto', boxSizing: 'border-box' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 10 }}>
        <h2 style={{ margin: 0 }}>Audit Log</h2>
        <button onClick={runVerify} disabled={verifying}>
          {verifying ? 'Verifying…' : 'Verify Chain'}
        </button>
        <button onClick={load}>Refresh</button>
        {verifyResult && (
          <span
            style={{
              padding: '3px 10px',
              borderRadius: 4,
              fontWeight: 700,
              fontSize: 13,
              color: '#000',
              background: verifyResult.valid ? '#22c55e' : '#ef4444',
            }}
          >
            {verifyResult.valid
              ? `✓ valid — ${verifyResult.checked} entries checked`
              : `✗ broken at seq ${verifyResult.broken_at}`}
          </span>
        )}
      </div>
      {error && <p style={{ color: 'crimson' }}>{error}</p>}

      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
        <thead>
          <tr style={{ textAlign: 'left', borderBottom: '2px solid #ddd' }}>
            <th style={{ padding: '6px 8px' }}>Seq</th>
            <th style={{ padding: '6px 8px' }}>Time</th>
            <th style={{ padding: '6px 8px' }}>Action</th>
            <th style={{ padding: '6px 8px' }}>Detail</th>
            <th style={{ padding: '6px 8px' }}>Hash</th>
          </tr>
        </thead>
        <tbody>
          {entries.map((e) => (
            <tr key={e.seq} style={{ borderBottom: '1px solid #eee' }}>
              <td style={{ padding: '6px 8px' }}>{e.seq}</td>
              <td style={{ padding: '6px 8px' }}>{new Date(e.ts).toLocaleString()}</td>
              <td style={{ padding: '6px 8px', fontWeight: 700 }}>{e.action}</td>
              <td style={{ padding: '6px 8px', fontFamily: 'monospace', fontSize: 12 }}>
                {JSON.stringify(e.detail)}
              </td>
              <td style={{ padding: '6px 8px', fontFamily: 'monospace', fontSize: 11, color: '#888' }}>
                {e.payload_hash.slice(0, 10)}…
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {entries.length === 0 && <p style={{ color: '#666' }}>No audit entries yet.</p>}
    </div>
  )
}
