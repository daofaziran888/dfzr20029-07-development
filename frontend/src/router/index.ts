import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
    // 模块内单条详情地址（如 /alert/2）；列表与详情共用同一份业务编号。
    {
      path: '/:moduleKey/:entryId',
      name: 'module-detail',
      component: WorkbenchView,
      props: true,
    },
  ],
})

export default router
