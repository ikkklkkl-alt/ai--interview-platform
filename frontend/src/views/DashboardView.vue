<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useResumeStore } from '@/stores/resume'
import { api } from '@/api'
import { formatDateTime, INTERVIEW_STATUS } from '@/utils/format'

const auth = useAuthStore()
const resumeStore = useResumeStore()
const router = useRouter()

const interviews = ref([])
const loading = ref(false)

const avgScore = computed(() => {
  const scored = interviews.value.filter(
    (i) => typeof i.overall_score === 'number' && i.overall_score !== null
  )
  if (!scored.length) return null
  return Math.round(
    scored.reduce((sum, i) => sum + i.overall_score, 0) / scored.length
  )
})

const recentInterviews = computed(() => interviews.value.slice(0, 5))

async function fetchInterviews() {
  const { data } = await api.get('/interviews')
  interviews.value = data || []
}

onMounted(async () => {
  loading.value = true
  try {
    await Promise.all([resumeStore.fetchList(), fetchInterviews()])
  } catch (e) {
    /* 401 由拦截器统一处理 */
  } finally {
    loading.value = false
  }
})

function openInterview(row) {
  if (row.status === 'completed' || row.overall_score != null) {
    router.push(`/report/${row.id}`)
  } else {
    router.push(`/interview/${row.id}`)
  }
}
</script>

<template>
  <div class="page">
    <!-- 欢迎横幅 -->
    <div class="card hero-card">
      <div class="hero-inner">
        <div>
          <div class="hero-greet">你好，{{ auth.user?.name || '同学' }} 👋</div>
          <div class="hero-sub">欢迎使用 AI 面试官，你的专属 AI 模拟面试伙伴</div>
        </div>
        <div class="hero-actions">
          <el-button class="hero-btn ghost" @click="router.push('/resumes')">
            <el-icon style="margin-right: 6px"><UploadFilled /></el-icon>上传简历
          </el-button>
          <el-button class="hero-btn solid" @click="router.push({ path: '/resumes', query: { action: 'match' } })">
            <el-icon style="margin-right: 6px"><VideoCameraFilled /></el-icon>开始面试
          </el-button>
        </div>
      </div>
    </div>

    <!-- 统计卡片 -->
    <div class="stats-grid">
      <div class="card stat-card">
        <div class="stat-icon" style="background: #eef2ff; color: #4f46e5">
          <el-icon :size="26"><Document /></el-icon>
        </div>
        <div>
          <div class="stat-value">{{ resumeStore.list.length }}</div>
          <div class="stat-label">我的简历</div>
        </div>
      </div>
      <div class="card stat-card">
        <div class="stat-icon" style="background: #f5f3ff; color: #7c3aed">
          <el-icon :size="26"><Tickets /></el-icon>
        </div>
        <div>
          <div class="stat-value">{{ interviews.length }}</div>
          <div class="stat-label">面试场数</div>
        </div>
      </div>
      <div class="card stat-card">
        <div class="stat-icon" style="background: #ecfdf5; color: #059669">
          <el-icon :size="26"><TrendCharts /></el-icon>
        </div>
        <div>
          <div class="stat-value">{{ avgScore ?? '--' }}</div>
          <div class="stat-label">平均分</div>
        </div>
      </div>
    </div>

    <!-- 快捷操作 -->
    <div class="quick-grid">
      <div class="card quick-card" @click="router.push('/resumes')">
        <div class="quick-icon up">
          <el-icon :size="28"><UploadFilled /></el-icon>
        </div>
        <div>
          <div class="quick-title">上传简历</div>
          <div class="quick-desc">上传 PDF / Word 简历，AI 自动解析为结构化信息</div>
        </div>
        <el-icon class="quick-arrow"><ArrowRight /></el-icon>
      </div>
      <div class="card quick-card" @click="router.push({ path: '/resumes', query: { action: 'match' } })">
        <div class="quick-icon play">
          <el-icon :size="28"><VideoCamera /></el-icon>
        </div>
        <div>
          <div class="quick-title">开始面试</div>
          <div class="quick-desc">选择简历与岗位方向，开启一场 AI 模拟面试</div>
        </div>
        <el-icon class="quick-arrow"><ArrowRight /></el-icon>
      </div>
    </div>

    <!-- 最近面试 -->
    <div class="card">
      <div class="section-head">
        <h3>最近面试</h3>
        <el-button text type="primary" @click="router.push('/interviews')">
          查看全部 <el-icon style="margin-left: 4px"><ArrowRight /></el-icon>
        </el-button>
      </div>

      <el-empty
        v-if="!loading && !interviews.length"
        description="还没有面试记录，快去开始第一场吧"
      />
      <div v-else class="recent-list">
        <div
          v-for="i in recentInterviews"
          :key="i.id"
          class="recent-row"
          @click="openInterview(i)"
        >
          <div class="recent-main">
            <div class="recent-title">{{ i.direction_name }}</div>
            <div class="recent-time">
              {{ i.question_count }} 题 · {{ formatDateTime(i.started_at) }}
            </div>
          </div>
          <el-tag
            :type="INTERVIEW_STATUS[i.status]?.type || 'info'"
            size="small"
            effect="light"
          >
            {{ INTERVIEW_STATUS[i.status]?.text || i.status }}
          </el-tag>
          <div class="recent-score">
            {{ i.overall_score != null ? i.overall_score : '--' }}
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
