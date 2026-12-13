<template>
  <aside class="layout-sidebar">
    <div class="sidebar-brand">
      <div class="brand-logo">
        <svg viewBox="0 0 32 32" width="28" height="28" fill="none">
          <defs>
            <linearGradient id="ljBrandGrad" x1="0" y1="0" x2="32" y2="32" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#0A84FF" />
              <stop offset="100%" stop-color="#5E5CE6" />
            </linearGradient>
          </defs>
          <rect width="32" height="32" rx="9" fill="url(#ljBrandGrad)" />
          <path d="M16 7L24 12L16 17L8 12L16 7Z" stroke="white" stroke-width="1.8" stroke-linejoin="round" />
          <path d="M8 16.5L16 21.5L24 16.5" stroke="white" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" opacity="0.85" />
          <path d="M8 20.5L16 25.5L24 20.5" stroke="white" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" opacity="0.6" />
        </svg>
      </div>
      <div class="brand-meta">
        <span class="brand-name">{{ t("appLayout.brandName") }}</span>
        <span class="brand-tag">Physical AI</span>
      </div>
    </div>

    <nav class="sidebar-nav">
      <!-- 默认模式：5 项主制造流水线（简洁高级、零认知负担） -->
      <template v-if="!expertMode">
        <div class="nav-group">
          <span class="nav-group-label">制造主线</span>
          <router-link
            v-for="item in primaryWorkflowItems"
            :key="item.path"
            :to="item.path"
            :class="['nav-item', { active: isPrimaryActive(item) }]"
          >
            <el-icon :size="17">
              <component :is="item.icon" />
            </el-icon>
            <span class="nav-item-text">{{ item.label }}</span>
            <span v-if="item.badge" class="nav-item-badge">{{ item.badge }}</span>
          </router-link>
        </div>
      </template>

      <!-- 专家模式：完整 27 项工程与 AI 实验室入口 -->
      <template v-else>
        <div v-for="group in navGroups" :key="group.labelKey" class="nav-group">
          <span class="nav-group-label">{{ t(group.labelKey) }}</span>
          <router-link
            v-for="item in group.items"
            :key="item.path"
            :to="item.path"
            :class="['nav-item', { active: isActive(item.path) }]"
          >
            <el-icon :size="16">
              <component :is="item.icon" />
            </el-icon>
            <span class="nav-item-text">{{ t(item.labelKey) }}</span>
          </router-link>
        </div>
      </template>
    </nav>

    <!-- 底部专家模式开关：把 LNN / 世界模型 / 强化学习等科研入口优雅收拢 -->
    <div class="sidebar-footer">
      <button
        type="button"
        class="expert-switch"
        :class="{ active: expertMode }"
        @click="toggleExpertMode"
      >
        <div class="expert-switch__info">
          <span class="expert-switch__title">专家模式</span>
          <span class="expert-switch__desc">{{ expertMode ? "已展开全部 27 项模块" : "AI 实验室 / 运维" }}</span>
        </div>
        <span class="expert-switch__pill">
          <span class="expert-switch__knob" />
        </span>
      </button>
    </div>
  </aside>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { useRoute } from "vue-router";
import { useI18n } from "vue-i18n";
import { navGroups, primaryWorkflowItems, type PrimaryNavItem } from "@/config/navGroups";

const { t } = useI18n();
const route = useRoute();

const EXPERT_KEY = "lingjing_expert_nav_v1";
const expertMode = ref(false);
try {
  expertMode.value = localStorage.getItem(EXPERT_KEY) === "true";
} catch {
  // 隐私模式下忽略
}

function toggleExpertMode() {
  expertMode.value = !expertMode.value;
  try {
    localStorage.setItem(EXPERT_KEY, String(expertMode.value));
  } catch {
    // 忽略
  }
}

function isActive(path: string): boolean {
  if (path === "/") return route.path === "/";
  return route.path.startsWith(path);
}

function isPrimaryActive(item: PrimaryNavItem): boolean {
  if (item.path === "/") return route.path === "/";
  if (item.matchPrefixes) {
    return item.matchPrefixes.some((prefix) => route.path.startsWith(prefix));
  }
  return route.path.startsWith(item.path);
}
</script>

<style scoped>
.layout-sidebar {
  width: calc(var(--sidebar-width) - 16px);
  height: calc(100vh - 20px);
  position: fixed;
  left: 10px;
  top: 10px;
  background: var(--glass-bg-elevated);
  backdrop-filter: var(--glass-blur);
  -webkit-backdrop-filter: var(--glass-blur);
  border: 1px solid var(--glass-hairline);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-sm);
  display: flex;
  flex-direction: column;
  z-index: 100;
  overflow: hidden;
}

.sidebar-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 16px 16px 14px;
  border-bottom: 1px solid var(--glass-hairline);
  flex-shrink: 0;
}

.brand-meta {
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.brand-name {
  font-size: 0.95rem;
  font-weight: 700;
  color: var(--text-primary);
  letter-spacing: -0.02em;
  line-height: 1.2;
}

.brand-tag {
  font-size: 0.65rem;
  font-family: var(--font-mono);
  color: var(--text-tertiary);
  letter-spacing: 0.02em;
}

.sidebar-nav {
  flex: 1;
  overflow-y: auto;
  padding: 12px 10px;
}

.nav-group {
  margin-bottom: 16px;
}

.nav-group:last-child {
  margin-bottom: 0;
}

.nav-group-label {
  display: block;
  font-size: 0.68rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-tertiary);
  padding: 0 10px;
  margin-bottom: 6px;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 12px;
  border-radius: var(--radius-md);
  color: var(--text-secondary);
  text-decoration: none;
  font-size: 0.84rem;
  font-weight: 500;
  transition: all var(--transition-fast);
  cursor: pointer;
  margin-bottom: 3px;
}

.nav-item:hover {
  background-color: rgba(17, 24, 39, 0.05);
  color: var(--text-primary);
}

.nav-item.active {
  background-color: var(--accent-primary);
  color: #ffffff;
  box-shadow: 0 2px 8px rgba(10, 132, 255, 0.28);
}

.nav-item.active:hover {
  background-color: var(--accent-hover);
  color: #ffffff;
}

.nav-item-text {
  flex: 1;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.nav-item-badge {
  font-size: 0.65rem;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: var(--radius-full);
  background: var(--success-bg);
  color: var(--success-dark);
}

.nav-item.active .nav-item-badge {
  background: rgba(255, 255, 255, 0.22);
  color: #ffffff;
}

.sidebar-footer {
  padding: 10px;
  border-top: 1px solid var(--glass-hairline);
  flex-shrink: 0;
}

.expert-switch {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 10px;
  border-radius: var(--radius-md);
  border: 1px solid transparent;
  background: rgba(17, 24, 39, 0.03);
  cursor: pointer;
  text-align: left;
  transition: all var(--transition-fast);
}

.expert-switch:hover {
  background: rgba(17, 24, 39, 0.06);
}

.expert-switch__info {
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.expert-switch__title {
  font-size: 0.78rem;
  font-weight: 600;
  color: var(--text-primary);
}

.expert-switch__desc {
  font-size: 0.68rem;
  color: var(--text-tertiary);
}

.expert-switch__pill {
  width: 32px;
  height: 18px;
  border-radius: var(--radius-full);
  background: var(--bg-300);
  padding: 2px;
  display: flex;
  align-items: center;
  transition: background var(--transition-fast);
  flex-shrink: 0;
}

.expert-switch.active .expert-switch__pill {
  background: var(--accent-primary);
}

.expert-switch__knob {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: #ffffff;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.2);
  transition: transform var(--transition-fast);
}

.expert-switch.active .expert-switch__knob {
  transform: translateX(14px);
}
</style>
