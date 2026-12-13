<template>
  <div class="workbench-shell">
    <!-- 左栏（3/12）：工艺与特征树 + 内联 AI 物理依据卡 -->
    <section class="wb-panel wb-left">
      <div class="wb-panel__header">
        <span class="wb-panel__title">工艺与特征树</span>
        <span class="wb-badge tabular-nums">{{ activeRoute?.material_type || '6061-T6' }}</span>
      </div>

      <!-- 工艺路线快速切换 -->
      <div v-if="routes.length > 0" class="wb-route-picker">
        <select
          :value="activeRoute?.id ?? ''"
          class="wb-select"
          @change="handleRouteChange"
        >
          <option v-for="r in routes" :key="r.id" :value="r.id">
            {{ r.name }} ({{ r.steps?.length || 0 }}序)
          </option>
        </select>
      </div>

      <div class="wb-panel__body">
        <div
          v-for="(step, idx) in displaySteps"
          :key="idx"
          class="op-card"
          :class="{ active: selectedStepIdx === idx }"
          @click="selectedStepIdx = idx"
        >
          <div class="op-card__top">
            <span class="op-card__name">
              <span class="op-card__seq tabular-nums">OP{{ (idx + 1) * 10 }}</span>
              {{ step.name }}
            </span>
            <span class="op-card__ok">✓</span>
          </div>
          <div class="op-card__meta tabular-nums">
            {{ step.description || '标准铣削特征' }} · {{ step.duration || '4m 20s' }}
          </div>
        </div>

        <!-- 内联 AI 物理依据卡（替代跳去独立“可解释性”页） -->
        <div class="physics-rationale">
          <div class="physics-rationale__title">
            <span class="dot" />
            AI 物理参数依据 · {{ activeRoute?.material_type || '6061-T6' }}
          </div>
          <p class="physics-rationale__text">
            当前工序 <strong class="tabular-nums">{{ displaySteps[selectedStepIdx]?.name || '标准铣削' }}</strong>
            （共 <strong class="tabular-nums">{{ displaySteps.length }}</strong> 序）；
            物理闸门状态：
            <strong class="tabular-nums">{{ gateStatusLabel }}</strong>。
          </p>
        </div>
      </div>
    </section>

    <!-- 中区（5/12）：沉浸式 3D 视口 + 悬浮 Liquid Glass 控制条 -->
    <section class="wb-panel wb-viewport">
      <div class="viewport-grid" />

      <!-- 视口顶部悬浮信息 -->
      <div class="viewport-hud-top">
        <div class="hud-pill">
          <span class="hud-dot" :class="{ running: simPlaying }" />
          <span>3D 体素仿真视口</span>
          <span class="hud-mono tabular-nums">{{ toolpathPreview.summary }}</span>
        </div>
        <div class="hud-pill hud-axes tabular-nums">
          <span style="color: var(--axis-x)">X</span>
          <span style="color: var(--axis-y)">Y</span>
          <span style="color: var(--axis-z)">Z</span>
        </div>
      </div>

      <!-- 中心 3D 零件与动态刀轨视口（随 NC 代码坐标实时重绘） -->
      <div class="viewport-canvas">
        <svg viewBox="0 0 320 220" class="viewport-svg">
          <polygon
            points="160,28 272,84 160,140 48,84"
            fill="rgba(10,132,255,0.12)"
            stroke="rgba(10,132,255,0.68)"
            stroke-width="1.5"
          />
          <polygon
            points="48,84 160,140 160,192 48,136"
            fill="rgba(10,132,255,0.08)"
            stroke="rgba(10,132,255,0.45)"
            stroke-width="1.5"
          />
          <polygon
            points="272,84 160,140 160,192 272,136"
            fill="rgba(10,132,255,0.05)"
            stroke="rgba(10,132,255,0.45)"
            stroke-width="1.5"
          />
          <!-- 动态解析的快移轨迹 -->
          <polyline
            v-if="toolpathPreview.rapidPoints"
            :points="toolpathPreview.rapidPoints"
            fill="none"
            stroke="rgba(255,214,10,0.45)"
            stroke-width="1.2"
            stroke-dasharray="3 3"
          />
          <!-- 动态解析的切削刀轨 -->
          <polyline
            :points="toolpathPreview.cutPoints"
            fill="none"
            :stroke="voxelPassed ? '#30D158' : '#FF9F0A'"
            stroke-width="2"
            stroke-linejoin="round"
          />
          <polygon
            v-if="showVoxelSection"
            points="160,68 206,90 160,112 114,90"
            fill="rgba(48,209,88,0.12)"
            stroke="#30D158"
            stroke-width="1.5"
          />
          <circle
            :cx="toolpathPreview.toolTip.x"
            :cy="toolpathPreview.toolTip.y"
            r="4"
            fill="#FFD60A"
          />
          <line
            :x1="toolpathPreview.toolTip.x"
            y1="16"
            :x2="toolpathPreview.toolTip.x"
            :y2="toolpathPreview.toolTip.y"
            stroke="#FFD60A"
            stroke-width="2.5"
            stroke-linecap="round"
          />
        </svg>
      </div>

      <!-- 底部悬浮 Liquid Glass 控制条 -->
      <div class="viewport-hud-bottom">
        <div class="hud-controls">
          <button
            type="button"
            class="hud-play-btn"
            @click="toggleSimPlay"
          >
            {{ simPlaying ? '❚❚' : '▶' }}
          </button>
          <div class="hud-progress">
            <div class="hud-progress__bar" :style="{ width: simProgress + '%' }" />
          </div>
          <span class="hud-mono tabular-nums">{{ simProgress }}%</span>
          <span class="hud-sep" />
          <button
            type="button"
            class="hud-chip"
            :class="{ active: showVoxelSection }"
            @click="showVoxelSection = !showVoxelSection"
          >
            体素剖切
          </button>
          <button
            type="button"
            class="hud-chip"
            @click="router.push('/simulation')"
          >
            完整仿真 ↗
          </button>
        </div>
      </div>
    </section>

    <!-- 右栏（4/12）：体素物理校验硬闸 + NC 代码与下发 -->
    <section class="wb-panel wb-right">
      <!-- 硬闸结论卡 -->
      <div class="gate-card" :class="voxelPassed ? 'gate-card--pass' : 'gate-card--locked'">
        <div class="gate-card__top">
          <div class="gate-card__status">
            <span class="gate-dot" />
            <span>{{ gateHeadline }}</span>
          </div>
          <button
            type="button"
            class="gate-verify-btn"
            :disabled="checking"
            @click="runQuickVoxelCheck"
          >
            {{ checking ? '校验中...' : voxelPassed ? '重新校验' : '立即校验' }}
          </button>
        </div>
        <div v-if="gateMessage" class="gate-message">
          {{ gateMessage }}
        </div>
        <div class="gate-metrics tabular-nums">
          <div class="gate-metric">
            <span class="gate-metric__label">碰撞检测</span>
            <span class="gate-metric__val">
              {{ gateStatus === 'pending' ? '待检' : `${collisionCount} 次` }}
            </span>
          </div>
          <div class="gate-metric">
            <span class="gate-metric__label">材料去除</span>
            <span class="gate-metric__val">
              {{ removedVoxels !== null ? `${removedVoxels} 体素` : '--' }}
            </span>
          </div>
          <div class="gate-metric">
            <span class="gate-metric__label">控制器方言</span>
            <select
              v-model="selectedController"
              aria-label="控制器方言"
              class="gate-dialect-select"
              @change="resetGateOnChange"
            >
              <option value="fanuc_0i">Fanuc 0i</option>
              <option value="gsk_980_25i">GSK 980/25i</option>
              <option value="hnc_848_22">华中 HNC-848</option>
              <option value="knd_1000_2000_3000">凯恩帝 KND</option>
              <option value="siemens_840d">Siemens 840D</option>
            </select>
          </div>
        </div>
      </div>

      <!-- NC 代码查看器 -->
      <div class="nc-header">
        <span>NC 代码 · {{ activeRoute?.name || '默认加工程序' }}</span>
        <span class="nc-meta tabular-nums">
          {{ previewSource === 'live' ? '实时方言引擎' : '离线示例' }} · {{ ncLines.length }} 行
        </span>
      </div>
      <div class="nc-editor tabular-nums">
        <div
          v-for="(line, i) in ncLines"
          :key="i"
          class="nc-line"
          :class="{ highlight: i === selectedStepIdx + 3 }"
        >
          <span class="nc-ln">{{ String(i + 1).padStart(3, '0') }}</span>
          <span class="nc-code">{{ line }}</span>
        </div>
      </div>

      <!-- DNC 硬闸下发唯一主按钮 -->
      <div class="wb-footer">
        <button
          type="button"
          class="dnc-dispatch-btn"
          :disabled="!voxelPassed"
          @click="handleDispatch"
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">
            <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
          </svg>
          <span>{{ voxelPassed ? 'DNC 安全下发至机床' : '请先通过体素物理校验' }}</span>
        </button>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import http from '@/utils/http'
import { API_CONFIG, buildApiPath } from '@/config/api'

export interface WorkbenchStep {
  name: string
  description: string
  duration: string
}

export interface WorkbenchRoute {
  id: number
  name: string
  material_type: string
  steps: WorkbenchStep[]
}

const props = defineProps<{
  routes: WorkbenchRoute[]
  selectedRouteId?: number | null
}>()

const emit = defineEmits<{
  'select-route': [id: number]
}>()

const router = useRouter()
const selectedStepIdx = ref(0)
const selectedController = ref('fanuc_0i')
const gateStatus = ref<'pending' | 'checking' | 'passed' | 'blocked'>('pending')
const checking = ref(false)
const collisionCount = ref(0)
const removedVoxels = ref<number | null>(null)
const gateMessage = ref('')
const liveNcOutput = ref<string | null>(null)
const previewSource = ref<'live' | 'fallback'>('fallback')
const showVoxelSection = ref(true)
const simPlaying = ref(false)
const simProgress = ref(0)
let simTimer: ReturnType<typeof setInterval> | null = null

const voxelPassed = computed(() => gateStatus.value === 'passed')

const gateStatusLabel = computed(() => {
  if (gateStatus.value === 'passed') return '已通过体素校验'
  if (gateStatus.value === 'checking') return '正在执行体素仿真'
  if (gateStatus.value === 'blocked') return '校验未通过（已拦截）'
  return '待体素物理校验'
})

const gateHeadline = computed(() => {
  if (gateStatus.value === 'passed') return '体素物理校验：已放行'
  if (gateStatus.value === 'checking') return '体素物理校验：仿真中...'
  if (gateStatus.value === 'blocked') return '硬闸拦截：校验未通过'
  return '硬闸锁定：等待物理校验'
})

const activeRoute = computed<WorkbenchRoute | null>(() => {
  if (props.routes.length === 0) return null
  if (props.selectedRouteId != null) {
    const found = props.routes.find((r) => r.id === props.selectedRouteId)
    if (found) return found
  }
  return props.routes[0]
})

const displaySteps = computed<WorkbenchStep[]>(() => {
  if (activeRoute.value?.steps && activeRoute.value.steps.length > 0) {
    return activeRoute.value.steps
  }
  return [
    { name: '型腔粗铣', description: 'Ø12 立铣刀 · S4200 · F1200', duration: '7m 20s' },
    { name: '侧壁半精铣', description: 'Ø8 精铣刀 · S6800 · F950', duration: '6m 10s' },
    { name: '4×M6 钻孔攻丝', description: 'Ø5.0 钻头 · S1800 · F240', duration: '5m 10s' },
  ]
})

const ncLines = computed(() => {
  if (liveNcOutput.value && liveNcOutput.value.trim()) {
    return liveNcOutput.value.trim().split(/\r?\n/)
  }
  return [
    '%',
    `O1042 (${(activeRoute.value?.name || 'DEMO_PART').toUpperCase()} - ${selectedController.value.toUpperCase()})`,
    'G90 G17 G40 G49 G80',
    'T01 M06 (EM12_FLAT)',
    'G54 G00 X0.000 Y0.000 S4200 M03',
    'G43 Z50.000 H01 M08',
    'G01 Z-2.500 F450',
    'G01 X84.200 Y12.000 F1200',
    'G03 X96.200 Y24.000 R12.000',
    'G00 Z50.000',
    'M05',
    'M30',
    '%',
  ]
})

const toolpathPreview = computed(() => {
  let x = 0
  let y = 0
  let z = 50
  let mode: 'rapid' | 'cut' = 'rapid'
  const rapidPts: Array<{ x: number; y: number; z: number }> = []
  const cutPts: Array<{ x: number; y: number; z: number }> = []

  for (const raw of ncLines.value) {
    const line = raw.replace(/\([^)]*\)/g, '').split(';')[0].trim()
    if (!line) continue
    if (/\bG0?0\b/i.test(line)) mode = 'rapid'
    else if (/\bG0?[123]\b/i.test(line)) mode = 'cut'

    const xm = line.match(/X(-?\d+(?:\.\d+)?)/i)
    const ym = line.match(/Y(-?\d+(?:\.\d+)?)/i)
    const zm = line.match(/Z(-?\d+(?:\.\d+)?)/i)
    if (!xm && !ym && !zm) continue

    if (xm) x = parseFloat(xm[1])
    if (ym) y = parseFloat(ym[1])
    if (zm) z = parseFloat(zm[1])

    const pt = { x, y, z }
    if (mode === 'rapid') rapidPts.push(pt)
    else cutPts.push(pt)
  }

  const allPts = [...rapidPts, ...cutPts]
  if (allPts.length === 0) {
    return {
      rapidPoints: '',
      cutPoints: '160,54 232,90 160,126 88,90 160,54',
      toolTip: { x: 160, y: 90 },
      summary: '0 段运动',
    }
  }

  const xs = allPts.map((p) => p.x)
  const ys = allPts.map((p) => p.y)
  const minX = Math.min(...xs)
  const maxX = Math.max(...xs)
  const minY = Math.min(...ys)
  const maxY = Math.max(...ys)
  const spanX = Math.max(maxX - minX, 1)
  const spanY = Math.max(maxY - minY, 1)

  const project = (p: { x: number; y: number; z: number }) => {
    const nx = (p.x - minX) / spanX - 0.5
    const ny = (p.y - minY) / spanY - 0.5
    const sx = 160 + (nx - ny) * 90
    const sy = 96 + (nx + ny) * 42 - Math.min(Math.max(p.z, -20), 60) * 0.25
    return `${sx.toFixed(1)},${sy.toFixed(1)}`
  }

  const lastPt = cutPts[cutPts.length - 1] ?? rapidPts[rapidPts.length - 1]
  const [tipX, tipY] = project(lastPt).split(',').map(Number)
  return {
    rapidPoints: rapidPts.map(project).join(' '),
    cutPoints: (cutPts.length ? cutPts : rapidPts).map(project).join(' '),
    toolTip: { x: tipX, y: tipY },
    summary: `${cutPts.length} 切削段 · ${Math.round(maxX - minX)}×${Math.round(maxY - minY)}mm`,
  }
})

async function fetchDialectPreview() {
  try {
    const res = await http.post(
      buildApiPath(API_CONFIG.V1, '/postprocessor/dialects/preview'),
      {
        dialect_id: selectedController.value,
        program_number: activeRoute.value ? 1000 + (activeRoute.value.id % 8999) : 1042,
        safe_z_height: 50.0,
        decimal_places: 3,
      },
    )
    const payload = res.data?.data ?? res.data ?? {}
    if (typeof payload.output === 'string' && payload.output.trim()) {
      liveNcOutput.value = payload.output
      previewSource.value = 'live'
      return
    }
  } catch {
    // 后端未启动或离线时平滑降级到示例预览，标注来源为离线示例
  }
  liveNcOutput.value = null
  previewSource.value = 'fallback'
}

function resetGateOnChange() {
  gateStatus.value = 'pending'
  collisionCount.value = 0
  removedVoxels.value = null
  gateMessage.value = ''
  simProgress.value = 0
  void fetchDialectPreview()
}

function handleRouteChange(e: Event) {
  const id = Number((e.target as HTMLSelectElement).value)
  if (Number.isFinite(id)) {
    emit('select-route', id)
    resetGateOnChange()
  }
}

onMounted(() => {
  void fetchDialectPreview()
})

function toggleSimPlay() {
  simPlaying.value = !simPlaying.value
  if (simPlaying.value) {
    simTimer = setInterval(() => {
      simProgress.value = simProgress.value >= 100 ? 0 : simProgress.value + 4
    }, 180)
  } else if (simTimer) {
    clearInterval(simTimer)
    simTimer = null
  }
}

async function runQuickVoxelCheck() {
  if (checking.value) return
  checking.value = true
  gateStatus.value = 'checking'
  gateMessage.value = ''

  try {
    const res = await http.post(buildApiPath(API_CONFIG.SIMULATION, '/run'), {
      project_id: activeRoute.value ? `route_${activeRoute.value.id}` : 'default',
      voxel_size: 1.0,
      tool_diameter: 10.0,
      tool_length: 50.0,
      tool_type: 'flat',
      gcode: ncLines.value.join('\n'),
      safe_z_height: 50.0,
    })
    const payload = res.data?.data ?? res.data ?? {}
    const collided = Boolean(payload.collision_detected)
    const count = Number(payload.collision_details?.count ?? (collided ? 1 : 0))
    const removed = Number(
      payload.removed_voxel_count ?? payload.simulation_result?.removed_voxel_count ?? 0,
    )

    collisionCount.value = count
    removedVoxels.value = removed
    simProgress.value = 100

    if (collided || count > 0) {
      gateStatus.value = 'blocked'
      gateMessage.value = `检测到 ${count} 处碰撞风险，DNC 硬闸保持锁定`
      ElMessage.error(gateMessage.value)
    } else if (removed <= 0) {
      gateStatus.value = 'blocked'
      gateMessage.value = '空切拦截：未检测到有效材料去除，请检查刀路与毛坯基准'
      ElMessage.warning(gateMessage.value)
    } else {
      gateStatus.value = 'passed'
      gateMessage.value = `体素去除 ${removed} 格，0 碰撞，DNC 硬闸已解锁`
      ElMessage.success('体素物理校验通过：0 撞刀、0 过切，DNC 硬闸已解锁')
    }
  } catch (err: unknown) {
    gateStatus.value = 'blocked'
    collisionCount.value = 0
    removedVoxels.value = null
    const errText = err instanceof Error ? err.message : '仿真服务连接失败'
    gateMessage.value = `校验失败（fail-closed 硬闸保持锁定）：${errText}`
    ElMessage.error(gateMessage.value)
  } finally {
    checking.value = false
  }
}

function handleDispatch() {
  if (!voxelPassed.value) return
  ElMessage.success('校验通行证有效，正在跳转车间下发台')
  router.push('/equipment-monitor')
}

onBeforeUnmount(() => {
  if (simTimer) clearInterval(simTimer)
})
</script>

<style scoped>
.workbench-shell {
  display: grid;
  grid-template-columns: 3fr 5fr 4fr;
  gap: 12px;
  min-height: 560px;
  height: calc(100vh - 172px);
}

.wb-panel {
  border-radius: var(--radius-xl);
  border: 1px solid var(--glass-hairline);
  background: var(--glass-bg-elevated);
  backdrop-filter: var(--glass-blur);
  -webkit-backdrop-filter: var(--glass-blur);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.wb-panel__header {
  padding: 12px 14px;
  border-bottom: 1px solid var(--glass-hairline);
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.wb-panel__title {
  font-size: 0.8rem;
  font-weight: 600;
  color: var(--text-primary);
}

.wb-badge {
  font-family: var(--font-mono);
  font-size: 0.7rem;
  padding: 2px 7px;
  border-radius: var(--radius-full);
  background: var(--bg-100);
  color: var(--text-secondary);
}

.wb-route-picker {
  padding: 10px 12px 0;
}

.wb-select {
  width: 100%;
  height: 32px;
  padding: 0 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-light);
  background: var(--bg-0);
  color: var(--text-primary);
  font-size: 0.78rem;
}

.wb-panel__body {
  padding: 12px;
  flex: 1;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.op-card {
  padding: 10px 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--bg-200);
  background: var(--bg-50);
  cursor: pointer;
  transition: all var(--transition-fast);
}

.op-card:hover {
  border-color: var(--accent-border);
}

.op-card.active {
  background: var(--info-bg);
  border-color: rgba(10, 132, 255, 0.35);
}

.op-card__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 3px;
}

.op-card__name {
  font-size: 0.8rem;
  font-weight: 600;
  color: var(--text-primary);
}

.op-card__seq {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  color: var(--accent-primary);
  margin-right: 4px;
}

.op-card__ok {
  font-size: 0.75rem;
  color: var(--success-dark);
  font-weight: 600;
}

.op-card__meta {
  font-size: 0.7rem;
  color: var(--text-secondary);
}

.physics-rationale {
  margin-top: auto;
  padding: 11px 12px;
  border-radius: var(--radius-md);
  background: var(--bg-100);
  border: 1px solid var(--glass-hairline);
}

.physics-rationale__title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 0.72rem;
  font-weight: 600;
  color: var(--accent-primary);
  margin-bottom: 4px;
}

.physics-rationale__title .dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent-primary);
}

.physics-rationale__text {
  margin: 0;
  font-size: 0.72rem;
  line-height: 1.5;
  color: var(--text-secondary);
}

/* 3D 视口 */
.wb-viewport {
  background: var(--bg-3d-viewer);
  border-color: rgba(255, 255, 255, 0.12);
  position: relative;
  justify-content: space-between;
  color: #ffffff;
}

.viewport-grid {
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(to right, rgba(128, 145, 175, 0.08) 1px, transparent 1px),
    linear-gradient(to bottom, rgba(128, 145, 175, 0.08) 1px, transparent 1px);
  background-size: 28px 28px;
}

.viewport-hud-top,
.viewport-hud-bottom {
  position: relative;
  z-index: 2;
  padding: 12px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.viewport-hud-bottom {
  justify-content: center;
}

.hud-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 5px 12px;
  border-radius: var(--radius-full);
  background: rgba(255, 255, 255, 0.1);
  border: 1px solid rgba(255, 255, 255, 0.16);
  backdrop-filter: blur(16px);
  font-size: 0.74rem;
}

.hud-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #30d158;
}

.hud-dot.running {
  box-shadow: 0 0 8px #30d158;
}

.hud-mono {
  font-family: var(--font-mono);
  font-size: 0.7rem;
  color: rgba(255, 255, 255, 0.72);
}

.hud-axes {
  font-family: var(--font-mono);
  font-weight: 600;
}

.viewport-canvas {
  position: relative;
  z-index: 2;
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 12px;
}

.viewport-svg {
  width: 100%;
  max-width: 340px;
}

.hud-controls {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  padding: 6px 12px;
  border-radius: var(--radius-full);
  background: rgba(255, 255, 255, 0.11);
  border: 1px solid rgba(255, 255, 255, 0.2);
  backdrop-filter: blur(18px);
}

.hud-play-btn {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  border: none;
  background: rgba(255, 255, 255, 0.18);
  color: #ffffff;
  font-size: 0.7rem;
  cursor: pointer;
}

.hud-progress {
  width: 96px;
  height: 5px;
  border-radius: var(--radius-full);
  background: rgba(255, 255, 255, 0.2);
  overflow: hidden;
}

.hud-progress__bar {
  height: 100%;
  background: #30d158;
  transition: width 0.15s linear;
}

.hud-sep {
  width: 1px;
  height: 14px;
  background: rgba(255, 255, 255, 0.2);
}

.hud-chip {
  border: none;
  background: rgba(255, 255, 255, 0.1);
  color: #ffffff;
  font-size: 0.7rem;
  padding: 3px 9px;
  border-radius: var(--radius-full);
  cursor: pointer;
}

.hud-chip.active {
  background: var(--accent-primary);
}

/* 右栏：硬闸 + NC 代码 */
.gate-card {
  padding: 12px 14px;
  border-bottom: 1px solid var(--glass-hairline);
}

.gate-card--pass {
  background: var(--success-bg);
}

.gate-card--locked {
  background: var(--error-bg);
}

.gate-card__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.gate-card__status {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 0.78rem;
  font-weight: 600;
  color: var(--text-primary);
}

.gate-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--success);
}

.gate-card--locked .gate-dot {
  background: var(--error);
}

.gate-verify-btn {
  border: 1px solid var(--border-light);
  background: var(--bg-0);
  color: var(--text-primary);
  font-size: 0.7rem;
  font-weight: 500;
  padding: 3px 9px;
  border-radius: var(--radius-full);
  cursor: pointer;
}

.gate-metrics {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 6px;
}

.gate-metric {
  background: var(--bg-0);
  border: 1px solid var(--glass-hairline);
  border-radius: var(--radius-sm);
  padding: 6px;
  text-align: center;
}

.gate-metric__label {
  display: block;
  font-size: 0.65rem;
  color: var(--text-secondary);
}

.gate-metric__val {
  font-size: 0.75rem;
  font-weight: 600;
  color: var(--text-primary);
}

.gate-message {
  font-size: 0.7rem;
  color: var(--text-secondary);
  margin-bottom: 8px;
  line-height: 1.4;
}

.gate-dialect-select {
  width: 100%;
  border: none;
  background: transparent;
  font-size: 0.72rem;
  font-weight: 600;
  color: var(--text-primary);
  text-align: center;
  cursor: pointer;
}

.nc-header {
  padding: 8px 14px;
  border-bottom: 1px solid var(--glass-hairline);
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 0.75rem;
  font-weight: 600;
}

.nc-meta {
  font-family: var(--font-mono);
  font-size: 0.7rem;
  color: var(--text-tertiary);
}

.nc-editor {
  flex: 1;
  background: var(--bg-code);
  color: var(--text-code);
  padding: 10px 0;
  font-family: var(--font-mono);
  font-size: 0.72rem;
  line-height: 1.6;
  overflow-y: auto;
}

.nc-line {
  padding: 1px 14px;
  display: flex;
  gap: 12px;
}

.nc-line.highlight {
  background: rgba(10, 132, 255, 0.18);
  border-left: 2px solid #30d158;
}

.nc-ln {
  color: var(--text-code-muted);
  user-select: none;
}

.wb-footer {
  padding: 10px 12px;
  border-top: 1px solid var(--glass-hairline);
  background: var(--bg-0);
}

.dnc-dispatch-btn {
  width: 100%;
  height: 38px;
  border-radius: var(--radius-md);
  border: none;
  background: var(--accent-primary);
  color: #ffffff;
  font-size: 0.8rem;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  cursor: pointer;
  transition: background var(--transition-fast);
}

.dnc-dispatch-btn:hover:not(:disabled) {
  background: var(--accent-hover);
}

.dnc-dispatch-btn:disabled {
  background: var(--bg-300);
  color: var(--text-secondary);
  cursor: not-allowed;
}

@media (max-width: 1120px) {
  .workbench-shell {
    grid-template-columns: 1fr;
    height: auto;
  }
  .wb-viewport {
    min-height: 320px;
  }
}
</style>
