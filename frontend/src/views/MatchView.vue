<script setup>
import { onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { api, getErrorMessage } from '@/api'
import { usePolling } from '@/composables/usePolling'
import { useResumeStore } from '@/stores/resume'
import { loadMatch, createInterviewRequest } from '@/utils/workflows'
import { clampScore } from '@/utils/format'

const route = useRoute()
const router = useRouter()
const resumeStore = useResumeStore()

const resumeId = route.params.resumeId

const result = ref(null) // { status, error, overall_analysis, matches }
const error = ref('')
const starting = ref(false)

const dialogVisible = ref(false)
const selected = ref(null)
const questionCount = ref(6)
const creation = createInterviewRequest(api)
watch(() => [resumeId, selected.value?.direction_code, questionCount.value], () => creation.reset(), { flush: 'sync' })

const { start, stop, run } = usePolling(2500)

async function fetchStatus(retry = false) {
  try {
    result.value = await loadMatch(api, resumeId, retry)
    error.value = ''
    if (result.value.status === 'processing') start(fetchStatus)
    else stop()
  } catch (e) {
    error.value = getErrorMessage(e, '获取匹配结果失败')
    stop()
  }
}

function startMatch() {
  error.value = ''
  result.value = null
  return run(() => fetchStatus(true))
}

onMounted(() => {
  const resume = resumeStore.byId(resumeId)
  if (resume && resume.parse_status !== 'completed') {
    ElMessage.warning('该简历尚未解析完成，请稍后重试')
  }
  run(fetchStatus)
})

/* ---------- 发起面试 ---------- */
function chooseCount(direction) {
  if (starting.value) return
  selected.value = direction
  questionCount.value = 6
  dialogVisible.value = true
}

async function startInterview() {
  if (starting.value || !selected.value) return
  starting.value = true
  try {
    const data = await creation.create({
      resume_id: Number(resumeId),
      direction_code: selected.value.direction_code,
      question_count: questionCount.value
    })
    dialogVisible.value = false
    router.push(`/interview/${data.id}`)
  } catch (e) {
    ElMessage.error(getErrorMessage(e, '创建面试失败'))
  } finally {
    starting.value = false
  }
}
</script>

<template>
  <div class="page">
    <div class="page-title">岗位匹配</div>
    <div class="page-sub">
      AI 正在分析简历与各岗位方向的匹配程度，选择匹配方向即可开始模拟面试
    </div>

    <!-- 发起失败 -->
    <div v-if="error" class="card">
      <el-alert type="error" :title="error" :closable="false" show-icon />
      <el-button type="primary" style="margin-top: 16px" @click="startMatch">
        重新匹配
      </el-button>
    </div>

    <!-- 处理中 -->
    <div
      v-else-if="!result || result.status === 'processing'"
      class="card loading-card"
    >
      <el-icon class="is-loading" :size="36" color="#4F46E5"><Loading /></el-icon>
      <div class="loading-text">
        {{ result ? '正在计算匹配分数，请稍候…' : '正在发起岗位匹配分析…' }}
      </div>
    </div>

    <!-- 匹配失败 -->
    <div v-else-if="result.status === 'failed'" class="card">
      <el-alert
        type="error"
        :title="result.error || '岗位匹配失败'"
        :closable="false"
        show-icon
      />
      <el-button type="primary" style="margin-top: 16px" @click="startMatch">
        重试
      </el-button>
    </div>

    <!-- 匹配完成 -->
    <template v-else-if="result.status === 'completed'">
      <div class="card analysis-card">
        <div class="section-head">
          <div class="analysis-title">整体分析</div>
          <el-button :disabled="starting" @click="startMatch">重新匹配</el-button>
        </div>
        <div class="analysis-text">
          {{ result.overall_analysis || '暂无整体分析' }}
        </div>
      </div>

      <div class="match-grid">
        <div
          v-for="m in result.matches || []"
          :key="m.direction_code"
          class="card match-card"
          @click="chooseCount(m)"
        >
          <div class="match-head">
            <div class="match-name">{{ m.direction_name }}</div>
            <div class="match-score">{{ clampScore(m.score) }}<span>分</span></div>
          </div>
          <div class="score-track">
            <div class="score-fill" :style="{ width: clampScore(m.score) + '%' }"></div>
          </div>
          <ul class="reasons">
            <li v-for="(r, i) in m.reasons || []" :key="i">{{ r }}</li>
          </ul>
          <div class="match-cta">
            <span>选择此方向开始面试</span>
            <el-icon><ArrowRight /></el-icon>
          </div>
        </div>
      </div>
    </template>

    <!-- 题目数量选择 -->
    <el-dialog v-model="dialogVisible" title="开始模拟面试" width="420px">
      <p class="dialog-desc">
        方向：<b>{{ selected?.direction_name }}</b>，请选择题目数量
      </p>
      <el-radio-group :disabled="starting" v-model="questionCount" class="count-group">
        <el-radio-button :value="4">4 题</el-radio-button>
        <el-radio-button :value="6">6 题</el-radio-button>
        <el-radio-button :value="8">8 题</el-radio-button>
      </el-radio-group>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="starting" @click="startInterview">
          开始面试
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>
