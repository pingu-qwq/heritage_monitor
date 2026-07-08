<script setup>
import { ref, onMounted } from 'vue'
import { inspectionsApi, reportsApi } from '../api.js'

const emit = defineEmits(['close', 'generated'])

const sessions = ref([])
const reportType = ref('current')
const sessionId = ref(null)
const compareSessionId = ref(null)
const generating = ref(false)
const error = ref('')

const isCompare = ref(false)

function onTypeChange() {
  isCompare.value = reportType.value === 'comparison'
}

async function submit() {
  if (!sessionId.value) { error.value = '请选择会话'; return }
  generating.value = true
  error.value = ''
  try {
    const report = await reportsApi.generate({
      report_type: reportType.value,
      session_id: parseInt(sessionId.value),
      compare_session_id: isCompare.value && compareSessionId.value
        ? parseInt(compareSessionId.value) : null,
    })
    emit('generated', report)
  } catch (e) {
    error.value = e.message
  } finally { generating.value = false }
}

onMounted(async () => {
  try {
    sessions.value = await inspectionsApi.list()
    if (sessions.value.length > 0) sessionId.value = sessions.value[0].id
  } catch { sessions.value = [] }
})
</script>

<template>
  <div class="modal-overlay" @click.self="emit('close')">
    <div class="modal-content">
      <button class="modal-close-btn" @click="emit('close')">&times;</button>
      <h2>生成分析报告</h2>
      <div class="form-group">
        <label>报告类型</label>
        <select v-model="reportType" @change="onTypeChange">
          <option value="current">当前会话分析</option>
          <option value="historical">历史趋势分析</option>
          <option value="comparison">会话对比分析</option>
        </select>
      </div>
      <div class="form-group">
        <label>选择会话</label>
        <select v-model="sessionId">
          <option v-if="sessions.length === 0" value="">-- 暂无巡检记录 --</option>
          <option v-for="s in sessions" :key="s.id" :value="s.id">
            #{{ s.id }} {{ s.building_name }} — {{ new Date(s.start_time).toLocaleString('zh-CN') }}
          </option>
        </select>
      </div>
      <div v-if="isCompare" class="form-group">
        <label>对比会话</label>
        <select v-model="compareSessionId">
          <option v-if="sessions.length === 0" value="">-- 暂无巡检记录 --</option>
          <option v-for="s in sessions" :key="s.id" :value="s.id">
            #{{ s.id }} {{ s.building_name }} — {{ new Date(s.start_time).toLocaleString('zh-CN') }}
          </option>
        </select>
      </div>
      <p v-if="error" style="color:var(--red);font-size:13px;margin-bottom:8px">{{ error }}</p>
      <div v-if="generating" class="loading-text">正在生成报告，请稍候...</div>
      <button class="btn btn-primary" :disabled="generating || sessions.length === 0" @click="submit">
        {{ generating ? '生成中...' : '开始生成' }}
      </button>
    </div>
  </div>
</template>
