<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue";
import { API_CONFIG } from "@/config/api";
import http from "@/utils/http";

type Feature = {
  feature_id: string;
  type: "hole" | "rect_pocket";
  x: number;
  y: number;
  depth: number;
  length: number;
  width: number;
  diameter: number;
  status: string;
  residual_ratio: number | null;
};
interface Check {
  status: string;
  scope?: string;
  source?: string;
  voxel_size_mm?: number;
  stock?: {
    x_min: number;
    y_min: number;
    length: number;
    width: number;
    height: number;
  };
  features?: Feature[];
  remaining_mm3?: number;
  overcut_mm3?: number | null;
  overcut_samples?: number[][];
  projection?: {
    x: number;
    y: number;
    width: number;
    height: number;
    remaining: number;
    overcut: number;
  }[];
}
interface Task {
  task_id: string;
  status: string;
  geometry_check: Check;
  target_machine_id: string;
  machine_profile_id: string;
  voxel_tool_diameter_mm: number;
  voxel_tool_source: string;
  voxel_check_passed: boolean | null;
  kinematics_check_passed: boolean | null;
  warnings: string[];
  errors: string[];
  error_message: string;
}
const labels: Record<string, string> = {
  not_run: "未执行",
  unsupported: "循环未完整展开",
  unresolved: "分辨率不足",
  passed: "通过",
  partial: "部分检查完成",
  failed: "失败",
  undercut: "残留材料",
  pending: "等待执行",
  running: "计算中",
  validated: "待审核",
  reviewed: "已审核",
  succeeded: "已确认",
  cancelled: "已取消",
  timeout: "超时",
  explicit: "人工提供",
  report: "阶段 6 报告",
  actual: "人工提供",
  config_default: "配置默认值",
  default: "默认毛坯",
};
const url = API_CONFIG.V1 + "/cam-validation/tasks";
const upstream = ref("");
const device = ref("");
const diameter = ref<number>();
const definition = ref("");
const lookup = ref("");
const busy = ref(false);
const error = ref("");
const task = ref<Task>();
const selected = ref("");
const check = computed(() => task.value?.geometry_check);
const stock = computed(() => check.value?.stock);
const rows = computed(() => check.value?.features ?? []);
const orderedRows = computed(() =>
  [...rows.value].sort(
    (a, b) =>
      Number(b.feature_id === selected.value) -
      Number(a.feature_id === selected.value),
  ),
);
const messages = computed(() => [
  ...new Set(
    [
      task.value?.error_message,
      ...(task.value?.errors ?? []),
      ...(task.value?.warnings ?? []),
    ].filter(Boolean),
  ),
]);
const verdict = (value: boolean | null) =>
  value == null ? "未执行" : value ? "通过" : "未通过";
const tone = (status: string) =>
  status === "passed"
    ? "good"
    : ["failed", "undercut"].includes(status)
      ? "bad"
      : "warn";
const peak = computed(() =>
  Math.max(
    1,
    ...(check.value?.projection ?? []).map(
      (cell) => cell.remaining + cell.overcut,
    ),
  ),
);
function copyTarget() {
  if (!stock.value || !check.value) return;
  const features = rows.value.map((f) => ({
    type: f.type,
    feature_id: f.feature_id,
    x: f.x,
    y: f.y,
    depth: f.depth,
    ...(f.type === "hole"
      ? { diameter: f.diameter }
      : { length: f.length, width: f.width }),
  }));
  definition.value = JSON.stringify(
    { ...stock.value, scope: check.value.scope, features },
    null,
    2,
  );
}
const timer = ref<ReturnType<typeof setTimeout>>();
let closed = false;
onBeforeUnmount(() => {
  closed = true;
  clearTimeout(timer.value);
});

function stopWaiting() {
  clearTimeout(timer.value);
  timer.value = undefined;
  busy.value = false;
}
function fail(e: unknown) {
  stopWaiting();
  error.value =
    e instanceof Error ? e.message : "读取失败，请核对任务编号与权限";
}
async function refresh(id: string) {
  timer.value = undefined;
  try {
    const { data } = await http.get<{ data: Task }>(
      url + "/" + encodeURIComponent(id),
    );
    if (closed) return;
    if (!data.data?.geometry_check)
      throw new Error("当前服务未返回几何校验结果，请核对后端版本");
    task.value = data.data;
    if (["pending", "running"].includes(data.data.status)) {
      timer.value = setTimeout(() => refresh(id), 1600);
    } else stopWaiting();
  } catch (e) {
    fail(e);
  }
}
async function submit(create: boolean) {
  if (busy.value || (create ? !upstream.value.trim() : !lookup.value.trim()))
    return;
  busy.value = true;
  error.value = "";
  task.value = undefined;
  selected.value = "";
  try {
    if (create) {
      const target = definition.value.trim()
        ? JSON.parse(definition.value)
        : undefined;
      if (
        target !== undefined &&
        (!target || Array.isArray(target) || typeof target !== "object")
      )
        throw new Error("请填写目标 JSON 对象，或留空以继承报告");
      const { data } = await http.post<{ data: { task_id: string } }>(url, {
        source_gcode_generation_task_id: upstream.value.trim(),
        target_machine_id: device.value.trim(),
        tool_diameter_mm: diameter.value || undefined,
        machining_target: target,
      });
      lookup.value = data.data.task_id;
      if (closed) return;
      await http.post(url + "/" + encodeURIComponent(lookup.value) + "/run");
    }
    await refresh(lookup.value.trim());
  } catch (e) {
    fail(e);
  }
}
function download() {
  if (!task.value) return;
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob([JSON.stringify(task.value, null, 2)], {
      type: "application/json",
    }),
  );
  link.download = task.value.task_id + ".snapshot.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 500);
}
</script>

<template>
  <section class="geometry content-card">
    <h2>加工几何校验</h2>
    <p>从已确认的阶段 6 任务读取程序。校验只生成报告，不会下发程序。</p>
    <form @submit.prevent="submit(true)">
      <label>阶段 6 任务编号<input
        v-model.trim="upstream"
        required
        :disabled="busy"
      ></label>
      <label>目标机床编号<input
        v-model.trim="device"
        placeholder="留空仅供分析"
        :disabled="busy"
      ></label>
      <label>刀具直径 · mm<input
        v-model.number="diameter"
        type="number"
        step="any"
        min="0.001"
        placeholder="继承报告"
        :disabled="busy"
      ></label>
      <button :disabled="busy || !upstream">
        开始校验
      </button>
      <details>
        <summary>补充设计目标 · 可选 JSON</summary>
        <p>
          留空继承上游目标。单位 mm，底面 Z 为 0，特征 XY 为中心。partial
          只检查指定区域，complete 须覆盖所有应去除材料。
        </p>
        <button
          v-if="stock && rows.length"
          type="button"
          class="secondary"
          :disabled="busy || !!definition.trim()"
          @click="copyTarget"
        >
          从当前结果载入目标
        </button>
        <textarea
          v-model="definition"
          aria-label="加工目标 JSON"
          :disabled="busy"
          rows="5"
          placeholder="{&quot;scope&quot;:&quot;partial&quot;,&quot;x_min&quot;:0,&quot;y_min&quot;:0,&quot;length&quot;:100,&quot;width&quot;:80,&quot;height&quot;:20,&quot;features&quot;:[{&quot;feature_id&quot;:&quot;H1&quot;,&quot;type&quot;:&quot;hole&quot;,&quot;x&quot;:30,&quot;y&quot;:40,&quot;diameter&quot;:10,&quot;depth&quot;:20}]}"
        />
      </details>
    </form>
    <form @submit.prevent="submit(false)">
      <label>阶段 7 任务编号<input
        v-model.trim="lookup"
        required
        :disabled="busy"
      ></label>
      <button
        class="secondary"
        :disabled="busy || !lookup"
      >
        查询已有校验
      </button>
      <span
        v-if="busy"
        role="status"
      >正在获取结果…</span>
      <button
        v-if="busy && timer"
        type="button"
        class="secondary"
        @click="stopWaiting"
      >
        停止刷新
      </button>
    </form>
    <p
      v-if="error"
      class="bad"
      role="alert"
    >
      {{ error }}
    </p>
    <article
      v-if="task && check"
      aria-live="polite"
    >
      <header>
        <strong :class="tone(check.status)">目标几何 · {{ labels[check.status] || check.status }}</strong>
        <span>{{ task.task_id }} · {{ labels[task.status] || task.status }}</span>
        <button
          type="button"
          class="secondary"
          @click="download"
        >
          保存结果快照
        </button>
      </header>
      <p>
        机床 {{ task.target_machine_id || "未绑定" }} · 运动学配置
        {{ task.machine_profile_id || "未加载" }} · 刀具
        {{ task.voxel_tool_diameter_mm || "—" }} mm（{{
          labels[task.voxel_tool_source] || "未知"
        }}）
      </p>
      <p>
        体素仿真 {{ verdict(task.voxel_check_passed) }} · 运动学校验
        {{ verdict(task.kinematics_check_passed) }} · 目标来源
        {{ labels[check.source || ""] || "无" }}
      </p>
      <div
        v-if="stock"
        class="metrics"
      >
        <span>毛坯 {{ stock.length }} × {{ stock.width }} ×
          {{ stock.height }} mm</span>
        <span>体素 {{ check.voxel_size_mm }} mm</span>
        <span>残留 {{ check.remaining_mm3 }} mm³</span>
        <span>过切
          {{
            check.overcut_mm3 == null ? "未检查" : check.overcut_mm3 + " mm³"
          }}</span>
      </div>
      <div
        v-if="stock && rows.length"
        class="comparison"
      >
        <figure>
          <svg
            role="img"
            aria-label="毛坯俯视图，十字标记为过切采样点"
            :viewBox="
              [
                stock.x_min,
                -stock.y_min - stock.width,
                stock.length,
                stock.width,
              ].join(' ')
            "
          >
            <rect
              :x="stock.x_min"
              :y="-stock.y_min - stock.width"
              :width="stock.length"
              :height="stock.width"
              class="blank"
            />
            <g
              v-for="f in rows"
              :key="f.feature_id"
              :class="[tone(f.status), { selected: selected === f.feature_id }]"
              @click="selected = f.feature_id"
            >
              <title>{{ f.feature_id }} · {{ labels[f.status] }}</title>
              <circle
                v-if="f.type === 'hole'"
                :cx="f.x"
                :cy="-f.y"
                :r="f.diameter / 2"
              />
              <rect
                v-else
                :x="f.x - f.length / 2"
                :y="-f.y - f.width / 2"
                :width="f.length"
                :height="f.width"
              />
            </g>
            <rect
              v-for="(cell, i) in check.projection"
              :key="'p' + i"
              :x="cell.x"
              :y="-cell.y - cell.height"
              :width="cell.width"
              :height="cell.height"
              :fill="
                cell.overcut && cell.remaining
                  ? '#8b5cc7'
                  : cell.overcut
                    ? '#db3748'
                    : '#287ad9'
              "
              :opacity="0.45 + (0.55 * (cell.remaining + cell.overcut)) / peak"
              pointer-events="none"
            />
            <text
              v-for="(pt, i) in check.overcut_samples"
              :key="i"
              :x="pt[0]"
              :y="-pt[1]"
              :font-size="stock.length / 24"
              text-anchor="middle"
              dominant-baseline="central"
              fill="#da4251"
            >
              ×
              <title>{{ pt.join(", ") }}</title>
            </text>
          </svg>
          <figcaption>
            XY 投影 · 蓝色残留 · 红色过切 · 紫色混合 · ×
            过切样点。颜色越深，异常体素越多。点击特征定位明细。
          </figcaption>
        </figure>
        <div
          :key="selected"
          class="scroll"
        >
          <table>
            <thead>
              <tr>
                <th>特征</th>
                <th>中心 XY</th>
                <th>深度</th>
                <th>残留率</th>
                <th>结果</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="f in orderedRows"
                :key="f.feature_id"
                :class="{ highlight: selected === f.feature_id }"
              >
                <td>
                  <button
                    class="link"
                    @click="selected = f.feature_id"
                  >
                    {{ f.feature_id }}
                  </button>
                </td>
                <td>{{ f.x }}, {{ f.y }}</td>
                <td>{{ f.depth }}</td>
                <td>
                  {{
                    f.residual_ratio == null
                      ? "—"
                      : (f.residual_ratio * 100).toFixed(2) + "%"
                  }}
                </td>
                <td :class="tone(f.status)">
                  {{ labels[f.status] }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
      <p v-if="stock">
        体积按体素估算，忽略一个体素的边界带。结果不代表实物公差或夹具干涉验证。
      </p>
      <ul>
        <li
          v-for="msg in messages"
          :key="msg"
          class="warn"
        >
          {{ msg }}
        </li>
      </ul>
    </article>
  </section>
</template>

<style scoped>
.geometry {
  padding: 22px;
  color: var(--text-primary);
  font-size: 14px;
  overflow-wrap: anywhere;
}
h2 {
  margin: 0;
  font-size: 18px;
}
p,
figcaption {
  color: var(--text-secondary);
  line-height: 1.6;
}
form,
header,
.metrics {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 14px;
  margin: 16px 0;
}
header {
  align-items: center;
}
label {
  display: grid;
  gap: 6px;
  flex: 1;
  min-width: 155px;
}
details {
  flex-basis: 100%;
}
summary,
button,
g {
  cursor: pointer;
}
button,
input,
textarea {
  box-sizing: border-box;
  font: inherit;
  border-radius: 6px;
  border: 1px solid var(--el-border-color, #aaa);
  padding: 9px 12px;
  background: transparent;
  color: inherit;
  min-width: 0;
}
textarea {
  width: 100%;
  font-family: monospace;
}
button {
  background: #126f68;
  color: white;
  border-color: transparent;
}
button:disabled {
  opacity: 0.55;
  cursor: default;
}
.secondary {
  background: transparent;
  color: inherit;
  border-color: var(--el-border-color, #aaa);
}
.link {
  background: none;
  color: var(--el-color-primary, #2875b7);
  padding: 0;
}
article {
  border-top: 1px solid var(--el-border-color, #aaa);
}
.metrics,
.highlight {
  background: rgba(60, 150, 155, 0.1);
  padding: 14px;
}
.comparison {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr);
  gap: 18px;
}
figure {
  margin: 0;
}
svg {
  width: 100%;
  height: 240px;
}
.blank {
  fill: rgba(120, 140, 165, 0.13);
  stroke: #8399ab;
  vector-effect: non-scaling-stroke;
}
g > * {
  fill: currentColor;
  fill-opacity: 0.3;
  stroke: currentColor;
  vector-effect: non-scaling-stroke;
}
.selected > * {
  stroke-width: 3;
  fill-opacity: 0.65;
}
.good {
  color: #158979;
}
.bad {
  color: var(--el-color-danger, #d4414b);
}
.warn {
  color: var(--el-color-warning, #ac7016);
}
.scroll {
  overflow: auto;
  max-height: 310px;
}
table {
  width: 100%;
  text-align: left;
  border-collapse: collapse;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
td,
th {
  padding: 9px;
  border-bottom: 1px solid rgba(126, 144, 167, 0.23);
}
@media (max-width: 900px) {
  .comparison {
    grid-template-columns: 100%;
  }
}
</style>
