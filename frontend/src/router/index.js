import { createRouter, createWebHistory } from 'vue-router'
import MainLayout from '@/layouts/MainLayout.vue'

const routes = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/LoginView.vue'),
    meta: { public: true, title: '登录' }
  },
  {
    path: '/register',
    name: 'register',
    component: () => import('@/views/RegisterView.vue'),
    meta: { public: true, title: '注册' }
  },
  {
    path: '/',
    component: MainLayout,
    children: [
      {
        path: '',
        name: 'dashboard',
        component: () => import('@/views/DashboardView.vue'),
        meta: { title: '仪表盘' }
      },
      {
        path: 'resumes',
        name: 'resumes',
        component: () => import('@/views/ResumesView.vue'),
        meta: { title: '简历管理' }
      },
      {
        path: 'match/:resumeId',
        name: 'match',
        component: () => import('@/views/MatchView.vue'),
        meta: { title: '岗位匹配' }
      },
      {
        path: 'interview/:sessionId',
        name: 'interview',
        component: () => import('@/views/InterviewView.vue'),
        meta: { title: '模拟面试' }
      },
      {
        path: 'report/:sessionId',
        name: 'report',
        component: () => import('@/views/ReportView.vue'),
        meta: { title: '面试报告' }
      },
      {
        path: 'interviews',
        name: 'interviews',
        component: () => import('@/views/InterviewsView.vue'),
        meta: { title: '面试历史' }
      }
    ]
  },
  { path: '/:pathMatch(.*)*', redirect: '/' }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

// 路由守卫：未登录一律跳转登录页；已登录访问登录/注册页则回仪表盘
router.beforeEach((to) => {
  document.title = to.meta.title ? `${to.meta.title} · AI 面试官` : 'AI 面试官'
  const token = localStorage.getItem('token')
  if (!to.meta.public && !token) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  if (to.meta.public && token) {
    return { path: '/' }
  }
  return true
})

export default router
