import { useEffect, useRef, useState } from 'react'
import maplibregl, { Map as MapLibreMap, Marker, Popup } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { fetchCameras, type Camera } from '../lib/api'

const GUJARAT_CENTER: [number, number] = [71.1924, 22.2587]

function markerColor(cam: Camera): string {
  return cam.live_status ? '#22c55e' : '#9ca3af'
}

export default function MapPage() {
  const mapContainer = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<MapLibreMap | null>(null)
  const markersRef = useRef<Marker[]>([])
  const [cameras, setCameras] = useState<Camera[]>([])
  const [error, setError] = useState<string | null>(null)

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
    fetchCameras()
      .then(setCameras)
      .catch((e) => setError(String(e)))
  }, [])

  useEffect(() => {
    const map = mapRef.current
    if (!map) return

    markersRef.current.forEach((m) => m.remove())
    markersRef.current = []

    for (const cam of cameras) {
      const popupHtml = `
        <strong>${cam.name}</strong><br/>
        ${cam.location_raw ?? ''}<br/>
        codec: ${cam.codec ?? 'unknown'}<br/>
        ${cam.width && cam.height ? `${cam.width}x${cam.height}` : 'resolution unknown'}
        ${cam.fps ? ` @ ${cam.fps} fps` : ''}
      `
      const marker = new maplibregl.Marker({ color: markerColor(cam) })
        .setLngLat([cam.lng, cam.lat])
        .setPopup(new Popup({ offset: 12 }).setHTML(popupHtml))
        .addTo(map)
      markersRef.current.push(marker)
    }
  }, [cameras])

  return (
    <div style={{ display: 'flex', height: '100%', width: '100%' }}>
      <aside style={{ width: 280, overflowY: 'auto', borderRight: '1px solid #ddd', padding: 12 }}>
        <h2 style={{ margin: '0 0 8px' }}>Cameras ({cameras.length})</h2>
        {error && <p style={{ color: 'crimson' }}>{error}</p>}
        <ul style={{ listStyle: 'none', margin: 0, padding: 0 }}>
          {cameras.map((cam) => (
            <li
              key={cam.id}
              style={{ padding: '6px 4px', borderBottom: '1px solid #eee', cursor: 'pointer' }}
              onClick={() => mapRef.current?.flyTo({ center: [cam.lng, cam.lat], zoom: 13 })}
            >
              <span
                style={{
                  display: 'inline-block',
                  width: 8,
                  height: 8,
                  borderRadius: '50%',
                  background: markerColor(cam),
                  marginRight: 6,
                }}
              />
              {cam.name} — {cam.location_raw}
            </li>
          ))}
        </ul>
      </aside>
      <div ref={mapContainer} style={{ flex: 1 }} />
    </div>
  )
}
