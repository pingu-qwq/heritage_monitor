<script setup>
import { computed } from 'vue'
import { useInspectionStore } from '../store.js'
import HealthBadge from './HealthBadge.vue'

const store = useInspectionStore()

const envData = computed(() => store.latestEnv)
const thermalData = computed(() => store.latestThermal)
const healthData = computed(() => store.latestHealth)
const visionData = computed(() => store.latestVision)

function fmtSHT30(d) {
  const sht = d?.sht30
  if (!sht?.valid) return '<span class="text-dim">等待数据...</span>'
  return `温度: <b>${sht.t.toFixed(2)}°C</b> &nbsp; 湿度: <b>${sht.rh.toFixed(1)}%</b>`
}

function fmtMQ135(d) {
  const mq = d?.mq135
  if (!mq?.valid) return '<span class="text-dim">等待数据...</span>'
  let ac = 'text-green'
  if (mq.level >= 3) ac = 'text-red'
  else if (mq.level >= 1) ac = 'text-yellow'
  return `Air: [<span class="${ac}">${mq.label}</span>] Rs/R0=${mq.ratio.toFixed(2)} &nbsp; NH3: <b>${mq.nh3.toFixed(1)} ppm</b>`
}

function fmtTOF(d) {
  const tof = d?.tof
  if (!tof?.valid) return '<span class="text-dim">等待数据...</span>'
  const sc = tof.state === 2 ? 'text-yellow' : ''
  let html = `距离: <b>${tof.dist}mm</b> 基线: ${tof.baseline}mm<br>`
  html += `<span class="${sc}">深度: ${tof.depth > 0 ? '+' : ''}${tof.depth}mm</span>`
  if (tof.state === 2) {
    html += `<br><span class="text-yellow">裂缝: max_depth=${tof.cur_max_depth}mm dur=${tof.cur_dur_ms}ms</span>`
  }
  html += `<br>累计裂缝: <b>${tof.crack_count}</b> 宽度: ${tof.cur_width}mm`
  return html
}

function fmtThermal(d) {
  if (!d || d.max === undefined) return '<span class="text-dim">等待数据...</span>'
  return `min=<b>${d.min.toFixed(1)}</b> max=<b>${d.max.toFixed(1)}</b> avg=<b>${d.avg.toFixed(1)}</b> Δ=<b style="color:#f97316">${d.anomaly.toFixed(1)}°C</b>`
}

function fmtVision(d) {
  const allDets = d?.detections || []
  const dets = allDets.filter(d => d.conf >= 0.7)
  if (!d) return '<span class="text-dim">等待数据...</span>'
  const ic = dets.length > 0 ? 'text-green' : ''
  let html = `<span class="${ic}">${dets.length} 个检测目标</span>`
  for (let i = 0; i < Math.min(dets.length, 3); i++) {
    html += `<br><span class="${ic}" style="font-size:11px;padding-left:8px">${dets[i].label} ${dets[i].conf.toFixed(2)} @(${dets[i].x1},${dets[i].y1})</span>`
  }
  if (dets.length === 0) html += '<br><span class="text-dim" style="font-size:11px;padding-left:8px">无检测目标</span>'
  return html
}

function fmtHealthReason(d) {
  if (!d) return '<span class="text-dim">等待评估...</span>'
  const colors = { GOOD: '#22c55e', WARNING: '#eab308', DANGER: '#ef4444' }
  const color = colors[d.label] || '#ccc'
  let html = `状态: <b style="color:${color}">${d.label}</b>`
  if (d.reason) html += `<br><span style="font-size:11px;color:#8899aa">${d.reason}</span>`
  return html
}
</script>

<template>
  <div class="panel" id="panel-sensors">
    <div class="panel-header">Sensors</div>
    <div class="panel-body sensor-panel">
      <div class="sensor-section">
        <div class="sensor-title" style="color:#22c55e">Health</div>
        <div class="sensor-row" v-html="fmtHealthReason(healthData)"></div>
      </div>
      <div class="sensor-section">
        <div class="sensor-title" style="color:#3b82f6">SHT30 温湿度</div>
        <div class="sensor-row" v-html="fmtSHT30(envData)"></div>
      </div>
      <div class="sensor-section">
        <div class="sensor-title" style="color:#eab308">MQ135 空气质量</div>
        <div class="sensor-row" v-html="fmtMQ135(envData)"></div>
      </div>
      <div class="sensor-section">
        <div class="sensor-title" style="color:#8b5cf6">TOF 激光测距</div>
        <div class="sensor-row" v-html="fmtTOF(envData)"></div>
      </div>
      <div class="sensor-section">
        <div class="sensor-title" style="color:#f97316">MLX90640 热成像</div>
        <div class="sensor-row" v-html="fmtThermal(thermalData)"></div>
      </div>
      <div class="sensor-section">
        <div class="sensor-title" style="color:#22d3ee">VIS 视觉检测</div>
        <div class="sensor-row" v-html="fmtVision(visionData)"></div>
      </div>
    </div>
  </div>
</template>
