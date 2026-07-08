<script setup>
import { ref, onMounted, onUnmounted, computed } from 'vue'
import { useRouter } from 'vue-router'
import { useInspectionStore } from '../store.js'
import HealthBadge from './HealthBadge.vue'

const router = useRouter()
const store = useInspectionStore()
const timerInterval = ref(null)
const displayTime = ref('00:00:00')

function updateTimer() {
  if (!store.startTime || store.paused) return
  const elapsed = Math.floor((Date.now() - store.startTime) / 1000)
  const h = String(Math.floor(elapsed / 3600)).padStart(2, '0')
  const m = String(Math.floor((elapsed % 3600) / 60)).padStart(2, '0')
  const s = String(elapsed % 60).padStart(2, '0')
  displayTime.value = `${h}:${m}:${s}`
}

function togglePause() {
  store.togglePause()
  if (store.paused) {
    const elapsed = store.pausedElapsed
    const h = String(Math.floor(elapsed / 3600)).padStart(2, '0')
    const m = String(Math.floor((elapsed % 3600) / 60)).padStart(2, '0')
    const s = String(elapsed % 60).padStart(2, '0')
    displayTime.value = `${h}:${m}:${s}`
  }
}

async function stopInspection() {
  if (!confirm('确定要结束本次巡检吗？')) return
  store.stopInspection()
  router.push('/history')
}

const healthLabel = computed(() => store.latestHealth?.label || '--')

onMounted(() => {
  timerInterval.value = setInterval(updateTimer, 1000)
})

onUnmounted(() => {
  if (timerInterval.value) clearInterval(timerInterval.value)
})
</script>

<template>
  <div id="inspection-topbar">
    <div class="inspection-info">
      <h2>{{ store.activeSession?.building_name || '--' }}</h2>
      <span :class="['timer', { paused: store.paused }]">{{ displayTime }}</span>
      <HealthBadge :label="healthLabel" :large="true" />
    </div>
    <div class="inspection-actions">
      <button
        :class="store.paused ? 'btn btn-resume' : 'btn btn-pause'"
        @click="togglePause"
      >{{ store.paused ? '继续巡检' : '暂停巡检' }}</button>
      <button class="btn btn-danger" @click="stopInspection">结束本次巡检</button>
    </div>
  </div>
</template>
