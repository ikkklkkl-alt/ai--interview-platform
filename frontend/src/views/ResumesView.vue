<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, getErrorMessage } from '@/api'
import { useResumeStore } from '@/stores/resume'
import { usePolling } from '@/composables/usePolling'
import { PARSE_STATUS, formatDateTime } from '@/utils/format'
import ResumeProfileEditor from '@/components/ResumeProfileEditor.vue'
import { cloneProfile } from '@/utils/resumeProfile'

const resumeStore = useResumeStore()
const route = useRoute()
const router = useRouter()

const reuploadInput = ref(null)

// 解析状态轮询：存在 pending/parsing 时每 2.5s 刷新一次
const { start, stop, run } = usePolling(2500)
const hasParsing = computed(() =>
  resumeStore.list.some(
    (r) => r.parse_status === 'pending' || r.parse_status === 'parsing'
  )
)

async function fetchList() {
  try {
    await resumeStore.fetchList()
    if (hasParsing.value) start(fetchList)
    else stop()
  } catch (e) {
    stop()
    ElMessage.error(getErrorMessage(e, '获取简历列表失败'))
  }
}

const refreshList = () => run(fetchList)
function startPolling() {
  if (hasParsing.value) start(fetchList)
}
onMounted(refreshList)

const retrying = reactive({})
async function retryParse(row) {
  if (retrying[row.id]) return
  retrying[row.id] = true
  const version = resumeStore.sessionVersion
  try {
    const { data } = await api.post(`/resumes/${row.id}/retry`)
    resumeStore.upsert(data, version)
    startPolling()
  } catch (e) {
    ElMessage.error(getErrorMessage(e, '重试解析失败'))
  } finally {
    retrying[row.id] = false
  }
}

/* ---------- 上传 ---------- */
function beforeUpload(file) {
  const okExt = /\.(pdf|docx|txt|md)$/i.test(file.name)
  if (!okExt) {
    ElMessage.warning('仅支持 .pdf / .docx / .txt / .md 格式')
    return false
  }
  if (file.size > 10 * 1024 * 1024) {
    ElMessage.warning('文件大小不能超过 10MB')
    return false
  }
  return true
}

async function handleUpload(options) {
  const file = options.file
  const version = resumeStore.sessionVersion
  const fd = new FormData()
  fd.append('file', file)
  try {
    const { data } = await api.post('/resumes/upload', fd)
    ElMessage.success('上传成功，AI 正在解析…')
    resumeStore.upsert(data, version)
    startPolling()
    options.onSuccess?.(data)
  } catch (e) {
    ElMessage.error(getErrorMessage(e, '上传失败'))
    options.onError?.(e)
  }
}

/* ---------- 重传（解析失败） ---------- */
function triggerReupload() {
  reuploadInput.value?.click()
}

async function onReuploadChange(e) {
  const file = e.target.files?.[0]
  if (!file) return
  if (!beforeUpload(file)) {
    e.target.value = ''
    return
  }
  await handleUpload({ file })
  e.target.value = ''
}

/* ---------- 解析详情 ---------- */
const detailDialogVisible = ref(false)
const detailLoading = ref(false)
const detail = ref(null)
const editingProfile = ref(false)
const savingProfile = ref(false)
const profileError = ref('')
const profileSaved = ref(false)
// Keep edits across dialog closes and resume switches, including failed saves.
const profileDrafts = reactive({})

const pd = computed(() => detail.value?.parsed_data || null)

async function openDetail(row) {
  if (savingProfile.value) return
  editingProfile.value = false
  profileError.value = ''
  profileSaved.value = false
  detailLoading.value = true
  detailDialogVisible.value = true
  detail.value = null
  try {
    const { data } = await api.get(`/resumes/${row.id}`)
    detail.value = data
  } catch (e) {
    ElMessage.error(getErrorMessage(e, '获取解析详情失败'))
    detailDialogVisible.value = false
  } finally {
    detailLoading.value = false
  }
}

function editProfile() {
  if (!pd.value || savingProfile.value) return
  if (!profileDrafts[detail.value.id]) profileDrafts[detail.value.id] = cloneProfile(pd.value)
  editingProfile.value = true
}

async function saveProfile(profile) {
  if (savingProfile.value || !detail.value) return
  const id = detail.value.id
  const version = resumeStore.sessionVersion
  savingProfile.value = true
  profileError.value = ''
  try {
    const { data } = await api.patch(`/resumes/${id}/profile`, profile)
    detail.value = data
    resumeStore.upsert(data, version)
    delete profileDrafts[id]
    editingProfile.value = false
    profileSaved.value = true
    ElMessage.success('画像已保存，请重新进行岗位匹配；已有面试保留原快照')
  } catch (e) {
    profileError.value = getErrorMessage(e, '保存画像失败，请重试')
  } finally {
    savingProfile.value = false
  }
}

/* ---------- 删除 ---------- */
async function handleDelete(row) {
  try {
    await ElMessageBox.confirm(
      `确定删除简历「${row.filename}」吗？关联的面试记录和报告也将一并删除，删除后不可恢复。`,
      '删除确认',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch (e) {
    return
  }
  try {
    await resumeStore.removeResume(row.id)
    ElMessage.success('已删除')
  } catch (e) {
    ElMessage.error(getErrorMessage(e, '删除失败'))
  }
}
</script>

<template>
  <div class="page">
    <div class="page-title">简历管理</div>
    <div class="page-sub">
      上传简历后 AI 将自动解析为结构化信息，解析完成后可进行岗位匹配与模拟面试
    </div>

    <el-alert
      v-if="route.query.action === 'match'"
      class="match-hint"
      type="info"
      :closable="false"
      show-icon
      title="请选择一份已完成解析的简历，点击「岗位匹配」开始方向匹配"
    />

    <!-- 上传区 -->
    <div class="card upload-card">
      <el-upload
        drag
        action="#"
        :auto-upload="true"
        :show-file-list="false"
        :before-upload="beforeUpload"
        :http-request="handleUpload"
        accept=".pdf,.docx,.txt,.md"
      >
        <el-icon class="el-icon--upload"><UploadFilled /></el-icon>
        <div class="el-upload__text">将简历拖到此处，或 <em>点击上传</em></div>
        <template #tip>
          <div class="el-upload__tip">
            支持 .pdf / .docx / .txt / .md 格式，文件大小不超过 10MB
          </div>
        </template>
      </el-upload>
    </div>

    <!-- 简历列表 -->
    <div class="card">
      <div class="section-head">
        <h3>我的简历（{{ resumeStore.list.length }}）</h3>
        <el-button :loading="resumeStore.loading" @click="refreshList">
          刷新
        </el-button>
      </div>

      <el-table
        v-loading="resumeStore.loading"
        :data="resumeStore.list"
        style="width: 100%"
      >
        <el-table-column prop="filename" label="文件名" min-width="220" show-overflow-tooltip />
        <el-table-column label="类型" width="90">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">
              {{ (row.file_type || '').toUpperCase() }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="解析状态" width="130">
          <template #default="{ row }">
            <el-tag
              :type="PARSE_STATUS[row.parse_status]?.type || 'info'"
              size="small"
              effect="light"
            >
              {{ PARSE_STATUS[row.parse_status]?.text || row.parse_status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="上传时间" width="180">
          <template #default="{ row }">
            {{ formatDateTime(row.created_at) }}
          </template>
        </el-table-column>
        <el-table-column label="操作" width="430" fixed="right">
          <template #default="{ row }">
            <el-button
              size="small"
              :disabled="row.parse_status !== 'completed'"
              @click="openDetail(row)"
            >
              查看解析
            </el-button>
            <el-button
              size="small"
              type="primary"
              :disabled="row.parse_status !== 'completed'"
              @click="router.push(`/match/${row.id}`)"
            >
              岗位匹配
            </el-button>
            <el-button
              v-if="row.parse_status === 'failed'"
              size="small"
              type="primary"
              :loading="!!retrying[row.id]"
              @click="retryParse(row)"
            >
              重试解析
            </el-button>
            <el-button
              v-if="row.parse_status === 'failed'"
              size="small"
              type="warning"
              @click="triggerReupload"
            >
              重传文件
            </el-button>
            <el-button size="small" type="danger" link @click="handleDelete(row)">
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty
        v-if="!resumeStore.loading && !resumeStore.list.length"
        description="还没有简历，请先上传一份"
      />
    </div>

    <!-- 重传隐藏文件输入 -->
    <input
      ref="reuploadInput"
      type="file"
      accept=".pdf,.docx,.txt,.md"
      style="display: none"
      @change="onReuploadChange"
    />

    <!-- 解析详情 -->
    <el-dialog
      v-model="detailDialogVisible"
      title="简历解析详情"
      width="720px"
      top="6vh"
      :close-on-click-modal="!savingProfile"
      :close-on-press-escape="!savingProfile"
      :show-close="!savingProfile"
    >
      <div v-loading="detailLoading" class="detail-body">
        <template v-if="pd">
          <div class="section-head">
            <h3>简历画像确认</h3>
            <el-button v-if="!editingProfile" type="primary" @click="editProfile">确认 / 编辑画像</el-button>
          </div>
          <el-alert v-if="profileSaved" type="success" :closable="false" show-icon
            title="画像已保存。请重新进行岗位匹配；已有面试仍使用创建时的简历快照。" />
          <el-button v-if="profileSaved" type="primary" text @click="router.push(`/match/${detail.id}`)">前往岗位匹配</el-button>
          <ResumeProfileEditor v-if="editingProfile" v-model="profileDrafts[detail.id]"
            :saving="savingProfile" :error="profileError" @save="saveProfile" @cancel="editingProfile = false" />
          <template v-else>
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="姓名">{{ pd.name || '-' }}</el-descriptions-item>
            <el-descriptions-item label="邮箱">{{ pd.email || '-' }}</el-descriptions-item>
            <el-descriptions-item label="电话">{{ pd.phone || '-' }}</el-descriptions-item>
            <el-descriptions-item label="城市">{{ pd.city || '-' }}</el-descriptions-item>
            <el-descriptions-item label="工作年限">
              {{ pd.years_of_experience || '-' }}
            </el-descriptions-item>
            <el-descriptions-item label="求职状态">
              {{ pd.job_status || '-' }}
            </el-descriptions-item>
          </el-descriptions>

          <div v-if="(pd.skills || []).length" class="detail-section">
            <div class="detail-section-title">技能标签</div>
            <div class="skill-tags">
              <el-tag
                v-for="(s, i) in pd.skills"
                :key="i"
                size="small"
                effect="light"
              >
                {{ s }}
              </el-tag>
            </div>
          </div>

          <div v-if="(pd.education || []).length" class="detail-section">
            <div class="detail-section-title">教育经历</div>
            <el-timeline>
              <el-timeline-item
                v-for="(edu, i) in pd.education"
                :key="i"
                :timestamp="`${edu.start_date || ''} ~ ${edu.end_date || ''}`"
                placement="top"
              >
                <div class="tl-title">
                  {{ edu.school }} · {{ edu.major || '未知专业' }}（{{ edu.degree || '未知学历' }}）
                </div>
                <ul v-if="(edu.highlights || []).length" class="tl-list">
                  <li v-for="(h, j) in edu.highlights" :key="j">{{ h }}</li>
                </ul>
              </el-timeline-item>
            </el-timeline>
          </div>

          <div v-if="(pd.work_experience || []).length" class="detail-section">
            <div class="detail-section-title">工作经历</div>
            <el-timeline>
              <el-timeline-item
                v-for="(w, i) in pd.work_experience"
                :key="i"
                :timestamp="`${w.start_date || ''} ~ ${w.end_date || ''}`"
                placement="top"
              >
                <div class="tl-title">{{ w.company }} · {{ w.title }}</div>
                <p v-if="w.description" class="tl-list">{{ w.description }}</p>
                <ul v-if="(w.achievements || []).length" class="tl-list">
                  <li v-for="(a, j) in w.achievements" :key="j">{{ a }}</li>
                </ul>
              </el-timeline-item>
            </el-timeline>
          </div>

          <div v-if="(pd.projects || []).length" class="detail-section">
            <div class="detail-section-title">项目经历</div>
            <el-timeline>
              <el-timeline-item
                v-for="(p, i) in pd.projects"
                :key="i"
                placement="top"
              >
                <div class="tl-title">{{ p.name }} · {{ p.role || '成员' }}</div>
                <p v-if="p.description" class="tl-list">{{ p.description }}</p>
                <div v-if="(p.tech_stack || []).length" class="skill-tags" style="margin-top: 6px">
                  <el-tag v-for="(t, j) in p.tech_stack" :key="j" size="small" type="info">
                    {{ t }}
                  </el-tag>
                </div>
                <ul v-if="(p.highlights || []).length" class="tl-list">
                  <li v-for="(h, j) in p.highlights" :key="j">{{ h }}</li>
                </ul>
              </el-timeline-item>
            </el-timeline>
          </div>

          <div v-if="(pd.certificates || []).length" class="detail-section">
            <div class="detail-section-title">证书</div>
            <div class="skill-tags">
              <el-tag v-for="(c, i) in pd.certificates" :key="i" size="small" effect="plain">
                {{ c }}
              </el-tag>
            </div>
          </div>

          <div v-if="pd.self_evaluation" class="detail-section">
            <div class="detail-section-title">自我评价</div>
            <p style="margin: 0; font-size: 13px; line-height: 1.9; color: #6b7280">
              {{ pd.self_evaluation }}
            </p>
          </div>

          <div v-if="(pd.strengths || []).length" class="detail-section">
            <div class="detail-section-title">优势</div>
            <div class="skill-tags">
              <el-tag v-for="(s, i) in pd.strengths" :key="i" size="small" type="success">
                {{ s }}
              </el-tag>
            </div>
          </div>

          <div v-if="(pd.weaknesses || []).length" class="detail-section">
            <div class="detail-section-title">待提升</div>
            <div class="skill-tags">
              <el-tag v-for="(s, i) in pd.weaknesses" :key="i" size="small" type="warning">
                {{ s }}
              </el-tag>
            </div>
          </div>

          <div v-if="(pd.target_directions || []).length" class="detail-section">
            <div class="detail-section-title">求职方向</div>
            <div class="skill-tags">
              <el-tag v-for="(s, i) in pd.target_directions" :key="i" size="small" type="primary">
                {{ s }}
              </el-tag>
            </div>
          </div>
          </template>
        </template>
        <el-empty v-else-if="!detailLoading" description="暂无解析数据" />
      </div>
    </el-dialog>
  </div>
</template>
