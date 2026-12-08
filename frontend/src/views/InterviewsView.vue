<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { api, getErrorMessage } from '@/api'
import { INTERVIEW_STATUS, formatDateTime } from '@/utils/format'

const router = useRouter()

const list = ref([])
const loading = ref(false)

async function fetchList() {
  loading.value = true
  try {
    const { data } = await api.get('/interviews')
    list.value = data || []
  } catch (e) {
    ElMessage.error(getErrorMessage(e, '获取面试记录失败'))
  } finally {
    loading.value = false
  }
}

onMounted(fetchList)

function viewReport(row) {
  if (['ready', 'processing', 'failed'].includes(row.report_status) || row.status === 'completed' || row.overall_score != null) {
    router.push(`/report/${row.id}`)
  } else {
    ElMessage.info('该面试尚未完成，暂无可查看的报告')
  }
}

function continueInterview(row) {
  router.push(`/interview/${row.id}`)
}
</script>

<template>
  <div class="page">
    <div class="page-title">面试历史</div>
    <div class="page-sub">查看过往模拟面试的答题情况与 AI 评估报告</div>

    <div class="card">
      <div class="section-head">
        <h3>全部记录（{{ list.length }}）</h3>
        <el-button :loading="loading" @click="fetchList">刷新</el-button>
      </div>

      <el-table v-loading="loading" :data="list" style="width: 100%">
        <el-table-column prop="direction_name" label="面试方向" min-width="160" show-overflow-tooltip />
        <el-table-column prop="question_count" label="题数" width="80" align="center" />
        <el-table-column label="总分" width="90" align="center">
          <template #default="{ row }">
            <span
              v-if="row.overall_score != null"
              style="font-weight: 700; color: #4f46e5"
            >
              {{ row.overall_score }}
            </span>
            <el-button v-else-if="row.status === 'failed'" size="small" type="warning" @click="continueInterview(row)">
              重试生成题目
            </el-button>
            <span v-else style="color: #9ca3af">--</span>
          </template>
        </el-table-column>
        <el-table-column label="开始时间" width="180">
          <template #default="{ row }">
            {{ formatDateTime(row.started_at) }}
          </template>
        </el-table-column>
        <el-table-column label="结束时间" width="180">
          <template #default="{ row }">
            {{ formatDateTime(row.completed_at) }}
          </template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag
              :type="INTERVIEW_STATUS[row.status]?.type || 'info'"
              size="small"
              effect="light"
            >
              {{ INTERVIEW_STATUS[row.status]?.text || row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="['ready', 'processing', 'failed'].includes(row.report_status) || row.status === 'completed' || row.overall_score != null"
              size="small"
              type="primary"
              @click="viewReport(row)"
            >
              查看报告
            </el-button>
            <el-button
              v-else-if="row.status === 'generating' || row.status === 'in_progress'"
              size="small"
              @click="continueInterview(row)"
            >
              继续面试
            </el-button>
            <el-button v-else-if="row.status === 'failed'" size="small" type="warning" @click="continueInterview(row)">
              重试生成题目
            </el-button>
            <span v-else style="color: #9ca3af; font-size: 12px">--</span>
          </template>
        </el-table-column>
      </el-table>
      <el-empty
        v-if="!loading && !list.length"
        description="还没有面试记录，先去完成一场模拟面试吧"
      />
    </div>
  </div>
</template>
