<script setup>
defineProps({ evaluation: { type: Object, default: null } })

const criteria = [
  { key: 'accuracy', label: '准确性' },
  { key: 'depth', label: '深度' },
  { key: 'structure', label: '结构' }
]
const statuses = {
  met: { label: '已覆盖', type: 'success' },
  missing: { label: '未覆盖', type: 'warning' },
  incorrect: { label: '有误', type: 'danger' }
}
</script>

<template>
  <section v-if="evaluation" class="evaluation-details" aria-label="评分依据">
    <div class="block-title">评分依据 · {{ evaluation.rubric_version }}</div>
    <div class="rubric-grid">
      <template v-for="criterion in criteria" :key="criterion.key">
        <div v-if="evaluation.rubric?.[criterion.key]" class="rubric-item">
          <strong>{{ criterion.label }}：{{ evaluation.rubric[criterion.key].score ?? '未评估' }}</strong>
          <p>{{ evaluation.rubric[criterion.key].reason }}</p>
          <ul v-if="evaluation.rubric[criterion.key].evidence?.length" class="evaluation-evidence" aria-label="回答证据">
            <li v-for="(evidence, index) in evaluation.rubric[criterion.key].evidence" :key="index">{{ evidence }}</li>
          </ul>
        </div>
      </template>
    </div>
    <div v-if="evaluation.point_assessments?.length" class="point-assessments">
      <div class="block-title">考察要点覆盖</div>
      <div v-for="(assessment, index) in evaluation.point_assessments" :key="index" class="point-assessment">
        <el-tag size="small" :type="statuses[assessment.status]?.type || 'info'">
          {{ statuses[assessment.status]?.label || assessment.status }}
        </el-tag>
        <strong>{{ assessment.point }}</strong>
        <p>{{ assessment.reason }}</p>
        <ul v-if="assessment.evidence?.length" class="evaluation-evidence" aria-label="要点证据">
          <li v-for="(evidence, evidenceIndex) in assessment.evidence" :key="evidenceIndex">{{ evidence }}</li>
        </ul>
      </div>
    </div>
    <div v-if="evaluation.priority_improvement" class="priority-improvement">
      <div class="block-title">优先改进</div>
      <div class="block-text">{{ evaluation.priority_improvement }}</div>
    </div>
  </section>
</template>

<style scoped>
.evaluation-details { margin-top: 18px; }
.rubric-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
.rubric-item, .point-assessment { padding: 12px; border: 1px solid #e5e7f0; border-radius: 10px; overflow-wrap: anywhere; }
p, .evaluation-evidence { margin: 8px 0 0; white-space: pre-wrap; }
.evaluation-evidence { padding-left: 20px; color: var(--text-sub); }
.point-assessment { margin-top: 8px; }
.point-assessment strong { margin-left: 8px; }
@media (max-width: 768px) { .rubric-grid { grid-template-columns: 1fr; } }
</style>
