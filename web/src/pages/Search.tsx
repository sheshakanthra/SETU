import { useEffect, useRef, useState } from 'react'
import maplibregl, { Map as MapLibreMap, Marker, Popup } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { API_BASE_URL, fetchPlatesSeen, fetchRoute, type Hop, type PlateSeen } from '../lib/api'

const GUJARAT_CENTER: [number, number] = [71.1924, 22.2587]

export default function SearchPage() {
  const mapContainer = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<MapLibreMap | null>(null)
  const markersRef = useRef<Marker[]>([])

  const [plate, setPlate] = useState('')
  const [fromTs, setFromTs] = useState('')
  const [toTs, setToTs] = useState('')
  const [platesSeen, setPlatesSeen] = useState<PlateSeen[]>([])
  const [hops, setHops] = useState<Hop[]>([])
  const [searched, setSearched] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (mapRef.current || !mapContainer.current) return
    mapRef.current = new maplibregl.Map({
      container: mapContainer.current,
      style: 'https://demotiles.maplibre.org/style.json',
      center: GUJARAT_CENTER,
      zoom: 6.5,
    })
    mapRef.current.addControl(new maplibregl.NavigationControl(), 'top-right')
  }, [])

  useEffect(() => {
    fetchPlatesSeen()
      .then(setPlatesSeen)
      .catch(() => {})
  }, [])

  async function runSearch() {
    if (!plate.trim()) return
    setLoading(true)
    setError(null)
    setSearched(true)
    try {
      const res = await fetchRoute(plate.trim(), fromTs || undefined, toTs || undefined)
      setHops(res.hops)
    } catch (e) {
      setError(String(e))
      setHops([])
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    const map = mapRef.current
    if (!map) return

    markersRef.current.forEach((m) => m.remove())
    markersRef.current = []
    for (const id of ['route-solid', 'route-gap']) {
      if (map.getLayer(id)) map.removeLayer(id)
      if (map.getSource(id)) map.removeSource(id)
    }
    if (hops.length === 0) return

    const solidFeatures: GeoJSON.Feature[] = []
    const gapFeatures: GeoJSON.Feature[] = []
    for (let i = 1; i < hops.length; i++) {
      const a = hops[i - 1]
      const b = hops[i]
      const feature: GeoJSON.Feature = {
        type: 'Feature',
        properties: {},
        geometry: { type: 'LineString', coordinates: [[a.lng, a.lat], [b.lng, b.lat]] },
      }
      ;(b.gap_before ? gapFeatures : solidFeatures).push(feature)
    }

    map.addSource('route-solid', { type: 'geojson', data: { type: 'FeatureCollection', features: solidFeatures } })
    map.addLayer({
      id: 'route-solid',
      type: 'line',
      source: 'route-solid',
      paint: { 'line-color': '#3b82f6', 'line-width': 3 },
    })

    map.addSource('route-gap', { type: 'geojson', data: { type: 'FeatureCollection', features: gapFeatures } })
    map.addLayer({
      id: 'route-gap',
      type: 'line',
      source: 'route-gap',
      paint: { 'line-color': '#f59e0b', 'line-width': 3, 'line-dasharray': [2, 2] },
    })

    hops.forEach((hop, idx) => {
      const el = document.createElement('div')
      el.textContent = String(idx + 1)
      Object.assign(el.style, {
        background: hop.cloned_suspect ? '#ef4444' : '#2563eb',
        color: '#fff',
        borderRadius: '50%',
        width: '26px',
        height: '26px',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        fontSize: '12px',
        fontWeight: '700',
        border: '2px solid #fff',
        boxShadow: '0 0 3px rgba(0,0,0,0.6)',
      })

      const popupHtml = `
        <strong>${hop.camera_name}</strong><br/>
        ${new Date(hop.ts_first).toLocaleString()}<br/>
        plate: ${hop.plate_text} (${hop.match_type}, ${(hop.match_score * 100).toFixed(0)}%)<br/>
        ocr conf: ${(hop.plate_conf * 100).toFixed(0)}%
        ${hop.cloned_suspect ? '<br/><strong style="color:#ef4444">⚠ suspected cloned plate</strong>' : ''}
        ${hop.gap_before ? '<br/><strong style="color:#f59e0b">⚠ gap before this hop</strong>' : ''}
      `

      const marker = new maplibregl.Marker({ element: el })
        .setLngLat([hop.lng, hop.lat])
        .setPopup(new Popup({ offset: 16 }).setHTML(popupHtml))
        .addTo(map)
      markersRef.current.push(marker)
    })

    const bounds = new maplibregl.LngLatBounds()
    hops.forEach((h) => bounds.extend([h.lng, h.lat]))
    map.fitBounds(bounds, { padding: 60, maxZoom: 13 })
  }, [hops])

  return (
    <div style={{ display: 'flex', height: '100%', width: '100%', flexDirection: 'column' }}>
      <div
        style={{
          padding: 10,
          borderBottom: '1px solid #ddd',
          display: 'flex',
          gap: 8,
          alignItems: 'center',
          flexWrap: 'wrap',
        }}
      >
        <input
          list="plates-seen"
          value={plate}
          onChange={(e) => setPlate(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && runSearch()}
          placeholder="Plate (e.g. B33773)"
          style={{ padding: 4, minWidth: 180 }}
        />
        <datalist id="plates-seen">
          {platesSeen.map((p) => (
            <option key={p.plate_text} value={p.plate_text}>
              {p.plate_text} — {p.event_count} reads
            </option>
          ))}
        </datalist>
        <input type="datetime-local" value={fromTs} onChange={(e) => setFromTs(e.target.value)} />
        <span>to</span>
        <input type="datetime-local" value={toTs} onChange={(e) => setToTs(e.target.value)} />
        <button onClick={runSearch} disabled={loading}>
          {loading ? 'Searching…' : 'Search'}
        </button>
        {error && <span style={{ color: 'crimson' }}>{error}</span>}
        {searched && !error && !loading && (
          <span style={{ color: '#666' }}>{hops.length} hop(s)</span>
        )}
        <span style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
          <a href={`${API_BASE_URL}/report.csv`}>Download CSV</a>
          <a href={`${API_BASE_URL}/report.pdf`}>Download PDF</a>
        </span>
      </div>

      <div style={{ flex: '1 1 auto', minHeight: 0, display: 'flex' }}>
        <div ref={mapContainer} style={{ flex: 1 }} />
      </div>

      {hops.length > 0 && (
        <div style={{ borderTop: '1px solid #ddd', padding: 8, overflowX: 'auto', display: 'flex', gap: 8 }}>
          {hops.map((hop, idx) => (
            <div
              key={hop.event_id}
              style={{
                flex: '0 0 auto',
                padding: '6px 10px',
                borderRadius: 6,
                background: hop.cloned_suspect ? '#fee2e2' : '#f1f5f9',
                border: hop.gap_before ? '1px dashed #f59e0b' : '1px solid #ddd',
                fontSize: 12,
                minWidth: 150,
              }}
            >
              <div style={{ fontWeight: 700 }}>
                #{idx + 1} {hop.camera_name}
              </div>
              <div>{new Date(hop.ts_first).toLocaleTimeString()}</div>
              <div>
                {hop.match_type} · {(hop.match_score * 100).toFixed(0)}%
              </div>
              {hop.cloned_suspect && <div style={{ color: '#ef4444' }}>⚠ cloned suspect</div>}
              {hop.gap_before && <div style={{ color: '#f59e0b' }}>⚠ gap before</div>}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
