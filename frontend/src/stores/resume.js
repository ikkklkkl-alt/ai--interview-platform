import { defineStore } from 'pinia'
import { api } from '../api/index.js'

export const useResumeStore = defineStore('resume', {
  state: () => ({
    sessionVersion: 0,
    list: [],
    loading: false
  }),
  getters: {
    byId: (state) => (id) => state.list.find((r) => String(r.id) === String(id))
  },
  actions: {
    clearSession() {
      this.sessionVersion++
      this.list = []
      this.loading = false
    },
    async fetchList() {
      const version = this.sessionVersion
      this.loading = true
      try {
        const { data } = await api.get('/resumes')
        if (version === this.sessionVersion) this.list = data || []
      } finally {
        if (version === this.sessionVersion) this.loading = false
      }
    },
    async removeResume(id) {
      const version = this.sessionVersion
      await api.delete(`/resumes/${id}`)
      if (version !== this.sessionVersion) return
      this.list = this.list.filter((r) => String(r.id) !== String(id))
    },
    /** 新增或就地更新某条简历（用于上传 / 轮询解析状态后刷新） */
    upsert(resume, version) {
      if (version !== this.sessionVersion || !resume) return
      const idx = this.list.findIndex((r) => String(r.id) === String(resume.id))
      if (idx >= 0) {
        this.list[idx] = { ...this.list[idx], ...resume }
      } else {
        this.list.unshift(resume)
      }
    }
  }
})
