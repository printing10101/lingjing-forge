<template>
  <section class="welcome-banner">
    <div class="launcher-top">
      <div class="banner-text">
        <div class="launcher-kicker">
          <span class="launcher-kicker__dot" />
          <span>桌面级制造物理 AI · 每一行 G 代码均经物理校验</span>
        </div>
        <h2>{{ greeting }}{{ t('home.greetingOperator') }}</h2>
        <p class="banner-date tabular-nums">
          {{ currentDateTime }} · 推理与工艺数据全程本地存储
        </p>
      </div>

      <div class="launcher-actions">
        <button
          type="button"
          class="launcher-btn launcher-btn--primary"
          @click="router.push('/process-planning')"
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">
            <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
            <polyline points="17 8 12 3 7 8" />
            <line x1="12" y1="3" x2="12" y2="15" />
          </svg>
          <span>进入工艺编程</span>
        </button>
        <button
          type="button"
          class="launcher-btn launcher-btn--secondary"
          @click="router.push('/nl-modeling')"
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z" />
            <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
          </svg>
          <span>自然语言建模</span>
        </button>
      </div>
    </div>

    <!-- 5 步物理 AI 校验流水线：3 秒看懂“图纸进、代码出、物理闸门兜底” -->
    <div class="pipeline-strip">
      <div class="pipeline-header">
        <span class="pipeline-title">物理校验主线（AI 起草 → 物理把关 → 硬闸放行）</span>
        <span class="pipeline-status">
          <span class="pipeline-status__dot" />
          体素硬闸门就绪
        </span>
      </div>

      <div class="pipeline-grid">
        <div
          v-for="step in pipelineSteps"
          :key="step.index"
          class="pipeline-step"
          :class="{ 'pipeline-step--gate': step.isGate, 'pipeline-step--action': step.isAction }"
          @click="router.push(step.route)"
        >
          <div class="pipeline-step__top">
            <span class="pipeline-step__num tabular-nums">{{ step.index }}</span>
            <span class="pipeline-step__tag">{{ step.tag }}</span>
          </div>
          <div class="pipeline-step__name">{{ step.title }}</div>
          <div class="pipeline-step__desc">{{ step.desc }}</div>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'

defineProps<{
  greeting: string
  currentDateTime: string
}>()

const { t } = useI18n()
const router = useRouter()

const pipelineSteps = [
  {
    index: '01',
    tag: 'CAD',
    title: '图纸与特征解析',
    desc: 'STEP / DXF / 语义建模',
    route: '/nl-modeling',
    isGate: false,
    isAction: false,
  },
  {
    index: '02',
    tag: 'AI',
    title: '智能工艺规划',
    desc: '避开颤振不稳定区',
    route: '/process-planning',
    isGate: false,
    isAction: false,
  },
  {
    index: '03',
    tag: 'CAM',
    title: '刀轨与 NC 生成',
    desc: '11 种控制器方言',
    route: '/toolpath-editor',
    isGate: false,
    isAction: false,
  },
  {
    index: '04',
    tag: '硬闸',
    title: '体素物理校验',
    desc: '撞刀 / 过切强制拦截',
    route: '/simulation',
    isGate: true,
    isAction: false,
  },
  {
    index: '05',
    tag: 'DNC →',
    title: '安全下发机床',
    desc: '附带哈希审计通行证',
    route: '/equipment-monitor',
    isGate: false,
    isAction: true,
  },
]
</script>

<style scoped>
.welcome-banner {
  background: var(--glass-bg-elevated);
  backdrop-filter: var(--glass-blur);
  -webkit-backdrop-filter: var(--glass-blur);
  border: 1px solid var(--glass-hairline);
  border-radius: var(--radius-xl);
  padding: 22px 24px;
  box-shadow: var(--shadow-xs);
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.launcher-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.launcher-kicker {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 0.74rem;
  font-weight: 600;
  color: var(--accent-primary);
  margin-bottom: 6px;
}

.launcher-kicker__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent-primary);
}

.banner-text h2 {
  margin: 0 0 4px;
  font-size: 1.25rem;
  font-weight: 600;
  color: var(--text-primary);
  letter-spacing: -0.02em;
}

.banner-date {
  margin: 0;
  font-size: 0.78rem;
  color: var(--text-secondary);
}

.launcher-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.launcher-btn {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 36px;
  padding: 0 16px;
  border-radius: var(--radius-md);
  font-size: 0.8rem;
  font-weight: 600;
  cursor: pointer;
  transition: all var(--transition-fast);
  border: 1px solid transparent;
}

.launcher-btn--primary {
  background: var(--accent-primary);
  color: #ffffff;
  box-shadow: 0 2px 8px rgba(10, 132, 255, 0.25);
}

.launcher-btn--primary:hover {
  background: var(--accent-hover);
  transform: translateY(-1px);
}

.launcher-btn--secondary {
  background: var(--bg-100);
  border-color: var(--border-light);
  color: var(--text-primary);
}

.launcher-btn--secondary:hover {
  border-color: var(--accent-border);
  color: var(--accent-primary);
}

/* 5 步物理流水线 */
.pipeline-strip {
  padding-top: 16px;
  border-top: 1px solid var(--glass-hairline);
}

.pipeline-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.pipeline-title {
  font-size: 0.75rem;
  font-weight: 600;
  color: var(--text-secondary);
}

.pipeline-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 0.72rem;
  font-weight: 600;
  color: var(--success-dark);
}

.pipeline-status__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--success);
}

.pipeline-grid {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 10px;
}

.pipeline-step {
  padding: 12px;
  border-radius: var(--radius-md);
  background: var(--bg-50);
  border: 1px solid var(--bg-200);
  cursor: pointer;
  transition: all var(--transition-fast);
}

.pipeline-step:hover {
  border-color: var(--accent-border);
  transform: translateY(-1px);
  box-shadow: var(--shadow-xs);
}

.pipeline-step--gate {
  background: var(--success-bg);
  border-color: rgba(40, 205, 65, 0.28);
}

.pipeline-step--action {
  background: var(--info-bg);
  border-color: rgba(10, 132, 255, 0.26);
}

.pipeline-step__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
}

.pipeline-step__num {
  font-family: var(--font-mono);
  font-size: 0.7rem;
  font-weight: 600;
  color: var(--text-tertiary);
}

.pipeline-step--gate .pipeline-step__num {
  color: var(--success-dark);
}

.pipeline-step--action .pipeline-step__num {
  color: var(--accent-primary);
}

.pipeline-step__tag {
  font-size: 0.65rem;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: var(--radius-full);
  background: var(--bg-0);
  color: var(--text-secondary);
  border: 1px solid var(--bg-200);
}

.pipeline-step--gate .pipeline-step__tag {
  color: var(--success-dark);
  border-color: rgba(40, 205, 65, 0.3);
}

.pipeline-step--action .pipeline-step__tag {
  color: var(--accent-primary);
  border-color: rgba(10, 132, 255, 0.3);
}

.pipeline-step__name {
  font-size: 0.8rem;
  font-weight: 600;
  color: var(--text-primary);
  margin-bottom: 2px;
}

.pipeline-step__desc {
  font-size: 0.7rem;
  color: var(--text-secondary);
}

@media (max-width: 1024px) {
  .pipeline-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>
