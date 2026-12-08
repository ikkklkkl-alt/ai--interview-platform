<script setup>
import { computed } from 'vue'
import { clampScore } from '@/utils/format'

const props = defineProps({
  /** { 维度名: 分数 } */
  dimensions: { type: Object, default: () => ({}) }
})

const entries = computed(() =>
  Object.entries(props.dimensions || {}).map(([name, score]) => ({
    name,
    score: score == null ? null : clampScore(score)
  }))
)
</script>

<template>
  <div class="dimension-bars">
    <div v-for="d in entries" :key="d.name" class="dim-row">
      <div class="dim-name">{{ d.name }}</div>
      <div class="dim-track">
        <div class="dim-fill" :style="{ width: (d.score ?? 0) + '%' }"></div>
      </div>
      <div class="dim-score">{{ d.score == null ? '未评估' : d.score }}</div>
    </div>
  </div>
</template>

<style scoped>
.dim-row { grid-template-columns: 96px 1fr 4em; }
.dim-score { white-space: nowrap; }
</style>
