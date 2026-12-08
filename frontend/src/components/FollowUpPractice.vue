<script setup>
import { computed } from 'vue'
import EvaluationDetails from './EvaluationDetails.vue'
import ScoreRing from './ScoreRing.vue'

const props = defineProps({
  followUp: { type: Object, required: true },
  modelValue: { type: String, default: '' },
  readonly: Boolean,
  busy: Boolean,
  submitting: Boolean
})
const emit = defineEmits(['update:modelValue', 'submit', 'skip'])
const actionable = computed(() => !props.readonly && ['ready', 'failed'].includes(props.followUp.status))
const canSubmit = computed(() => actionable.value && !props.busy &&
  Boolean((props.followUp.status === 'failed'
    ? props.followUp.answer_content || ''
    : props.followUp.answer_content ?? props.modelValue).trim()))
const labels = { ready: '待练习', processing: '评分中', completed: '已完成', failed: '评分失败', skipped: '已跳过' }
</script>

<template>
  <section class="follow-up-practice" aria-label="可选追问练习">
    <div class="detail-section-title">可选追问练习 · {{ labels[followUp.status] || followUp.status }}</div>
    <p class="practice-note">仅用于练习，不计入本题得分或面试综合评分；可直接完成主问题并生成报告。</p>
    <div class="q-content">{{ followUp.content }}</div>
    <div class="block-title">练习目标</div>
    <div class="block-text">{{ followUp.target }}</div>

    <template v-if="followUp.answer_content != null">
      <div class="block-title">我的追问回答</div>
      <div class="block-text">{{ followUp.answer_content }}</div>
    </template>
    <div v-if="followUp.status === 'processing'" class="scoring" role="status">AI 正在评估追问回答，请稍候…</div>
    <div v-else-if="followUp.status === 'completed'" class="answer-result">
      <div class="result-top">
        <ScoreRing :score="followUp.score" :size="72" :stroke="8" label="练习得分" />
        <div class="result-feedback">
          <div class="fb-title">AI 点评</div>
          <div class="fb-text">{{ followUp.feedback || '暂无点评' }}</div>
        </div>
      </div>
      <EvaluationDetails :evaluation="followUp.evaluation" />
      <div v-if="followUp.suggested_answer" class="reference">
        <div class="block-title">追问参考回答</div>
        <div class="block-text">{{ followUp.suggested_answer }}</div>
      </div>
    </div>
    <el-alert v-else-if="followUp.status === 'failed'" type="error" :closable="false"
      :title="'追问评分失败：' + (followUp.feedback || '请重试原回答')" />
    <p v-else-if="followUp.status === 'skipped'" class="practice-note">已跳过本次追问练习。</p>

    <template v-if="actionable">
      <el-input v-if="followUp.status === 'ready' && followUp.answer_content == null"
        :model-value="modelValue" @update:model-value="emit('update:modelValue', $event)"
        type="textarea" :rows="4" :maxlength="10000" :disabled="busy"
        aria-label="追问回答" placeholder="可选：输入你的追问回答…" />
      <p v-if="followUp.status === 'failed'" class="practice-note">重试会重新评估已提交的原回答，回答不可修改。</p>
      <div class="answer-actions">
        <el-button :disabled="busy" @click="emit('skip')">跳过追问</el-button>
        <el-button type="primary" :loading="submitting" :disabled="!canSubmit" @click="emit('submit')">
          {{ followUp.status === 'failed' ? '重试追问评分' : '提交追问回答' }}
        </el-button>
      </div>
    </template>
    <template v-else-if="readonly && ['ready', 'failed'].includes(followUp.status)">
      <p class="practice-note">报告生成中或面试已结束，追问练习仅供查看。</p>
      <div v-if="modelValue && followUp.answer_content == null" class="block-text">未提交草稿（已保留）：{{ modelValue }}</div>
    </template>
  </section>
</template>

<style scoped>
.follow-up-practice { margin-top: 24px; padding: 18px; border: 1px dashed #c7d2fe; border-radius: 12px; }
.practice-note { color: var(--text-sub); font-size: 13px; line-height: 1.8; }
.el-textarea, .el-alert, .result-top { margin-top: 14px; }
</style>
