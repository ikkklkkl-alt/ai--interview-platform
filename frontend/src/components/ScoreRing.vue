<script setup>
import { computed } from 'vue'
import { clampScore } from '@/utils/format'

const props = defineProps({
  score: { type: Number, default: 0 },
  size: { type: Number, default: 120 },
  stroke: { type: Number, default: 10 },
  label: { type: String, default: '综合评分' }
})

const clamped = computed(() => clampScore(props.score))
const angle = computed(() => (clamped.value / 100) * 360)

// 纯 CSS conic-gradient 环形
const ringStyle = computed(() => ({
  width: `${props.size}px`,
  height: `${props.size}px`,
  background: `conic-gradient(#4f46e5 0deg, #7c3aed ${angle.value}deg, #eef0f6 ${angle.value}deg 360deg)`,
  boxShadow: 'inset 0 0 0 1px rgba(30, 27, 75, 0.04)'
}))

const innerStyle = computed(() => ({
  inset: `${props.stroke}px`,
  borderRadius: '50%'
}))

const scoreFontSize = computed(() => Math.max(20, Math.round(props.size * 0.28)))
</script>

<template>
  <div class="score-ring" :style="ringStyle">
    <div class="ring-inner" :style="innerStyle">
      <div class="ring-score" :style="{ fontSize: scoreFontSize + 'px' }">{{ clamped }}</div>
      <div class="ring-label">{{ label }}</div>
    </div>
  </div>
</template>
