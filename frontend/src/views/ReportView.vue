<script setup>
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, getErrorMessage } from '@/api'
import { usePolling } from '@/composables/usePolling'
import { loadReport } from '@/utils/workflows'
import { formatDateTime } from '@/utils/format'
import ScoreRing from '@/components/ScoreRing.vue'
import DimensionBars from '@/components/DimensionBars.vue'

const route = useRoute()
const router = useRouter()

const sessionId = route.params.sessionId

const report = ref(null)
const status = ref('loading') // loading / none / processing / ready / failed
const error = ref('')

const { start, stop, run } = usePolling(2500)
const generationFailed = ref(false)

async function fetchReport(retryGeneration = false) {
  try {
    const data = await loadReport(api, sessionId, retryGeneration)
    error.value = ''
    generationFailed.value = data.status === 'failed'
    status.value = data.status
    if (data.status === 'ready') {
      report.value = data.report
      stop()
    } else if (data.status === 'processing') {
      start(fetchReport)
    } else if (data.status === 'none') {
      stop()
    } else {
      status.value = 'failed'
      error.value = data.error || (data.status === 'failed' ? '报告生成失败，请重试' : '报告尚未生成，请返回面试页面生成报告')
      stop()
    }
  } catch (e) {
    error.value = getErrorMessage(e, '获取报告失败')
    status.value = 'failed'
    stop()
  }
}

function retry() {
  const regenerate = generationFailed.value || status.value === 'none'
  generationFailed.value = regenerate
  status.value = 'processing'
  error.value = ''
  run(() => fetchReport(regenerate))
}

onMounted(() => run(fetchReport))
</script>

<template>
  <div class="page">
    <div class="page-title">面试报告</div>
    <div class="page-sub">AI 多维度的面试评估与成长建议</div>

    <!-- 生成中 -->
    <div v-if="status === 'processing' || status === 'loading'" class="card loading-card">
      <el-icon class="is-loading" :size="36" color="#4F46E5"><Loading /></el-icon>
      <div class="loading-text">报告生成中，请稍候…</div>
    </div>

    <div v-else-if="status === 'none'" class="card">
      <p>尚未生成面试报告，完成全部题目评分后可生成报告。</p>
      <el-button type="primary" @click="retry">生成面试报告</el-button>
      <el-button @click="router.push(`/interview/${sessionId}`)">返回面试</el-button>
    </div>

    <!-- 失败 -->
    <div v-else-if="status === 'failed'" class="card">
      <el-alert type="error" :title="error || '报告生成失败'" :closable="false" show-icon />
      <el-button type="primary" style="margin-top: 16px" @click="retry">
        重试
      </el-button>
    </div>

    <!-- 就绪 -->
    <template v-else-if="status === 'ready' && report">
      <div class="card report-head">
        <ScoreRing
          :score="report.overall_score"
          :size="168"
          :stroke="14"
          label="综合评分"
        />
        <div class="report-summary">
          <div class="summary-title">面试总结</div>
          <div class="summary-text">{{ report.summary || '暂无总结' }}</div>
          <div class="summary-time">
            生成时间：{{ formatDateTime(report.created_at) }}
          </div>
        </div>
      </div>

      <div class="card dim-card">
        <div class="section-head">
          <h3>能力维度评估</h3>
        </div>
        <DimensionBars :dimensions="report.dimension_scores || {}" />
      </div>

      <div class="report-cards">
        <div class="card report-card strengths">
          <div class="rc-head">
            <el-icon :size="18"><CircleCheck /></el-icon> 优势亮点
          </div>
          <ul>
            <li v-for="(s, i) in report.strengths || []" :key="i">{{ s }}</li>
          </ul>
        </div>
        <div class="card report-card improvements">
          <div class="rc-head">
            <el-icon :size="18"><Warning /></el-icon> 待改进
          </div>
          <ul>
            <li v-for="(s, i) in report.improvements || []" :key="i">{{ s }}</li>
          </ul>
        </div>
        <div class="card report-card actions">
          <div class="rc-head">
            <el-icon :size="18"><List /></el-icon> 行动计划
          </div>
          <ol>
            <li v-for="(s, i) in report.action_plan || []" :key="i">{{ s }}</li>
          </ol>
        </div>
      </div>

      <div class="report-footer">
        <el-button @click="router.push('/interviews')">
          <el-icon style="margin-right: 6px"><Back /></el-icon>
          返回面试历史
        </el-button>
      </div>
    </template>
  </div>
</template>
