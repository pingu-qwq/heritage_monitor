import { defineStore } from 'pinia'
import { ref } from 'vue'
import { connectSocket, sendMessage } from './socket.js'

export const useInspectionStore = defineStore('inspection', () => {
  const activeSession = ref(null)
  const paused = ref(false)
  const pausedElapsed = ref(0)
  const startTime = ref(null)
  const socket = ref(null)

  // Latest sensor data for real-time display
  const latestThermal = ref(null)
  const latestEnv = ref(null)
  const latestHealth = ref(null)
  const latestVision = ref(null)
  const latestFrame = ref(null)

  // Track blob URLs for cleanup
  let _prevFrameUrl = null

  function initSocket() {
    socket.value = connectSocket({
      onThermal: (data) => {
        if (!paused.value) latestThermal.value = data
      },
      onEnv: (data) => {
        if (!paused.value) latestEnv.value = data
      },
      onHealth: (data) => {
        if (!paused.value) latestHealth.value = data
      },
      onVision: (data) => {
        if (!paused.value) latestVision.value = data
      },
      onFrame: (data) => {
        if (!paused.value) {
          // Revoke old blob URL to prevent memory leak
          if (_prevFrameUrl) URL.revokeObjectURL(_prevFrameUrl)
          _prevFrameUrl = data.imageUrl
          latestFrame.value = data
        }
      },
      onStatus: async (data) => {
        if (data.active && data.session_id) {
          // Fetch full session details from API
          try {
            const res = await fetch(`/api/inspections/${data.session_id}`)
            const session = await res.json()
            activeSession.value = {
              session_id: session.id,
              building_id: session.building_id,
              building_name: session.building_name,
              start_time: Date.now(),
              elapsed: 0,
            }
            startTime.value = Date.now()
          } catch {
            activeSession.value = data
          }
        } else {
          activeSession.value = null
        }
      },
    })
  }

  async function startInspection(buildingId, buildingName) {
    const res = await fetch('/api/inspections/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ building_id: buildingId }),
    })
    const session = await res.json()
    activeSession.value = {
      session_id: session.id,
      building_id: buildingId,
      building_name: buildingName,
      start_time: Date.now(),
      elapsed: 0,
    }
    startTime.value = Date.now()
    paused.value = false
    pausedElapsed.value = 0
    if (socket.value && socket.value.readyState === WebSocket.OPEN) {
      sendMessage(socket.value, { type: 'start_inspection', building_id: buildingId })
    }
    return session
  }

  function stopInspection() {
    if (socket.value && socket.value.readyState === WebSocket.OPEN) {
      sendMessage(socket.value, { type: 'stop_inspection' })
    }
    if (activeSession.value) {
      fetch(`/api/inspections/${activeSession.value.session_id}/stop`, { method: 'POST' })
    }
    if (_prevFrameUrl) { URL.revokeObjectURL(_prevFrameUrl); _prevFrameUrl = null }
    activeSession.value = null
    startTime.value = null
    paused.value = false
    latestThermal.value = null
    latestEnv.value = null
    latestHealth.value = null
    latestVision.value = null
    latestFrame.value = null
  }

  async function forceStop(sessionId) {
    try {
      await fetch(`/api/inspections/${sessionId}/stop`, { method: 'POST' })
    } catch { /* ignore */ }
    if (_prevFrameUrl) { URL.revokeObjectURL(_prevFrameUrl); _prevFrameUrl = null }
    activeSession.value = null
    startTime.value = null
    latestThermal.value = null
    latestEnv.value = null
    latestHealth.value = null
    latestVision.value = null
    latestFrame.value = null
  }

  function togglePause() {
    paused.value = !paused.value
    if (paused.value) {
      pausedElapsed.value = Math.floor((Date.now() - startTime.value) / 1000)
    } else {
      startTime.value = Date.now() - pausedElapsed.value * 1000
    }
  }

  return {
    activeSession, paused, pausedElapsed, startTime,
    latestThermal, latestEnv, latestHealth, latestVision, latestFrame,
    initSocket, startInspection, stopInspection, forceStop, togglePause,
  }
})
