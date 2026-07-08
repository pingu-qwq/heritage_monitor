<script setup>
import { ref, onMounted, watch, onUnmounted } from 'vue'

const props = defineProps({
  data: { type: Object, required: true },
  chartId: { type: String, required: true },
})

const canvas = ref(null)
let chartInstance = null
let renderTimer = null

// 中值滤波 + 移动平均：先剔除突变尖刺，再平滑
function filterNH3(raw, window = 5, spikeThreshold = 3.0) {
  const n = raw.length
  const cleaned = raw.slice()
  // 第一步：中值滤波去除单点尖刺
  for (let i = 2; i < n - 2; i++) {
    if (raw[i] == null) continue
    const neighbors = raw.slice(i - 2, i + 3).filter(v => v != null)
    if (neighbors.length < 3) continue
    neighbors.sort((a, b) => a - b)
    const median = neighbors[Math.floor(neighbors.length / 2)]
    // 偏离中值 3 倍以上视为尖刺，替换为中值
    if (Math.abs(raw[i] - median) > spikeThreshold) {
      cleaned[i] = median
    }
  }
  // 第二步：移动平均平滑
  const smoothed = []
  for (let i = 0; i < n; i++) {
    if (cleaned[i] == null) { smoothed.push(null); continue }
    const start = Math.max(0, i - window + 1)
    let sum = 0, count = 0
    for (let j = start; j <= i; j++) {
      if (cleaned[j] != null) { sum += cleaned[j]; count++ }
    }
    smoothed.push(+((sum / count).toFixed(2)))
  }
  return smoothed
}

function renderChart() {
  if (!canvas.value || !props.data?.timestamps?.length) return

  // 更新数据而非销毁重建（避免卡顿）
  if (chartInstance) {
    const labels = props.data.timestamps.map(t => new Date(t * 1000).toLocaleTimeString('zh-CN'))
    const nh3ByTime = {}
    ;(props.data.nh3 || []).forEach(p => { nh3ByTime[p.t] = p.v })
    const nh3Raw = props.data.timestamps.map(t => nh3ByTime[t] ?? null)
    const nh3Smooth = filterNH3(nh3Raw)

    chartInstance.data.labels = labels
    chartInstance.data.datasets[0].data = props.data.temps
    chartInstance.data.datasets[1].data = props.data.humidity
    chartInstance.data.datasets[2].data = nh3Smooth

    const aqByTime = {}
    ;(props.data.air_quality || []).forEach(p => { aqByTime[p.t] = p.v })
    chartInstance.data.datasets[3].data = props.data.timestamps.map(t => aqByTime[t] || null)

    chartInstance.update('none')  // 跳过动画，更快
    return
  }

  // 首次创建
  const labels = props.data.timestamps.map(t => new Date(t * 1000).toLocaleTimeString('zh-CN'))
  const nh3ByTime = {}
  ;(props.data.nh3 || []).forEach(p => { nh3ByTime[p.t] = p.v })
  const nh3Raw = props.data.timestamps.map(t => nh3ByTime[t] ?? null)
  const nh3Smooth = filterNH3(nh3Raw)

  const aqByTime = {}
  ;(props.data.air_quality || []).forEach(p => { aqByTime[p.t] = p.v })

  chartInstance = new Chart(canvas.value, {
    type: 'line',
    data: {
      labels,
      datasets: [
        {
          label: '温度 (°C)', data: props.data.temps,
          borderColor: '#ef4444', backgroundColor: 'rgba(239,68,68,0.1)',
          tension: 0.3, pointRadius: 0, yAxisID: 'y',
        },
        {
          label: '湿度 (%)', data: props.data.humidity,
          borderColor: '#3b82f6', backgroundColor: 'rgba(59,130,246,0.1)',
          tension: 0.3, pointRadius: 0, yAxisID: 'y',
        },
        {
          label: 'NH3 (ppm)', data: nh3Smooth,
          borderColor: '#eab308', backgroundColor: 'rgba(234,179,8,0.05)',
          tension: 0.3, pointRadius: 0, yAxisID: 'y1',
        },
        {
          label: '空指 AQI', data: props.data.timestamps.map(t => aqByTime[t] || null),
          borderColor: '#a855f7', backgroundColor: 'rgba(168,85,247,0.15)',
          tension: 0.3, pointRadius: 0, fill: true, yAxisID: 'y1',
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { intersect: false, mode: 'index' },
      plugins: {
        legend: { labels: { color: '#8899aa', font: { size: 11 } } },
      },
      scales: {
        x: {
          ticks: { color: '#556677', font: { size: 10 }, maxTicksLimit: 15 },
          grid: { color: 'rgba(36,54,71,0.4)' },
        },
        y: {
          type: 'linear', position: 'left',
          title: { display: true, text: '°C / %', color: '#8899aa' },
          ticks: { color: '#556677' },
          grid: { color: 'rgba(36,54,71,0.4)' },
        },
        y1: {
          type: 'linear', position: 'right',
          title: { display: true, text: 'ppm / AQI', color: '#8899aa' },
          ticks: { color: '#556677' },
          grid: { drawOnChartArea: false },
          max: 100,
        },
      },
    },
  })
}

// 防抖：300ms 内多次触发只执行最后一次
function debouncedRender() {
  if (renderTimer) clearTimeout(renderTimer)
  renderTimer = setTimeout(renderChart, 300)
}

onMounted(() => {
  setTimeout(renderChart, 100)
})

// 浅监听 data 引用变化 + 初始数据完成后的渲染
watch(() => props.data, (newVal) => {
  if (newVal?.timestamps?.length) debouncedRender()
})

onUnmounted(() => {
  if (renderTimer) clearTimeout(renderTimer)
  if (chartInstance) chartInstance.destroy()
})
</script>

<template>
  <div class="chart-wrap">
    <canvas ref="canvas" height="280"></canvas>
  </div>
</template>
