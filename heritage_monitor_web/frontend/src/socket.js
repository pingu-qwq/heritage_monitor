const WS_URL = `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/ws`

export function connectSocket(handlers) {
  console.log('[WS] Connecting to', WS_URL)
  const ws = new WebSocket(WS_URL)
  ws.binaryType = 'arraybuffer'

  ws.onopen = () => {
    console.log('[WS] Connected')
  }

  ws.onmessage = (event) => {
    // Binary frame: JPEG with embedded metadata
    if (event.data instanceof ArrayBuffer) {
      try {
        const bytes = new Uint8Array(event.data)
        const view = new DataView(bytes.buffer)
        const metaLen = view.getUint32(0)
        const metaBytes = bytes.slice(4, 4 + metaLen)
        const meta = JSON.parse(new TextDecoder().decode(metaBytes))
        const jpegBytes = bytes.slice(4 + metaLen)
        const blob = new Blob([jpegBytes], { type: 'image/jpeg' })
        const url = URL.createObjectURL(blob)
        handlers.onFrame?.({ ...meta, imageUrl: url })
      } catch (e) {
        console.warn('[WS] Binary parse error:', e)
      }
      return
    }

    // Text frame: JSON message
    try {
      const msg = JSON.parse(event.data)
      switch (msg.type) {
        case 'thermal_update': handlers.onThermal?.(msg.data); break
        case 'env_update': handlers.onEnv?.(msg.data); break
        case 'health_update': handlers.onHealth?.(msg.data); break
        case 'vision_update': handlers.onVision?.(msg.data); break
        case 'camera_frame': handlers.onFrame?.(msg.data); break
        case 'inspection_status': handlers.onStatus?.(msg); break
      }
    } catch (e) {
      console.warn('[WS] Parse error:', e)
    }
  }

  ws.onerror = (e) => {
    console.error('[WS] Error:', e)
  }

  ws.onclose = (e) => {
    console.log('[WS] Closed, reconnecting in 3s...')
    setTimeout(() => connectSocket(handlers), 3000)
  }

  return ws
}

export function sendMessage(ws, data) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(data))
  }
}
