<script setup>
import { prepareProfile } from '@/utils/resumeProfile'

const props = defineProps({ modelValue: { type: Object, required: true }, saving: Boolean, error: { type: String, default: '' } })
const emit = defineEmits(['update:modelValue', 'save', 'cancel'])
const lines = values => (values || []).join('\n')
// Keep empty lines while typing; normalize only on save so new lines remain editable.
const splitLines = value => value.split('\n')
function updateField(field, value) {
  emit('update:modelValue', { ...props.modelValue, [field]: value })
}
function updateItem(collection, index, field, value) {
  updateField(collection, props.modelValue[collection].map((item, i) => i === index ? { ...item, [field]: value } : item))
}
function addProject() {
  updateField('projects', [...(props.modelValue.projects || []), { name: '', role: '', description: '', tech_stack: [], highlights: [] }])
}
function removeProject(index) {
  updateField('projects', props.modelValue.projects.filter((_, i) => i !== index))
}
function save() {
  if (!props.saving) emit('save', prepareProfile(props.modelValue))
}
</script>

<template>
  <section class="profile-editor" aria-label="确认或编辑简历画像">
    <el-alert type="info" :closable="false" show-icon
      title="请确认技能与经历是否准确。保存后需要重新进行岗位匹配；已有面试保留创建时的简历快照。" />
    <el-alert v-if="error" type="error" :title="error" :closable="false" show-icon />
    <el-form label-position="top" :disabled="saving" @submit.prevent="save">
      <el-form-item label="技能（每行一项）">
        <el-input type="textarea" :rows="3" :model-value="lines(modelValue.skills)"
          @update:model-value="updateField('skills', splitLines($event))" aria-label="技能" />
      </el-form-item>
      <div class="detail-section-title">项目经历</div>
      <div v-for="(project, index) in modelValue.projects || []" :key="index" class="profile-item">
        <el-form-item :label="`项目 ${index + 1} 名称`">
          <el-input :model-value="project.name" @update:model-value="updateItem('projects', index, 'name', $event)" />
        </el-form-item>
        <el-form-item label="项目角色">
          <el-input :model-value="project.role" @update:model-value="updateItem('projects', index, 'role', $event)" />
        </el-form-item>
        <el-form-item label="项目描述">
          <el-input type="textarea" :rows="3" :model-value="project.description" @update:model-value="updateItem('projects', index, 'description', $event)" />
        </el-form-item>
        <el-form-item label="技术栈（每行一项）">
          <el-input type="textarea" :rows="2" :model-value="lines(project.tech_stack)" @update:model-value="updateItem('projects', index, 'tech_stack', splitLines($event))" />
        </el-form-item>
        <el-form-item label="项目亮点（每行一项）">
          <el-input type="textarea" :rows="3" :model-value="lines(project.highlights)" @update:model-value="updateItem('projects', index, 'highlights', splitLines($event))" />
        </el-form-item>
        <el-button type="danger" text @click="removeProject(index)">移除此项目</el-button>
      </div>
      <el-button @click="addProject">添加项目</el-button>
      <div v-if="modelValue.work_experience?.length" class="detail-section-title">工作经历</div>
      <div v-for="(work, index) in modelValue.work_experience || []" :key="index" class="profile-item">
        <strong>{{ work.company }} · {{ work.title }}</strong>
        <el-form-item label="工作描述">
          <el-input type="textarea" :rows="3" :model-value="work.description" @update:model-value="updateItem('work_experience', index, 'description', $event)" />
        </el-form-item>
        <el-form-item label="工作成果（每行一项）">
          <el-input type="textarea" :rows="3" :model-value="lines(work.achievements)" @update:model-value="updateItem('work_experience', index, 'achievements', splitLines($event))" />
        </el-form-item>
      </div>
      <div class="answer-actions">
        <el-button :disabled="saving" @click="emit('cancel')">返回详情（保留草稿）</el-button>
        <el-button type="primary" :loading="saving" native-type="submit">确认并保存画像</el-button>
      </div>
    </el-form>
  </section>
</template>

<style scoped>
.profile-editor { margin-top: 16px; }
.el-alert { margin-bottom: 16px; }
.profile-item { padding: 16px; border: 1px solid #e5e7f0; border-radius: 10px; margin-bottom: 12px; }
.detail-section-title { margin-top: 20px; }
.answer-actions { flex-wrap: wrap; }
</style>
