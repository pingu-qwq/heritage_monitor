import { createRouter, createWebHashHistory } from 'vue-router'
import Dashboard from './views/Dashboard.vue'
import Inspection from './views/Inspection.vue'
import History from './views/History.vue'
import Reports from './views/Reports.vue'
import { useInspectionStore } from './store.js'

const routes = [
  { path: '/', name: 'dashboard', component: Dashboard },
  { path: '/inspection/:sessionId', name: 'inspection', component: Inspection },
  { path: '/history', name: 'history', component: History },
  { path: '/reports', name: 'reports', component: Reports },
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
})

router.beforeEach((to, from) => {
  const store = useInspectionStore()
  if (from.name === 'inspection' && to.name !== 'inspection' && store.activeSession) {
    if (!confirm('当前巡检正在进行中，是否结束巡检并离开？\n\n确定：结束巡检并跳转\n取消：留在巡检界面')) {
      return false
    }
    store.stopInspection()
  }
})

export default router
