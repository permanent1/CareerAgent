<script setup lang="ts">
import type { Profile } from '../api/account'

type Content = Pick<Profile, 'display_name' | 'phone' | 'contact_email' | 'current_location' |
  'github_url' | 'gitee_url' | 'education_background' | 'professional_skills' |
  'academic_achievements' | 'awards' | 'self_evaluation'>
const model = defineModel<Content>({ required: true })
const contacts = [
  { key: 'display_name', label: '姓名', type: 'text', max: 100 },
  { key: 'phone', label: '电话', type: 'tel', max: 100 },
  { key: 'contact_email', label: '联系邮箱', type: 'email', max: 254 },
  { key: 'current_location', label: '现居住地', type: 'text', max: 100 },
  { key: 'github_url', label: 'GitHub 仓库', type: 'url', max: 500 },
  { key: 'gitee_url', label: 'Gitee 仓库', type: 'url', max: 500 },
] as const
const sections = [
  { key: 'education_background', label: '教育背景' },
  { key: 'professional_skills', label: '专业技能' },
  { key: 'academic_achievements', label: '学术成果' },
  { key: 'awards', label: '获奖荣誉' },
  { key: 'self_evaluation', label: '个人评价' },
] as const
</script>

<template>
  <div class="resume-content-fields">
    <label v-for="field in contacts" :key="field.key">
      <span>{{ field.label }}</span><input v-model="model[field.key]" :type="field.type" :maxlength="field.max">
    </label>
    <label v-for="field in sections" :key="field.key" class="content-section">
      <span>{{ field.label }}</span><textarea v-model="model[field.key]" rows="3" maxlength="2000" />
    </label>
  </div>
</template>

<style scoped>
.resume-content-fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr)); gap: 12px; width: 100%; }
label { display: grid; gap: 5px; font-size: 13px; }
input, textarea { width: 100%; border: 1px solid var(--border); border-radius: 4px; padding: 8px; background: var(--surface); color: var(--ink); }
.content-section { grid-column: 1 / -1; }
</style>
