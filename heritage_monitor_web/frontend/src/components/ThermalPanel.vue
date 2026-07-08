<script setup>
import { ref, watch, onMounted } from 'vue'
import { useInspectionStore } from '../store.js'
import { renderThermal } from '../thermal.js'

const store = useInspectionStore()
const canvas = ref(null)

watch(() => store.latestThermal, (data) => {
  if (!data || !canvas.value) return
  renderThermal(canvas.value, data.pixels, data.min, data.max, data.avg, data.anomaly)
}, { deep: true })

onMounted(() => {
  if (canvas.value) {
    canvas.value.width = 640
    canvas.value.height = 480
    const ctx = canvas.value.getContext('2d')
    ctx.fillStyle = '#0f1923'; ctx.fillRect(0, 0, 640, 480)
    ctx.fillStyle = '#556677'; ctx.font = '16px sans-serif'
    ctx.fillText('等待数据...', 270, 240)
  }
})
</script>

<template>
  <div class="panel" id="panel-thermal">
    <div class="panel-header">Thermal</div>
    <div class="panel-body">
      <canvas ref="canvas"></canvas>
    </div>
  </div>
</template>
