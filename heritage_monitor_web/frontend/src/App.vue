<script setup>
import { computed } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useInspectionStore } from './store.js'

const router = useRouter()
const route = useRoute()
const store = useInspectionStore()

store.initSocket()

const navTabs = [
  { name: 'dashboard', label: '仪表盘', path: '/' },
  { name: 'history', label: '历史记录', path: '/history' },
  { name: 'reports', label: '分析报告', path: '/reports' },
]

const currentView = computed(() => route.name || 'dashboard')
const isOnline = computed(() => !!store.activeSession)

function navigateTo(tab) {
  router.push(tab.path)
}
</script>

<template>
  <nav id="main-nav">
    <span class="nav-brand">古建筑巡检系统</span>
    <button
      v-for="tab in navTabs"
      :key="tab.name"
      :class="['nav-tab', { active: currentView === tab.name }]"
      @click="navigateTo(tab)"
    >{{ tab.label }}</button>
    <span
      id="sim-status"
      :class="isOnline ? 'online' : 'offline'"
      :title="isOnline ? `巡检中: ${store.activeSession.building_name}` : '未巡检'"
    ></span>
  </nav>
  <main id="view-container">
    <router-view />
  </main>
</template>
