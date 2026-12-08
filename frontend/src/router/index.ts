import { BriefcaseBusiness, GitBranch, Kanban, Sparkles, UserRoundCog } from 'lucide-vue-next'
import { createRouter, createWebHistory, type RouterHistory } from 'vue-router'
import AuthPage from '../pages/AuthPage.vue'
import JobsPage from '../pages/JobsPage.vue'
import ProfilePage from '../pages/ProfilePage.vue'
import ResearchPage from '../pages/ResearchPage.vue'
import WorkspacePage from '../pages/WorkspacePage.vue'
import { account, restoreAccount } from '../stores/session'
import { webBase } from '../deployment'

export const workspacePages = [
  {
    path: '/jobs',
    label: '岗位广场',
    icon: BriefcaseBusiness,
    state: 'empty',
    title: '暂无岗位',
    description: '招聘来源接入后，可在这里浏览推荐岗位、查看全部岗位并核对 JD 来源。',
  },
  {
    path: '/research',
    label: 'AI 求职研究',
    icon: Sparkles,
    state: 'unauthorized',
    title: '研究工作台尚未开放',
    description: '研究任务、执行路线和报告将在研究服务接入后开放。',
  },
  {
    path: '/learn',
    label: '岗位学习中心',
    icon: GitBranch,
    state: 'unauthorized',
    title: '学习中心尚未开放',
    description: '岗位技能图谱、知识详情和学习计划将在学习服务接入后开放。',
  },
  {
    path: '/applications',
    label: '我的投递',
    icon: Kanban,
    state: 'unauthorized',
    title: '投递工作台尚未开放',
    description: '收藏、投递记录和岗位订阅将在投递服务接入后开放。',
  },
  {
    path: '/settings',
    label: '个人中心',
    icon: UserRoundCog,
    state: 'unauthorized',
    title: '个人求职档案',
    description: '',
  },
] as const

const connectedPages = { '/jobs': JobsPage, '/settings': ProfilePage, '/research': ResearchPage, '/learn': () => import('../pages/LearningPage.vue'), '/applications': () => import('../pages/ApplicationsPage.vue') }

export function createAppRouter(history: RouterHistory = createWebHistory(webBase)) {
  const router = createRouter({
    history,
    routes: [
      { path: '/', redirect: '/jobs' },
      { path: '/admin', component: () => import('../pages/AdminPage.vue'), meta: { title: '运营后台', requiresAuth: true } },
      { path: '/account-deletion', component: () => import('../pages/AccountDeletionPage.vue'), meta: { title: '账户删除进度' } },
      ...workspacePages.map(({ path, label, state, title, description }) => ({
        path,
        name: path.slice(1),
        component: connectedPages[path as keyof typeof connectedPages] ?? WorkspacePage,
        props: path in connectedPages ? false : { label, state, title, description },
        meta: { title: label, requiresAuth: path !== '/jobs' },
      })),
      ...([
        ['login', '登录'], ['register', '注册账户'], ['forgot-password', '找回密码'],
        ['verify-email', '验证邮箱'], ['reset-password', '重置密码'],
      ] as const).map(([mode, title]) => ({
        path: '/' + mode,
        name: mode,
        component: AuthPage,
        props: { mode },
        meta: { title },
      })),
      {
        path: '/:pathMatch(.*)*',
        component: WorkspacePage,
        props: { label: '页面未找到', state: 'not-found', title: '页面未找到' },
        meta: { title: '页面未找到' },
      },
    ],
    scrollBehavior: (to, _from, savedPosition) => savedPosition || (to.hash === '#feedback' ? { el: '#feedback' } : { top: 0 }),
  })
  router.beforeEach(async to => {
    if (!to.meta.requiresAuth) return
    await restoreAccount(true)
    if (!account.value) return { path: '/login', query: { next: to.fullPath } }
  })
  router.afterEach(to => {
    document.title = to.meta.title ? to.meta.title + ' · CareerAgent' : 'CareerAgent'
  })
  return router
}
