/**
 * 通用工具与状态文案映射
 */

/** 时间格式化：统一使用 zh-CN 本地化字符串 */
export function formatDateTime(value) {
  if (!value) return '-'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return '-'
  return d.toLocaleString('zh-CN')
}

/** 简历解析状态 */
export const PARSE_STATUS = {
  pending: { text: '解析排队中', type: 'info' },
  parsing: { text: '解析中', type: 'warning' },
  completed: { text: '已完成', type: 'success' },
  failed: { text: '解析失败', type: 'danger' }
}

/** 面试状态 */
export const INTERVIEW_STATUS = {
  generating: { text: '生成中', type: 'info' },
  in_progress: { text: '进行中', type: 'primary' },
  completed: { text: '已完成', type: 'success' },
  failed: { text: '失败', type: 'danger' }
}

/** 答案评分状态 */
export const ANSWER_STATUS = {
  processing: { text: '评分中', type: 'warning' },
  completed: { text: '已评分', type: 'success' },
  failed: { text: '评分失败', type: 'danger' }
}

/** 题目难度（后端输出中文值，兼容英文值兜底） */
export const DIFFICULTY = {
  简单: { text: '简单', type: 'success' },
  中等: { text: '中等', type: 'warning' },
  困难: { text: '困难', type: 'danger' },
  easy: { text: '简单', type: 'success' },
  medium: { text: '中等', type: 'warning' },
  hard: { text: '困难', type: 'danger' }
}

/** 将分数收敛到 0-100 展示范围 */
export function clampScore(score) {
  const n = Number(score)
  if (Number.isNaN(n)) return 0
  return Math.max(0, Math.min(100, Math.round(n)))
}
