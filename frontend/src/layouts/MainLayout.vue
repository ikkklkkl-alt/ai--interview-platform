<script setup>
import { computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

// 侧边栏高亮：岗位匹配入口在匹配页与「去匹配」模式下高亮
const activeMenu = computed(() => {
  if (route.path.startsWith('/match') || route.query.action === 'match') return '/match'
  return route.path
})

const userInitial = computed(() => (auth.user?.name || 'U').charAt(0).toUpperCase())

onMounted(async () => {
  // 已登录但本地缓存无 user 时，拉取最新用户信息
  if (auth.isAuthenticated && !auth.user) {
    try {
      await auth.fetchMe()
    } catch (e) {
      /* 401 已由拦截器统一处理 */
    }
  }
})

function onMenuSelect(index) {
  if (index === '/match') {
    // 岗位匹配入口：回到简历列表选择简历
    router.push({ path: '/resumes', query: { action: 'match' } })
  } else {
    router.push(index)
  }
}

function handleLogout() {
  auth.logout()
  router.push('/login')
}
</script>

<template>
  <div class="layout">
    <aside class="sidebar">
      <div class="logo">
        <div class="logo-icon">
          <el-icon :size="22"><Aim /></el-icon>
        </div>
        <div class="logo-text">
          <div class="logo-title">AI 面试官</div>
          <div class="logo-sub">AI MOCK INTERVIEW</div>
        </div>
      </div>

      <el-menu :default-active="activeMenu" class="side-menu" @select="onMenuSelect">
        <el-menu-item index="/">
          <el-icon><HomeFilled /></el-icon>
          <span>仪表盘</span>
        </el-menu-item>
        <el-menu-item index="/resumes">
          <el-icon><Document /></el-icon>
          <span>简历管理</span>
        </el-menu-item>
        <el-menu-item index="/match">
          <el-icon><Aim /></el-icon>
          <span>岗位匹配</span>
        </el-menu-item>
        <el-menu-item index="/interviews">
          <el-icon><Tickets /></el-icon>
          <span>面试历史</span>
        </el-menu-item>
      </el-menu>

      <div class="sidebar-footer">
        <div class="user-box">
          <el-avatar :size="36" class="user-avatar">{{ userInitial }}</el-avatar>
          <div class="user-meta">
            <div class="user-name">{{ auth.user?.name || '未登录' }}</div>
            <div class="user-email">{{ auth.user?.email || '' }}</div>
          </div>
        </div>
        <el-button class="logout-btn" text @click="handleLogout">
          <el-icon><SwitchButton /></el-icon>
          <span style="margin-left: 6px">退出登录</span>
        </el-button>
      </div>
    </aside>

    <main class="content">
      <router-view />
    </main>
  </div>
</template>
