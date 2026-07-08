<script setup>
import { ref, onMounted, onUnmounted, computed, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useInspectionStore } from '../store.js'
import CameraPanel from '../components/CameraPanel.vue'
import ThermalPanel from '../components/ThermalPanel.vue'
import SensorPanel from '../components/SensorPanel.vue'
import InspectionTopBar from '../components/InspectionTopBar.vue'

const route = useRoute()
const store = useInspectionStore()

onMounted(() => {
  if (!store.activeSession) {
    store.activeSession = {
      session_id: parseInt(route.params.sessionId),
      building_name: '巡检中',
      start_time: Date.now(),
      elapsed: 0,
    }
    store.startTime = Date.now()
  }
})
</script>

<template>
  <InspectionTopBar />
  <div id="panels-container">
    <div id="panel-left">
      <CameraPanel />
      <ThermalPanel />
    </div>
    <SensorPanel />
  </div>
</template>
