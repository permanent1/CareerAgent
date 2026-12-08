<script setup lang="ts">
import { computed } from 'vue'
import { campusSites, type CompanyFacet } from '../employers'

const props = defineProps<{ expanded: boolean; companies: CompanyFacet[] }>()

const sections = computed(() => [
  { name: '官方校园招聘', sites: props.companies.filter(company => company.count > 0 && campusSites[company.name]).map(company => [company.name, campusSites[company.name]]) },
  { name: '大学生就业平台', sites: [
    ['国家大学生就业服务平台', 'https://www.ncss.cn/'],
  ] },
].filter(section => section.sites.length > 0))
</script>

<template>
  <details class="console-panel careers-directory" :open="expanded || undefined">
    <summary>校园招聘官网与大学生就业平台</summary>
    <div class="directory-content">
      <p>通过官方校园招聘入口核对招聘项目、毕业届别、工作地点与实习类别。</p>
      <section v-for="section in sections" :key="section.name" class="directory-group">
        <h3>{{ section.name }}</h3>
        <ul>
          <li v-for="[company, url] in section.sites" :key="url">
            <a class="job-link" :href="url" target="_blank" rel="noopener noreferrer">{{ company }} ↗</a>
          </li>
        </ul>
      </section>
    </div>
  </details>
</template>

<style scoped>
.careers-directory { margin-block: 12px; }
.careers-directory summary { cursor: pointer; font-size: 14px; font-weight: 600; padding: 12px 16px; }
.directory-content { display: grid; gap: 14px; padding: 0 16px 16px; }
.directory-content p { color: var(--secondary); font-size: 13px; }
.directory-group { display: grid; gap: 6px; }
.directory-group h3 { font-size: 13px; font-weight: 600; }
.directory-group ul { display: flex; flex-wrap: wrap; gap: 6px 16px; }
.directory-group a { padding-block: 4px; }
</style>
