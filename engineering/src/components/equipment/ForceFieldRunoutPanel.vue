<template>
  <el-card class="force-field-card" shadow="never">
    <template #header>
      <div class="ff-header">
        <div>
          <strong>无编码器-无测力计切削力场重构与逐齿跳动诊断</strong>
          <span class="ff-sub">
            4x 齿频锁相 + 1x 四象限消歧 · 免锤击连续物理频率 FRF 跨转速迁移
          </span>
        </div>
        <div class="ff-actions">
          <el-button size="small" type="primary" :loading="loading" @click="runBoth">
            运行诊断与跨转速迁移
          </el-button>
        </div>
      </div>
    </template>

    <div class="ff-controls">
      <div class="ff-control-item">
        <span>逐齿偏心强度 ({{ overload.toFixed(2) }})</span>
        <el-slider v-model="overload" :min="0" :max="1.2" :step="0.05" style="width: 180px" />
      </div>
      <div class="ff-control-item">
        <span>源转速 → 目标转速 (RPM)</span>
        <el-input-number v-model="sourceRpm" :min="500" :max="12000" :step="250" size="small" />
        <span>→</span>
        <el-input-number v-model="targetRpm" :min="500" :max="15000" :step="250" size="small" />
      </div>
    </div>

    <el-alert
      v-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      :closable="true"
      class="ff-alert"
      @close="errorMsg = ''"
    />

    <div v-if="runoutResult || frfResult" class="ff-grid">
      <!-- 左栏：未标定振动角域 4x+1x 诊断 -->
      <div v-if="runoutResult" class="ff-pane">
        <div class="ff-pane__head">
          <span>未标定三向振动逐齿诊断</span>
          <el-tag :type="riskTag(runoutResult.risk_level)" size="small">
            风险：{{ runoutResult.risk_level.toUpperCase() }} · 不均度 {{ runoutResult.imbalance_pct }}%
          </el-tag>
        </div>
        <p class="ff-boundary">
          标定状态：{{ runoutResult.force_calibrated ? "已标定物理力" : "未标定振动包络（非牛顿力，禁止冒充切削力）" }}
          · 主载刀齿：第 {{ runoutResult.dominant_tooth }} 齿
        </p>
        <div class="tooth-bars">
          <div
            v-for="(val, idx) in runoutResult.tooth_peaks"
            :key="`raw-${idx}`"
            class="tooth-bar-row"
          >
            <span>T{{ idx + 1 }}</span>
            <div class="bar-track">
              <div
                class="bar-fill"
                :class="{ 'bar-fill--dominant': idx + 1 === runoutResult.dominant_tooth }"
                :style="{ width: `${pct(val, maxRawPeak)}%` }"
              />
            </div>
            <span class="bar-val">{{ val.toFixed(2) }}</span>
          </div>
        </div>
      </div>

      <!-- 右栏：跨转速 FRF 物理力场迁移 -->
      <div v-if="frfResult?.target_diagnosis" class="ff-pane">
        <div class="ff-pane__head">
          <span>FRF 迁移力场预测 ({{ frfResult.source_rpm }} → {{ frfResult.target_rpm }} RPM)</span>
          <el-tag type="success" size="small">
            {{ frfResult.target_diagnosis.calibration_mode }} · 单位 {{ frfResult.target_diagnosis.unit }}
          </el-tag>
        </div>
        <p class="ff-boundary">
          目标阶次频率：{{ frfResult.target_freqs_hz.join(" / ") }} Hz
          <span v-if="frfResult.extrapolated_beyond_source_band">（含频带外核插值外推，需试切复核）</span>
        </p>
        <div class="tooth-bars">
          <div
            v-for="(val, idx) in frfResult.target_diagnosis.tooth_peaks"
            :key="`frf-${idx}`"
            class="tooth-bar-row"
          >
            <span>T{{ idx + 1 }}</span>
            <div class="bar-track">
              <div
                class="bar-fill bar-fill--force"
                :class="{ 'bar-fill--dominant': idx + 1 === frfResult.target_diagnosis.dominant_tooth }"
                :style="{ width: `${pct(val, maxForcePeak)}%` }"
              />
            </div>
            <span class="bar-val">{{ val.toFixed(1) }} N</span>
          </div>
        </div>
      </div>
    </div>
  </el-card>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import {
  diagnoseRunoutDemo,
  transferFrfDemo,
  type RunoutDiagnosisResult,
  type TransferFrfResult,
} from "@/api/forceField";

const loading = ref(false);
const errorMsg = ref("");
const overload = ref(0.55);
const sourceRpm = ref(2250);
const targetRpm = ref(3600);
const runoutResult = ref<RunoutDiagnosisResult | null>(null);
const frfResult = ref<TransferFrfResult | null>(null);

const maxRawPeak = computed(() =>
  Math.max(...(runoutResult.value?.tooth_peaks ?? [1]), 1e-6),
);
const maxForcePeak = computed(() =>
  Math.max(...(frfResult.value?.target_diagnosis?.tooth_peaks ?? [1]), 1e-6),
);

function pct(val: number, max: number): number {
  return Math.min(100, Math.max(4, Math.round((val / max) * 100)));
}

function riskTag(level: string): "success" | "warning" | "danger" {
  if (level === "critical") return "danger";
  if (level === "warning") return "warning";
  return "success";
}

async function runBoth(): Promise<void> {
  loading.value = true;
  errorMsg.value = "";
  try {
    const [r, f] = await Promise.all([
      diagnoseRunoutDemo({ demo_runout_overload: overload.value }),
      transferFrfDemo({
        source_rpm: sourceRpm.value,
        target_rpm: targetRpm.value,
        demo_runout_overload: overload.value,
      }),
    ]);
    runoutResult.value = r;
    frfResult.value = f;
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : "力场诊断接口调用失败";
  } finally {
    loading.value = false;
  }
}
</script>

<style scoped>
.force-field-card {
  margin-top: 20px;
}
.ff-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.ff-sub {
  margin-left: 10px;
  font-size: 12px;
  color: var(--text-secondary, #64748b);
}
.ff-controls {
  display: flex;
  gap: 24px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.ff-control-item {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 13px;
}
.ff-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
.ff-pane {
  padding: 14px;
  border: 1px solid var(--border-light, #e2e8f0);
  border-radius: 10px;
}
.ff-pane__head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-weight: 600;
  font-size: 14px;
}
.ff-boundary {
  font-size: 12px;
  color: #475569;
  margin: 8px 0 12px;
}
.tooth-bars {
  display: grid;
  gap: 8px;
}
.tooth-bar-row {
  display: grid;
  grid-template-columns: 32px 1fr 72px;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}
.bar-track {
  height: 10px;
  background: #edf2f7;
  border-radius: 999px;
  overflow: hidden;
}
.bar-fill {
  height: 100%;
  background: #3b82f6;
}
.bar-fill--force {
  background: #0d9488;
}
.bar-fill--dominant {
  background: #dc2626;
}
.bar-val {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.ff-alert {
  margin-bottom: 12px;
}
@media (max-width: 900px) {
  .ff-grid {
    grid-template-columns: 1fr;
  }
}
</style>
