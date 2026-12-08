import axios from 'axios'
import { useAuthStore } from '../stores/auth.js'

/**
 * 统一 axios 实例。
 * baseURL 固定为 '/api'：开发环境由 Vite dev server 代理到后端，生产环境由 Nginx 同源代理。
 */
const api = axios.create({
  baseURL: '/api',
  timeout: 60000
})

// 请求拦截：自动附加 Bearer Token
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// 响应拦截：401 时清除本地凭证并跳转登录页
api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const token = localStorage.getItem('token')
    if (error.response?.status === 401 && token && error.config?.headers?.Authorization === `Bearer ${token}`) {
      useAuthStore().logout()
      try {
        // 动态引入避免与 router -> views -> api 形成静态循环依赖
        const { default: router } = await import('@/router')
        if (!localStorage.getItem('token') && router.currentRoute.value.path !== '/login') {
          router.push({
            path: '/login',
            query: { redirect: router.currentRoute.value.fullPath }
          })
        }
      } catch (e) {
        window.location.href = '/login'
      }
    }
    return Promise.reject(error)
  }
)

/** 从 axios 错误中提取可读的错误信息（优先取后端 detail 字段） */
export function getErrorMessage(error, fallback = '请求失败，请稍后重试') {
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail)) {
    const messages = detail.map(issue => issue?.msg).filter(msg => typeof msg === 'string' && msg)
    if (messages.length) return messages.join('；')
  }
  return error?.message || fallback
}

export { api }
