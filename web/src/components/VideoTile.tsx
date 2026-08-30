import { useEffect, useRef, useState } from 'react'
import Hls from 'hls.js'
import { hlsUrl, type Camera } from '../lib/api'

type Status = 'connecting' | 'live' | 'reconnecting' | 'hls-fallback' | 'error'

// Feeds may drop and reconnect, and post-connect GOP bursts / decode warnings
// at join are normal — never fatal, just back off and retry.
const BACKOFF_STEPS_MS = [2000, 4000, 8000, 16000, 30000]

const BADGES: Record<Status, { text: string; color: string }> = {
  connecting: { text: 'CONNECTING', color: '#f59e0b' },
  reconnecting: { text: 'RECONNECTING', color: '#f59e0b' },
  live: { text: 'LIVE', color: '#22c55e' },
  'hls-fallback': { text: 'LIVE (HLS)', color: '#3b82f6' },
  error: { text: 'OFFLINE', color: '#ef4444' },
}

export default function VideoTile({ camera }: { camera: Camera }) {
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const [status, setStatus] = useState<Status>('connecting')

  const pcRef = useRef<RTCPeerConnection | null>(null)
  const whepResourceRef = useRef<string | null>(null)
  const hlsRef = useRef<Hls | null>(null)
  const attemptRef = useRef(0)
  const cancelledRef = useRef(false)
  const retryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    cancelledRef.current = false
    connectWhep()
    return () => {
      cancelledRef.current = true
      if (retryTimerRef.current) clearTimeout(retryTimerRef.current)
      teardownWhep()
      teardownHls()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [camera.id])

  function teardownWhep() {
    if (pcRef.current) {
      pcRef.current.onconnectionstatechange = null
      pcRef.current.close()
      pcRef.current = null
    }
    if (whepResourceRef.current) {
      fetch(whepResourceRef.current, { method: 'DELETE' }).catch(() => {})
      whepResourceRef.current = null
    }
  }

  function teardownHls() {
    if (hlsRef.current) {
      hlsRef.current.destroy()
      hlsRef.current = null
    }
    if (videoRef.current) {
      videoRef.current.removeAttribute('src')
    }
  }

  async function connectWhep() {
    const video = videoRef.current
    if (!camera.whep_url || !video) {
      startHlsFallback()
      return
    }
    setStatus((s) => (s === 'live' || s === 'hls-fallback' ? 'reconnecting' : 'connecting'))
    try {
      const pc = new RTCPeerConnection()
      pc.addTransceiver('video', { direction: 'recvonly' })
      pc.ontrack = (event) => {
        video.srcObject = event.streams[0]
      }
      pc.onconnectionstatechange = () => {
        if (cancelledRef.current) return
        if (pc.connectionState === 'connected') {
          attemptRef.current = 0
          setStatus('live')
        } else if (pc.connectionState === 'failed' || pc.connectionState === 'disconnected') {
          scheduleRetry()
        }
      }

      const offer = await pc.createOffer()
      await pc.setLocalDescription(offer)

      const res = await fetch(camera.whep_url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/sdp' },
        body: offer.sdp,
      })
      if (!res.ok) throw new Error(`WHEP POST failed: ${res.status}`)

      whepResourceRef.current = res.headers.get('Location')
      const answerSdp = await res.text()
      await pc.setRemoteDescription({ type: 'answer', sdp: answerSdp })
      pcRef.current = pc
    } catch {
      if (!cancelledRef.current) startHlsFallback()
    }
  }

  function scheduleRetry() {
    if (cancelledRef.current) return
    teardownWhep()
    setStatus('reconnecting')
    const delay = BACKOFF_STEPS_MS[Math.min(attemptRef.current, BACKOFF_STEPS_MS.length - 1)]
    attemptRef.current += 1
    retryTimerRef.current = setTimeout(() => {
      if (!cancelledRef.current) connectWhep()
    }, delay)
  }

  function startHlsFallback() {
    const video = videoRef.current
    const url = hlsUrl(camera)
    if (!video || !url) {
      setStatus('error')
      return
    }
    setStatus('hls-fallback')
    if (video.canPlayType('application/vnd.apple.mpegurl')) {
      video.src = url
      video.play().catch(() => {})
      return
    }
    if (Hls.isSupported()) {
      const hls = new Hls()
      hls.loadSource(url)
      hls.attachMedia(video)
      hls.on(Hls.Events.ERROR, (_evt, data) => {
        if (data.fatal) setStatus('error')
      })
      hlsRef.current = hls
    } else {
      setStatus('error')
    }
  }

  const badge = BADGES[status]

  return (
    <div style={{ position: 'relative', background: '#000', aspectRatio: '16 / 9', overflow: 'hidden', borderRadius: 6 }}>
      <video
        ref={videoRef}
        autoPlay
        muted
        playsInline
        style={{ width: '100%', height: '100%', objectFit: 'cover' }}
      />
      <div
        style={{
          position: 'absolute',
          top: 6,
          left: 6,
          background: 'rgba(0,0,0,0.65)',
          color: '#fff',
          padding: '2px 8px',
          borderRadius: 4,
          fontSize: 12,
          maxWidth: '80%',
        }}
      >
        {camera.name} — {camera.location_raw}
      </div>
      <div
        style={{
          position: 'absolute',
          top: 6,
          right: 6,
          background: badge.color,
          color: '#000',
          padding: '2px 8px',
          borderRadius: 4,
          fontSize: 11,
          fontWeight: 700,
        }}
      >
        {badge.text}
      </div>
    </div>
  )
}
