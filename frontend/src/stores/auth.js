import { defineStore } from 'pinia'
import { api } from '../api/index.js'
import { useResumeStore } from './resume.js'

export const useAuthStore = defineStore('auth', {
  state: () => ({
    token: localStorage.getItem('token') || '',
    user: JSON.parse(localStorage.getItem('user') || 'null')
  }),
  getters: {
    isAuthenticated: (state) => !!state.token
  },
  actions: {
    setSession({ access_token, user }) {
      useResumeStore().clearSession()
      this.token = access_token
      this.user = user
      localStorage.setItem('token', access_token)
      localStorage.setItem('user', JSON.stringify(user))
    },
    async login(payload) {
      const { data } = await api.post('/auth/login', payload)
      this.setSession(data)
      return data
    },
    async register(payload) {
      const { data } = await api.post('/auth/register', payload)
      this.setSession(data)
      return data
    },
    async fetchMe() {
      const token = this.token
      const { data } = await api.get('/auth/me')
      if (this.token !== token) return
      this.user = data
      localStorage.setItem('user', JSON.stringify(data))
      return data
    },
    logout() {
      useResumeStore().clearSession()
      this.token = ''
      this.user = null
      localStorage.removeItem('token')
      localStorage.removeItem('user')
    }
  }
})
