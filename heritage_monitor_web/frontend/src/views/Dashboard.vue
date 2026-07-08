<script setup>
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useInspectionStore } from '../store.js'
import { buildingsApi, inspectionsApi } from '../api.js'
import BuildingModal from '../components/BuildingModal.vue'

const router = useRouter()
const store = useInspectionStore()

const buildings = ref([])
const todaySessions = ref([])
const showModal = ref(false)
const loading = ref(false)
const generatingData = ref(false)

async function loadBuildings() {
  try {
    buildings.value = await buildingsApi.list()
  } catch { buildings.value = [] }
}

async function loadTodaySessions() {
  const today = new Date().toISOString().slice(0, 10)
  try {
    todaySessions.value = await inspectionsApi.list({ date_from: today })
  } catch { todaySessions.value = [] }
}

async function startInspection(building) {
  if (store.activeSession) {
    // If there's an active session, show options: continue or stop
    const sid = store.activeSession.session_id
    const name = store.activeSession.building_name || '未知建筑'
    const choice = confirm(
      `已有巡检在进行中：${name}（#${sid}）\n\n` +
      `点击「确定」前往继续巡检\n` +
      `点击「取消」停止当前巡检并开始新的巡检`
    )
    if (choice) {
      router.push(`/inspection/${sid}`)
    } else {
      await store.forceStop(sid)
      const session = await store.startInspection(building.id, building.name)
      router.push(`/inspection/${session.id}`)
    }
    return
  }
  const session = await store.startInspection(building.id, building.name)
  router.push(`/inspection/${session.id}`)
}

async function stopActiveSession() {
  if (store.activeSession) {
    await store.forceStop(store.activeSession.session_id)
  }
}

async function deleteBuilding(b) {
  if (!confirm(`确认删除建筑「${b.name}」吗？\n\n所有巡检记录、传感器数据和报告也将被删除。`)) return
  await buildingsApi.delete(b.id)
  await loadBuildings()
  await loadTodaySessions()
}

async function generateTestData() {
  generatingData.value = true
  try {
    const data = await inspectionsApi.generateTestData()
    alert(`已生成 ${data.generated} 条测试巡检记录`)
    await loadTodaySessions()
  } catch (e) {
    alert('生成失败: ' + e.message)
  } finally { generatingData.value = false }
}

function formatDuration(s) {
  if (!s) return '--'
  return `${Math.floor(s / 60)}分${s % 60}秒`
}

function formatTime(ts) {
  return ts ? new Date(ts).toLocaleTimeString('zh-CN') : '进行中...'
}

onMounted(async () => {
  loading.value = true
  await Promise.all([loadBuildings(), loadTodaySessions()])
  loading.value = false
})
</script>

<template>
  <div class="view-header">
    <h1>仪表盘</h1>
    <p class="view-subtitle">选择古建筑开始巡检</p>
    <button class="btn btn-outline btn-sm" :disabled="generatingData" @click="generateTestData" style="margin-top:8px">
      {{ generatingData ? '生成中...' : '生成测试数据' }}
    </button>
    <button class="btn btn-primary btn-sm" @click="showModal = true" style="margin-top:8px;margin-left:8px">
      添加建筑
    </button>
  </div>

  <div v-if="store.activeSession" class="active-session-banner">
    <span class="active-dot"></span>
    <span>巡检进行中 — {{ store.activeSession.building_name || '未知建筑' }}（#{{ store.activeSession.session_id }}）</span>
    <button class="btn btn-sm btn-outline" @click="router.push(`/inspection/${store.activeSession.session_id}`)">前往</button>
    <button class="btn btn-sm btn-danger" @click="stopActiveSession">停止</button>
  </div>

  <div v-if="loading" class="loading-text">加载中...</div>
  <template v-else>
    <div class="building-grid">
      <div v-for="b in buildings" :key="b.id" class="building-card">
        <button class="card-delete-btn" @click.stop="deleteBuilding(b)" title="删除建筑">&times;</button>
        <h3>{{ b.name }}</h3>
        <div class="location">{{ b.location }}</div>
        <div class="desc">{{ b.description }}</div>
        <div class="card-action">
          <button class="btn btn-primary btn-sm" @click.stop="startInspection(b)">开始巡检</button>
        </div>
      </div>
    </div>

    <div class="section">
      <h2>今日巡检记录</h2>
      <div v-if="todaySessions.length === 0" class="empty-state">今日暂无巡检记录</div>
      <table v-else class="data-table">
        <thead>
          <tr>
            <th>建筑</th>
            <th>开始时间</th>
            <th>结束时间</th>
            <th>时长</th>
            <th>健康状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="s in todaySessions" :key="s.id">
            <td>{{ s.building_name }}</td>
            <td>{{ formatTime(s.start_time) }}</td>
            <td>{{ formatTime(s.end_time) }}</td>
            <td>{{ formatDuration(s.duration) }}</td>
            <td><span :class="['health-badge', s.health_level || '']">{{ s.health_level || '--' }}</span></td>
            <td>
              <button class="btn btn-sm btn-outline" @click="router.push('/history')">查看</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </template>

  <BuildingModal v-if="showModal" @close="showModal = false" @created="loadBuildings(); loadTodaySessions(); showModal = false" />
</template>
