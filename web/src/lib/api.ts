export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL as string
export const INGEST_BASE_URL = import.meta.env.VITE_INGEST_BASE_URL as string

export interface Camera {
  id: number
  ext_ref: string | null
  department_id: number | null
  name: string
  location_raw: string | null
  lat: number
  lng: number
  geocoded: boolean
  camera_type: string | null
  vendor: string | null
  codec: string | null
  protocol: string | null
  rtsp_url: string | null
  whep_url: string | null
  hls_url: string | null
  width: number | null
  height: number | null
  fps: number | null
  bitrate_kbps: number | null
  live_status: boolean | null
  status: string | null
}

export async function fetchCameras(): Promise<Camera[]> {
  const res = await fetch(`${API_BASE_URL}/cameras`)
  if (!res.ok) throw new Error(`GET /cameras failed: ${res.status}`)
  return res.json()
}

export function hlsUrl(camera: Camera): string | null {
  return camera.hls_url ? `${INGEST_BASE_URL}${camera.hls_url}` : null
}

export interface Alert {
  id: number
  event_id: number
  camera_id: number
  plate_text: string
  matched_plate: string
  list_type: string | null
  fir_no: string | null
  match_score: number
  created_at: string
}

export async function fetchAlerts(): Promise<Alert[]> {
  const res = await fetch(`${API_BASE_URL}/alerts`)
  if (!res.ok) throw new Error(`GET /alerts failed: ${res.status}`)
  return res.json()
}

export function alertsWsUrl(): string {
  return `${API_BASE_URL.replace(/^http/, 'ws')}/ws/alerts`
}

export interface Hop {
  event_id: number
  camera_id: number
  camera_name: string
  lat: number
  lng: number
  ts_first: string
  plate_text: string
  plate_conf: number
  match_type: 'exact' | 'fuzzy'
  match_score: number
  cloned_suspect: boolean
  gap_before: boolean
}

export interface RouteResponse {
  plate_query: string
  hop_count: number
  hops: Hop[]
  polyline: [number, number][]
}

export interface PlateSeen {
  plate_text: string
  event_count: number
  last_seen: string
}

export async function fetchPlatesSeen(): Promise<PlateSeen[]> {
  const res = await fetch(`${API_BASE_URL}/route/plates-seen`)
  if (!res.ok) throw new Error(`GET /route/plates-seen failed: ${res.status}`)
  return res.json()
}

export async function fetchRoute(plate: string, from?: string, to?: string): Promise<RouteResponse> {
  const params = new URLSearchParams({ plate })
  if (from) params.set('from', new Date(from).toISOString())
  if (to) params.set('to', new Date(to).toISOString())
  const res = await fetch(`${API_BASE_URL}/route?${params.toString()}`)
  if (!res.ok) throw new Error(`GET /route failed: ${res.status}`)
  return res.json()
}

export interface WorkerStats {
  running: boolean
  transport: string | null
  frames_processed: number
  events_emitted: number
  uptime_sec: number | null
}

export interface CameraHealth {
  camera_id: number
  camera_name: string
  reachable: boolean | null
  last_checked_at: string | null
  worker: WorkerStats | null
}

export async function fetchCameraHealth(): Promise<CameraHealth[]> {
  const res = await fetch(`${API_BASE_URL}/health/cameras`)
  if (!res.ok) throw new Error(`GET /health/cameras failed: ${res.status}`)
  return res.json()
}

export interface AuditEntry {
  seq: number
  ts: string
  action: string
  detail: Record<string, unknown>
  prev_hash: string | null
  payload_hash: string
}

export async function fetchAuditLog(): Promise<AuditEntry[]> {
  const res = await fetch(`${API_BASE_URL}/audit`)
  if (!res.ok) throw new Error(`GET /audit failed: ${res.status}`)
  return res.json()
}

export interface AuditVerifyResult {
  valid: boolean
  checked: number
  broken_at: number | null
}

export async function verifyAuditChain(): Promise<AuditVerifyResult> {
  const res = await fetch(`${API_BASE_URL}/audit/verify`)
  if (!res.ok) throw new Error(`GET /audit/verify failed: ${res.status}`)
  return res.json()
}
