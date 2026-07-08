<script setup>
import { ref, watch, onMounted, onUnmounted, computed } from 'vue'
import { useInspectionStore } from '../store.js'

const CONFIDENCE_THRESHOLD = 0.7

const store = useInspectionStore()
const canvas = ref(null)
const detections = ref([])
const filteredDetections = computed(() => detections.value.filter(d => d.conf >= CONFIDENCE_THRESHOLD))

// Double-buffered images to prevent flickering during frame transitions
let frontImage = null
let backImage = null
let rafId = null
let pendingRender = false

function scheduleRender() {
  if (pendingRender) return
  pendingRender = true
  rafId = requestAnimationFrame(() => {
    pendingRender = false
    doRender()
  })
}

function doRender() {
  const cvs = canvas.value
  if (!cvs) return
  const ctx = cvs.getContext('2d')
  const w = 640, h = 480

  if (frontImage && frontImage.complete && frontImage.naturalWidth > 0) {
    ctx.drawImage(frontImage, 0, 0, w, h)
  } else {
    ctx.fillStyle = '#0a0f14'; ctx.fillRect(0, 0, w, h)
    ctx.strokeStyle = 'rgba(34, 68, 102, 0.15)'; ctx.lineWidth = 1
    for (let x = 0; x < w; x += 40) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke() }
    for (let y = 0; y < h; y += 40) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke() }
    ctx.strokeStyle = 'rgba(85, 102, 119, 0.4)'
    ctx.beginPath(); ctx.moveTo(w / 2, h / 2 - 20); ctx.lineTo(w / 2, h / 2 + 20)
    ctx.moveTo(w / 2 - 20, h / 2); ctx.lineTo(w / 2 + 20, h / 2); ctx.stroke()
  }

  const dets = filteredDetections.value || []
  if (dets.length === 0) {
    ctx.fillStyle = '#556677'; ctx.font = '15px Consolas, monospace'
    ctx.textAlign = 'center'
    ctx.fillText(frontImage ? 'AI 推理运行中 | 未检测到病害' : '等待视频数据...', w / 2, h - 30)
    ctx.fillText(`画面分辨率 ${w}x${h}`, w / 2, h - 10)
    ctx.textAlign = 'start'
  } else {
    // 板端 JPEG 已画好检测框，前端不再重复绘制
    ctx.fillStyle = '#22c55e'; ctx.font = '13px Consolas, monospace'
    ctx.textAlign = 'right'; ctx.fillText(`${dets.length} 个检测目标`, w - 12, h - 10)
    ctx.textAlign = 'start'
  }
}

// Load image from blob URL into back buffer
function loadFrame(url) {
  if (!backImage) {
    backImage = new Image()
    backImage.onload = () => {
      const tmp = frontImage
      frontImage = backImage
      backImage = tmp
      scheduleRender()
    }
  }
  backImage.src = url
}

// Watch for new JPEG frames (binary WebSocket)
watch(() => store.latestFrame, (data) => {
  if (!data) return
  if (data.detections) {
    detections.value = data.detections
  }
  if (data.imageUrl) {
    loadFrame(data.imageUrl)
  }
  scheduleRender()
})

// Watch for vision updates (detection results without image, from data port)
watch(() => store.latestVision, (data) => {
  if (!data?.detections) return
  detections.value = data.detections
  scheduleRender()
})

onMounted(() => {
  if (canvas.value) {
    canvas.value.width = 640
    canvas.value.height = 480
  }
  doRender()
})

onUnmounted(() => {
  if (rafId) cancelAnimationFrame(rafId)
  if (backImage) backImage.onload = null
  frontImage = null
  backImage = null
})
</script>

<template>
  <div class="panel" id="panel-camera">
    <div class="panel-header">Camera</div>
    <div class="panel-body" id="camera-body">
      <canvas ref="canvas" id="camera-canvas"></canvas>
    </div>
  </div>
</template>
