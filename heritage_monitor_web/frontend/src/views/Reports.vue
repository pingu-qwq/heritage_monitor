<script setup>
import { ref, onMounted } from 'vue'
import { reportsApi, inspectionsApi } from '../api.js'
import ReportModal from '../components/ReportModal.vue'

const reports = ref([])
const selectedReport = ref(null)
const showGenerateModal = ref(false)

async function loadReports() {
  try { reports.value = await reportsApi.list() } catch { reports.value = [] }
}

async function viewReport(rid) {
  try {
    selectedReport.value = await reportsApi.get(rid)
  } catch { selectedReport.value = null }
}

async function deleteReport(rid) {
  if (!confirm('确认删除此报告吗？')) return
  await reportsApi.delete(rid)
  if (selectedReport.value?.id === rid) selectedReport.value = null
  await loadReports()
}

async function exportReport(rid) {
  const report = await reportsApi.get(rid)
  const ts = new Date(report.generated_at).toISOString().slice(0, 10)
  const blob = new Blob([report.content], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = `report_${rid}_${ts}.md`
  document.body.appendChild(a); a.click(); document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

function parseReportContent(content) {
  return content
    .replace(/^## (.*$)/gim, '<h2>$1</h2>')
    .replace(/^### (.*$)/gim, '<h3>$1</h3>')
    .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
    .replace(/^- (.*$)/gim, '<li>$1</li>')
    .replace(/\n\n/g, '</p><p>')
    .replace(/\n/g, '<br>')
}

const typeLabels = { current: '当前分析', historical: '历史趋势', comparison: '对比分析' }

async function handleGenerated(report) {
  showGenerateModal.value = false
  await loadReports()
  selectedReport.value = report
}

onMounted(loadReports)
</script>

<template>
  <div class="view-header">
    <h1>分析报告</h1>
    <p class="view-subtitle">AI 数据分析与趋势预测</p>
  </div>

  <div style="margin-bottom:16px">
    <button class="btn btn-primary" @click="showGenerateModal = true">生成新报告</button>
  </div>

  <div v-if="reports.length === 0" class="empty-state">暂无分析报告，点击"生成新报告"开始</div>
  <table v-else class="data-table">
    <thead>
      <tr>
        <th>类型</th>
        <th>关联建筑</th>
        <th>生成时间</th>
        <th>操作</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="r in reports" :key="r.id">
        <td><span class="health-badge GOOD">{{ typeLabels[r.report_type] || r.report_type }}</span></td>
        <td>{{ r.building_name || '--' }}</td>
        <td>{{ new Date(r.generated_at).toLocaleString('zh-CN') }}</td>
        <td>
          <button class="btn btn-sm btn-outline" @click="viewReport(r.id)">查看</button>
          <button class="btn btn-sm btn-export" style="margin-left:2px" @click="exportReport(r.id)">导出</button>
          <button class="btn btn-sm btn-delete" style="margin-left:2px" @click="deleteReport(r.id)">删除</button>
        </td>
      </tr>
    </tbody>
  </table>

  <div v-if="selectedReport" class="detail-panel" style="margin-top:20px">
    <button class="panel-close" @click="selectedReport = null">&times;</button>
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:16px">
      <h3>报告详情 — {{ typeLabels[selectedReport.report_type] || selectedReport.report_type }}</h3>
      <span style="color:var(--text-dim);font-size:12px">{{ new Date(selectedReport.generated_at).toLocaleString('zh-CN') }}</span>
    </div>
    <div class="report-content"><p v-html="parseReportContent(selectedReport.content)"></p></div>
  </div>

  <ReportModal
    v-if="showGenerateModal"
    @close="showGenerateModal = false"
    @generated="handleGenerated"
  />
</template>
