<script setup>
import { ref, onMounted } from 'vue'
import { buildingsApi, inspectionsApi, readingsApi } from '../api.js'
import TimeSeriesChart from '../components/TimeSeriesChart.vue'

const buildings = ref([])
const sessions = ref([])
const filters = ref({ building_id: '', date_from: daysAgo(7), date_to: today(), health: '' })
const selectedSession = ref(null)
const timeseriesData = ref(null)
const compareIds = ref([])
const compareData = ref([])
const loading = ref(false)
const detailRef = ref(null)

function today() { return new Date().toISOString().slice(0, 10) }
function daysAgo(n) { return new Date(Date.now() - n * 86400000).toISOString().slice(0, 10) }

async function loadBuildings() {
  try { buildings.value = await buildingsApi.list() } catch { buildings.value = [] }
}

async function loadSessions() {
  loading.value = true
  try {
    const params = {}
    if (filters.value.building_id) params.building_id = filters.value.building_id
    if (filters.value.date_from) params.date_from = filters.value.date_from
    if (filters.value.date_to) params.date_to = filters.value.date_to
    if (filters.value.health) params.health = filters.value.health
    sessions.value = await inspectionsApi.list(params)
  } catch { sessions.value = [] }
  finally { loading.value = false }
}

async function viewDetail(sid) {
  try {
    const [info, ts] = await Promise.all([
      inspectionsApi.get(sid),
      readingsApi.getTimeSeries(sid),
    ])
    selectedSession.value = info
    timeseriesData.value = ts
    // Auto-scroll to detail panel after render
    await new Promise(r => setTimeout(r, 50))
    detailRef.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  } catch { selectedSession.value = null }
}

function toggleCompare(sid) {
  const idx = compareIds.value.indexOf(sid)
  if (idx >= 0) {
    compareIds.value.splice(idx, 1)
    compareData.value.splice(idx, 1)
  } else {
    if (compareIds.value.length >= 4) { alert('最多选择 4 个会话进行对比'); return }
    compareIds.value.push(sid)
  }
}

async function showCompare() {
  compareData.value = []
  for (const sid of compareIds.value) {
    try {
      const [info, ts] = await Promise.all([
        inspectionsApi.get(sid),
        readingsApi.getTimeSeries(sid),
      ])
      compareData.value.push({ info, ts })
    } catch { /* skip */ }
  }
}

async function deleteSession(sid, name) {
  if (!confirm(`确认删除「${name}」的巡检记录 #${sid} 吗？\n\n所有关联数据也将被删除。`)) return
  await inspectionsApi.delete(sid)
  selectedSession.value = null
  compareIds.value = compareIds.value.filter(id => id !== sid)
  compareData.value = compareData.value.filter(d => d.info.id !== sid)
  await loadSessions()
}

function formatDuration(s) { return s ? `${Math.floor(s/60)}分${s%60}秒` : '--' }
function formatDateTime(ts) { return ts ? new Date(ts).toLocaleString('zh-CN') : '进行中...' }

onMounted(async () => {
  await Promise.all([loadBuildings(), loadSessions()])
})
</script>

<template>
  <div class="view-header">
    <h1>历史记录</h1>
    <p class="view-subtitle">查看和对比历史巡检数据</p>
  </div>

  <div class="filter-bar">
    <select v-model="filters.building_id">
      <option value="">全部建筑</option>
      <option v-for="b in buildings" :key="b.id" :value="b.id">{{ b.name }}</option>
    </select>
    <input type="date" v-model="filters.date_from" />
    <span class="text-dim">至</span>
    <input type="date" v-model="filters.date_to" />
    <select v-model="filters.health">
      <option value="">全部状态</option>
      <option value="GOOD">GOOD</option>
      <option value="WARNING">WARNING</option>
      <option value="DANGER">DANGER</option>
    </select>
    <button class="btn btn-primary btn-sm" @click="loadSessions">查询</button>
    <button class="btn btn-outline btn-sm" :disabled="compareIds.length < 2" @click="showCompare">
      对比选中 ({{ compareIds.length }}/4)
    </button>
  </div>

  <div v-if="loading" class="loading-text">加载中...</div>
  <div v-else-if="sessions.length === 0" class="empty-state">暂无符合条件的巡检记录</div>
  <table v-else class="data-table">
    <thead>
      <tr>
        <th style="width:50px">对比</th>
        <th>建筑</th>
        <th>开始时间</th>
        <th>结束时间</th>
        <th>时长</th>
        <th>健康状态</th>
        <th>操作</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="s in sessions" :key="s.id">
        <td style="text-align:center">
          <input type="checkbox" :checked="compareIds.includes(s.id)" @change="toggleCompare(s.id)" />
        </td>
        <td>{{ s.building_name }}</td>
        <td>{{ formatDateTime(s.start_time) }}</td>
        <td>{{ formatDateTime(s.end_time) }}</td>
        <td>{{ formatDuration(s.duration) }}</td>
        <td><span :class="['health-badge', s.health_level || '']">{{ s.health_level || '--' }}</span></td>
        <td>
          <button class="btn btn-sm btn-outline" @click="viewDetail(s.id)">详情</button>
          <button class="btn btn-sm btn-delete" style="margin-left:4px" @click="deleteSession(s.id, s.building_name)">删除</button>
        </td>
      </tr>
    </tbody>
  </table>

  <!-- Detail Panel -->
  <div v-if="selectedSession" ref="detailRef" class="detail-panel">
    <button class="panel-close" @click="selectedSession = null">&times;</button>
    <h3>{{ selectedSession.building_name }} — 巡检详情</h3>
    <div style="margin:8px 0;font-size:13px;color:var(--text-secondary)">
      开始: {{ formatDateTime(selectedSession.start_time) }} | 结束: {{ formatDateTime(selectedSession.end_time) }} | 时长: {{ formatDuration(selectedSession.duration) }}
      <span :class="['health-badge', selectedSession.health_level || '']">{{ selectedSession.health_level || '--' }}</span>
    </div>
    <div v-if="selectedSession.health_summary" style="font-size:12px;color:var(--text-dim);margin-bottom:8px">
      {{ selectedSession.health_summary }}
    </div>
    <TimeSeriesChart v-if="timeseriesData" :data="timeseriesData" :chart-id="'detail-chart'" />
    <div style="font-size:12px;color:var(--text-dim)">
      建筑: {{ selectedSession.building_desc || '' }} — {{ selectedSession.building_location || '' }}
    </div>
  </div>

  <!-- Compare View -->
  <div v-if="compareData.length >= 2">
    <div style="display:flex;justify-content:space-between;align-items:center;margin:16px 0 8px">
      <h3>对比视图 ({{ compareData.length }} 个会话)</h3>
      <button class="btn btn-sm btn-outline" @click="compareData = []; compareIds = []">关闭</button>
    </div>
    <div class="compare-grid" :style="{ gridTemplateColumns: compareData.length === 3 ? '1fr 1fr' : '1fr 1fr' }">
      <div v-for="(cd, i) in compareData" :key="cd.info.id" class="detail-panel"
        :style="compareData.length === 3 && i === 2 ? { gridColumn: '1 / -1', maxWidth: '50%', justifySelf: 'center', width: '100%' } : {}">
        <h3>{{ cd.info.building_name }}</h3>
        <div style="font-size:12px;color:var(--text-secondary);margin:4px 0">
          {{ formatDateTime(cd.info.start_time) }} | {{ formatDuration(cd.info.duration) }}
          <span :class="['health-badge', cd.info.health_level || '']">{{ cd.info.health_level || '--' }}</span>
        </div>
        <TimeSeriesChart :data="cd.ts" :chart-id="'compare-chart-' + cd.info.id" />
      </div>
    </div>
  </div>
</template>
