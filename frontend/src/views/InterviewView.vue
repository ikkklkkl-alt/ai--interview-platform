<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { api, getErrorMessage } from '@/api'
import { usePolling } from '@/composables/usePolling'
import {
  ANSWER_STATUS,
  DIFFICULTY,
  INTERVIEW_STATUS,
  formatDateTime
} from '@/utils/format'
import { nextUnanswered, reportAction, readDrafts, saveDrafts, answerContent, followUpContent, canPracticeFollowUp, hasProcessingFollowUps, sessionIsBusy } from '@/utils/workflows'
import { useAuthStore } from '@/stores/auth'
import ScoreRing from '@/components/ScoreRing.vue'
import EvaluationDetails from '@/components/EvaluationDetails.vue'
import FollowUpPractice from '@/components/FollowUpPractice.vue'

const route = useRoute()
const router = useRouter()

const sessionId = route.params.sessionId

const session = ref(null)
const loadError = ref('')
const draftKey = `interview-drafts:${useAuthStore().user?.id || 'anonymous'}:${sessionId}`
// Accessing sessionStorage itself may throw in restricted browser contexts.
let draftStorage
try { draftStorage = window.sessionStorage } catch {}
const drafts = reactive(readDrafts(draftStorage, draftKey))
watch(drafts, value => saveDrafts(draftStorage, draftKey, value), { flush: 'sync' })
const submittingId = ref(null)
const submittingFollowUpId = ref(null)
const activeNames = ref([])
const showReference = reactive({})
const starting = ref(false)
const retryingQuestions = ref(false)

const { start, stop, run } = usePolling(2500)

const questions = computed(() => session.value?.questions || [])
const answeredCount = computed(
  () =>
    questions.value.filter(
      (q) => q.answer && q.answer.status === 'completed'
    ).length
)
const totalCount = computed(() => questions.value.length)
const progressPercent = computed(() =>
  totalCount.value ? Math.round((answeredCount.value / totalCount.value) * 100) : 0
)
const allScored = computed(
  () => totalCount.value > 0 && answeredCount.value === totalCount.value
)
const reportMode = computed(() => reportAction(session.value, allScored.value))
const isGenerating = computed(() => session.value?.status === 'generating')
const followUpReadonly = computed(() => starting.value || !canPracticeFollowUp(session.value))
const reportWaiting = computed(() => hasProcessingFollowUps(session.value) || submittingFollowUpId.value !== null)
const followUpDraftKey = followUp => `follow-up:${followUp.id}`

let sessionRevision = 0
async function fetchSession() {
  const revision = sessionRevision
  try {
    const { data } = await api.get(`/interviews/${sessionId}`)
    if (revision !== sessionRevision) return
    session.value = data
    loadError.value = ''
    for (const q of data.questions || []) {
      if (q.answer) delete drafts[q.id]
      if (q.follow_up && (q.follow_up.answer_content != null || ['completed', 'skipped'].includes(q.follow_up.status))) {
        delete drafts[followUpDraftKey(q.follow_up)]
      }
    }

    // 保证当前活动题目处于展开状态
    const target = (data.questions || []).find(
      (q) => !q.answer || q.answer.status !== 'completed'
    )
    if (target && !activeNames.value.some(id => (data.questions || []).some(q => String(q.id) === id &&
      (!q.answer || ['ready', 'failed', 'processing'].includes(q.follow_up?.status))))) {
      activeNames.value = [String(target.id)]
    }

    // 主问题、可选追问和报告处理中都继续轮询。
    if (sessionIsBusy(data)) start(fetchSession)
    else stop()
  } catch (e) {
    if (revision !== sessionRevision) return
    if (e.response?.status === 404) {
      loadError.value = '面试会话不存在或已被删除'
    } else {
      loadError.value = getErrorMessage(e, '获取面试信息失败')
    }
    stop()
  }
}

const refreshSession = () => run(fetchSession)
function refreshAfterMutation() {
  sessionRevision++
  return run(fetchSession, { fresh: true })
}
onMounted(refreshSession)

/* ---------- 作答 ---------- */
async function submitAnswer(q) {
  if (submittingId.value !== null || submittingFollowUpId.value !== null || followUpReadonly.value) return
  const content = answerContent(q, drafts[q.id])
  if (!content) {
    ElMessage.warning('请先输入回答内容')
    return
  }
  submittingId.value = q.id
  try {
    const { data } = await api.post(`/interviews/${sessionId}/answers`, {
      question_id: q.id,
      content
    })
    // Duplicate submissions may already be scored; honor the returned status.
    q.answer = { ...q.answer, question_id: q.id, content, status: data.status }
    if (data.status === 'completed') ElMessage.success('该回答已评分')
    else if (data.status === 'failed') ElMessage.warning('评分失败，可重试原回答')
    else ElMessage.success('已提交，AI 正在评分…')
    delete drafts[q.id]
    await refreshAfterMutation()
  } catch (e) {
    if (e.response?.status === 409) {
      ElMessage.warning('已提交的回答不可修改，正在刷新原回答')
      await refreshAfterMutation()
    } else if (e.response?.status === 400) {
      ElMessage.warning(e.response.data?.detail || '当前状态无法提交作答')
      await refreshAfterMutation()
    } else {
      ElMessage.error(getErrorMessage(e, '提交失败'))
    }
  } finally {
    submittingId.value = null
  }
}

/** 跳过：跳到下一道未作答的题目 */
function skipQuestion(q) {
  const next = nextUnanswered(questions.value, q.id)
  if (next) activeNames.value = [String(next.id)]
  else ElMessage.info('没有其他未作答题目')
}

function toggleReference(q) {
  showReference[q.id] = !showReference[q.id]
}

/** 评分失败后重试：重新提交作答 */
async function retryScoring(q) {
  await submitAnswer(q)
}

async function updateFollowUp(q, skip = false) {
  const followUp = q.follow_up
  if (followUpReadonly.value || submittingId.value !== null || submittingFollowUpId.value !== null ||
    !followUp || !['ready', 'failed'].includes(followUp.status)) return
  const key = followUpDraftKey(followUp)
  const content = followUpContent(followUp, drafts[key])
  if (!skip && !content?.trim()) {
    ElMessage.warning('请先输入追问回答')
    return
  }
  submittingFollowUpId.value = followUp.id
  try {
    const { data } = await api.post(`/interviews/${sessionId}/follow-ups/${followUp.id}/${skip ? 'skip' : 'answer'}`,
      skip ? undefined : { content })
    q.follow_up = { ...followUp, ...(!skip ? { answer_content: content } : {}), ...data }
    delete drafts[key]
    if (skip) ElMessage.info('已跳过追问练习')
    else if (data.status === 'completed') ElMessage.success('追问回答已评估')
    else if (data.status === 'failed') ElMessage.warning('追问评分失败，可重试原回答')
    else ElMessage.success('追问已提交，AI 正在评估…')
    await refreshAfterMutation()
  } catch (e) {
    ElMessage.error(getErrorMessage(e, skip ? '跳过追问失败' : '提交追问失败'))
    if ([400, 409].includes(e.response?.status)) await refreshAfterMutation()
  } finally {
    submittingFollowUpId.value = null
  }
}

async function retryQuestions() {
  if (retryingQuestions.value || session.value?.status !== 'failed') return
  retryingQuestions.value = true
  try {
    const { data } = await api.post(`/interviews/${sessionId}/retry`)
    session.value = { ...session.value, ...data }
    loadError.value = ''
    await refreshAfterMutation()
  } catch (e) {
    ElMessage.error(getErrorMessage(e, '重试生成题目失败'))
  } finally {
    retryingQuestions.value = false
  }
}

/* ---------- 状态展示 ---------- */
function statusText(q) {
  if (!q.answer) return '未作答'
  return ANSWER_STATUS[q.answer.status]?.text || q.answer.status
}

function statusClass(q) {
  if (!q.answer) return ''
  if (q.answer.status === 'completed') return 'done'
  if (q.answer.status === 'processing') return 'busy'
  return ''
}

function difficultyOf(q) {
  return DIFFICULTY[q.difficulty] || { text: q.difficulty || '未知', type: 'info' }
}

/* ---------- 生成报告 ---------- */
async function generateReport() {
  if (starting.value || !reportMode.value) return
  if (reportMode.value === 'view') {
    router.push(`/report/${sessionId}`)
    return
  }
  if (reportWaiting.value || submittingId.value !== null) return
  starting.value = true
  try {
    const { data } = await api.post(`/interviews/${sessionId}/complete`)
    session.value = { ...session.value, report_status: data.report_status || 'processing' }
    ElMessage.success('报告生成中，即将跳转…')
    router.push(`/report/${sessionId}`)
  } catch (e) {
    if (e.response?.status === 400) {
      ElMessage.warning(e.response.data?.detail || '仍有题目未完成评分')
    } else {
      ElMessage.error(getErrorMessage(e, '生成报告失败'))
    }
  } finally {
    starting.value = false
  }
}
</script>

<template>
  <div class="page">
    <div class="page-title">模拟面试</div>
    <div class="page-sub">
      {{ session?.direction_name || 'AI 模拟面试' }}
      <template v-if="session">
        · {{ session.question_count }} 题 · 开始于
        {{ formatDateTime(session.started_at) }}
      </template>
    </div>

    <!-- 加载失败 -->
    <div v-if="loadError" class="card">
      <el-alert type="error" :title="loadError" :closable="false" show-icon />
      <el-button type="primary" style="margin-top: 16px" @click="refreshSession">
        重新加载
      </el-button>
    </div>

    <!-- 面试失败 -->
    <div v-else-if="session?.status === 'failed'" class="card">
      <el-alert type="error" title="面试题目生成失败，可重试生成" :closable="false" show-icon />
      <el-button type="primary" style="margin-top: 16px" :loading="retryingQuestions" @click="retryQuestions">
        重试生成题目
      </el-button>
      <el-button style="margin-top: 16px" @click="router.push('/interviews')">
        返回面试历史
      </el-button>
    </div>

    <!-- 题目生成中 -->
    <div v-else-if="isGenerating" class="card loading-card">
      <el-icon class="is-loading" :size="36" color="#4F46E5"><Loading /></el-icon>
      <div class="loading-text">面试题目生成中，请稍候…</div>
    </div>

    <!-- 面试进行中 / 已完成 -->
    <template v-else-if="session">
      <div class="card" style="margin-bottom: 20px">
        <div class="interview-meta">
          <div class="meta-item">
            面试方向<b>{{ session.direction_name }}</b>
          </div>
          <div class="meta-item">
            题目数量<b>{{ session.question_count }}</b>
          </div>
          <div class="meta-item">
            状态
            <el-tag
              size="small"
              :type="INTERVIEW_STATUS[session.status]?.type || 'info'"
              effect="light"
            >
              {{ INTERVIEW_STATUS[session.status]?.text || session.status }}
            </el-tag>
          </div>
        </div>

        <div class="progress-wrap">
          <div class="progress-info">
            <span>答题进度</span>
            <span>
              已答 <b>{{ answeredCount }}</b> / {{ totalCount }}
              （{{ progressPercent }}%）
            </span>
          </div>
          <div class="progress-track">
            <div class="progress-fill" :style="{ width: progressPercent + '%' }"></div>
          </div>
        </div>
      </div>

      <div class="card">
        <el-collapse v-model="activeNames" class="question-list">
          <el-collapse-item
            v-for="(q, idx) in questions"
            :key="q.id"
            :name="String(q.id)"
          >
            <template #title>
              <div class="q-title">
                <span class="q-no">{{ idx + 1 }}</span>
                <el-tag size="small" effect="light">
                  {{ q.category || '综合' }}
                </el-tag>
                <el-tag size="small" :type="difficultyOf(q).type" effect="plain">
                  {{ difficultyOf(q).text }}
                </el-tag>
                <span class="q-status" :class="statusClass(q)">
                  {{ statusText(q) }}
                </span>
              </div>
            </template>

            <div class="q-body">
              <div class="q-content">{{ q.content }}</div>
              <div v-if="q.resume_evidence?.length" class="resume-evidence">
                <div class="block-title">出题关联的简历经历</div>
                <ul class="tl-list">
                  <li v-for="(evidence, index) in q.resume_evidence" :key="index">{{ evidence }}</li>
                </ul>
              </div>

              <!-- 未作答 / 提交后等待评分 -->
              <div
                v-if="!q.answer || q.answer.status === 'processing'"
                class="answer-area"
              >
                <div v-if="q.answer && q.answer.status === 'processing'" class="scoring">
                  <el-icon class="is-loading" :size="18"><Loading /></el-icon>
                  AI 正在评分，请稍候…
                </div>
                <template v-else>
                  <el-input
                    v-model="drafts[q.id]"
                    type="textarea"
                    :rows="5"
                    resize="none"
                    placeholder="请在此输入你的回答…"
                    :disabled="submittingId !== null || submittingFollowUpId !== null || followUpReadonly"
                  />
                  <div class="answer-actions">
                    <el-button :disabled="followUpReadonly" @click="skipQuestion(q)">
                      跳过此题
                    </el-button>
                    <el-button
                      type="primary"
                      :loading="submittingId === q.id"
                      :disabled="submittingId !== null || submittingFollowUpId !== null || followUpReadonly"
                      @click="submitAnswer(q)"
                    >
                      提交作答
                    </el-button>
                  </div>
                </template>
              </div>

              <!-- 评分完成 -->
              <div v-else-if="q.answer.status === 'completed'" class="answer-result">
                <div class="result-top">
                  <ScoreRing
                    :score="q.answer.score"
                    :size="72"
                    :stroke="8"
                    label="本题得分"
                  />
                  <div class="result-feedback">
                    <div class="fb-title">AI 点评</div>
                    <div class="fb-text">
                      {{ q.answer.feedback || '暂无点评' }}
                    </div>
                  </div>
                </div>

                <div class="my-answer">
                  <div class="block-title">我的回答</div>
                  <div class="block-text">{{ q.answer.content }}</div>
                </div>
                <EvaluationDetails :evaluation="q.answer.evaluation" />

                <el-button
                  text
                  type="primary"
                  @click="toggleReference(q)"
                >
                  {{ showReference[q.id] ? '收起参考回答' : '查看参考回答' }}
                </el-button>
                <div v-if="showReference[q.id]" class="reference">
                  <div class="block-title">参考回答</div>
                  <div class="block-text">
                    {{ q.answer.suggested_answer || q.reference_answer || '暂无参考回答' }}
                  </div>
                  <div v-if="(q.expected_points || []).length" class="points">
                    <div class="block-title">考察要点</div>
                    <ul>
                      <li v-for="(p, i) in q.expected_points" :key="i">{{ p }}</li>
                    </ul>
                  </div>
                </div>
              </div>

              <!-- 评分失败 -->
              <div v-else class="answer-failed">
                <el-alert
                  type="error"
                  :title="'评分失败：' + (q.answer.feedback || '未知错误')"
                  :closable="false"
                  show-icon
                />
                <el-button
                  type="primary"
                  size="small"
                  :loading="submittingId === q.id"
                  :disabled="submittingId !== null || submittingFollowUpId !== null || followUpReadonly"
                  @click="retryScoring(q)"
                >
                  重新评分
                </el-button>
              </div>
              <FollowUpPractice v-if="q.follow_up" :follow-up="q.follow_up"
                v-model="drafts[followUpDraftKey(q.follow_up)]" :readonly="followUpReadonly"
                :busy="submittingFollowUpId !== null || submittingId !== null"
                :submitting="submittingFollowUpId === q.follow_up.id"
                @submit="updateFollowUp(q)" @skip="updateFollowUp(q, true)" />
            </div>
          </el-collapse-item>
        </el-collapse>

        <!-- 全部评分完成后生成报告 -->
        <div v-if="reportMode" style="margin-top: 24px; text-align: center">
          <el-button
            type="primary"
            size="large"
            :loading="starting"
            :disabled="reportMode !== 'view' && (reportWaiting || submittingId !== null)"
            @click="generateReport"
          >
            <el-icon style="margin-right: 6px"><DocumentChecked /></el-icon>
            {{ reportMode === 'view' ? (session.report_status === 'ready' ? '查看面试报告' : '查看报告生成进度') : reportMode === 'retry' ? '重试生成报告' : '生成面试报告' }}
          </el-button>
          <div class="loading-text" style="margin-top: 10px">
            {{ reportMode === 'view' ? '报告状态已保存，可随时查看' : reportWaiting ? '等待已提交的追问评分完成后即可生成报告；未作答的可选追问无需完成' : reportMode === 'retry' ? '报告生成失败，请重试' : '全部主问题已评分完成，可生成报告；可选追问不影响综合评分' }}
          </div>
        </div>
      </div>
    </template>
  </div>
</template>
