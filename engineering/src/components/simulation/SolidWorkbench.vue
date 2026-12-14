<script setup lang="ts">
import {
  computed,
  defineAsyncComponent,
  onBeforeUnmount,
  onMounted,
  ref,
  shallowRef,
  toRaw,
  watch,
} from "vue";
import { API_CONFIG } from "@/config/api";
import http from "@/utils/http";
import { project, type SolidProject } from "./solidProjects";
import { reorderHoles } from "./holeOrder";
import type { SolidReport, PhysicsInput } from "./solidTypes";

const Scene = defineAsyncComponent(() => import("./SolidScene.vue"));
const props = defineProps<{ gcode: string }>();
const state = ref<SolidProject>({
  name: "",
  model: null,
  programs: [],
  pitch: 1,
  automatic: true,
  origin: [0, 0, 0],
  offset: [0, 0, 0],
  custom: false,
  stock: [100, 80, 20],
  hourlyRate: null,
  rapid: 10000,
  updated: 0,
  start: [0, 0, 0],
  holder: null,
  fixtures: [],
  physics: null,
  feedback: [],
});
const history = ref<string[]>([]);
const riskLabels: Record<string, string> = {
  rapid_stock: "快移碰料",
  holder_stock: "刀柄碰料",
  tool_fixture: "刀具与夹具",
  holder_fixture: "刀柄与夹具",
};
const report = shallowRef<SolidReport>();
const current = ref(0);
const line = ref(0);
const busy = ref(false);
const message = ref("");
const names = ref<string[]>([]);
const saved = ref("");
const auto = ref(false);
const dirty = ref(false);
const storageReady = ref(false);
let restoring = false;
let timeout: ReturnType<typeof setTimeout>;
let token = 0;
let revision = 0;
let controller: AbortController | undefined;
const result = computed(() => report.value?.results[current.value]);
const lines = computed(
  () => state.value.programs[current.value]?.text.split(/\r\n|\r|\n/) ?? [],
);
const nearby = computed(() => {
  const first = Math.max(0, line.value - 5);
  return lines.value
    .slice(first, first + 10)
    .map((text, i) => ({ text, n: i + first + 1 }));
});
function select(n: number) {
  current.value = n;
  const r = report.value?.results[n];
  line.value =
    r?.physics?.flagged_lines[0] ??
    r?.physics?.missing_lines[0] ??
    r?.overcut_lines?.[0]?.line ??
    r?.physics?.rows[0]?.line ??
    r?.path?.find((v) => v[1] !== "rapid")?.[0] ??
    1;
}
function reset(changed = true) {
  controller?.abort();
  token++;
  busy.value = false;
  report.value = undefined;
  current.value = 0;
  message.value = "";
  if (!restoring && changed) dirty.value = true;
  if (changed) {
    revision++;
    clearTimeout(timeout);
  }
  if (auto.value && state.value.name.trim() && !restoring && changed)
    timeout = setTimeout(() => save(true), 900);
}
watch(
  () => [
    state.value.physics,
    state.value.start,
    state.value.holder,
    state.value.fixtures,
    state.value.model,
    state.value.programs,
    state.value.origin,
    state.value.offset,
    state.value.stock,
    state.value.custom,
    state.value.automatic,
    state.value.pitch,
    state.value.hourlyRate,
    state.value.rapid,
  ],
  () => reset(),
  { deep: true, flush: "sync" },
);
watch(
  () => state.value.name,
  () => {
    auto.value = false;
    clearTimeout(timeout);
  },
);
watch(auto, (v) => {
  if (!v) clearTimeout(timeout);
});
onBeforeUnmount(() => {
  controller?.abort();
  clearTimeout(timeout);
  if (auto.value && dirty.value && saved.value === state.value.name.trim())
    void save(true);
});
async function list() {
  try {
    names.value = (await project("list")) as string[];
    storageReady.value = true;
  } catch {
    storageReady.value = false;
  }
}
onMounted(list);
async function save(automatic = false) {
  const name = state.value.name.trim();
  if (!name || !storageReady.value) return;
  if (names.value.includes(name) && saved.value !== name) {
    if (automatic || !window.confirm("覆盖此电脑上同名的项目？")) return;
  }
  try {
    const version = revision;
    const input = toRaw(state.value);
    const snapshot = {
      ...input,
      name,
      automaticSave: automatic,
      programs: input.programs.map((program) => ({
        ...program,
        tools: program.tools?.map((t) => ({ ...t })),
      })),
      fixtures: input.fixtures.map((f) => ({
        corner: [...f.corner],
        size: [...f.size],
      })),
      physics: input.physics ? { ...input.physics } : null,
      feedback: input.feedback.map((x) => ({ ...x })),
      start: [...input.start],
      holder: input.holder ? [...input.holder] : null,
      origin: [...input.origin],
      stock: [...input.stock],
      offset: [...input.offset],
      updated: Date.now(),
    };
    await project("save", name, snapshot);
    if (state.value.name.trim() === name && version === revision) {
      dirty.value = false;
      saved.value = name;
      history.value = (await project("history", name)) as string[];
      message.value = "已保存至本机 · " + name;
    }
    await list();
  } catch {
    auto.value = false;
    message.value = "保存失败，请检查本机存储权限和剩余空间";
  }
}
async function openSaved(name: string, version?: number) {
  if (!name || (dirty.value && !window.confirm("放弃当前未保存的改动？")))
    return;
  try {
    const item = (await project(
      "open",
      name,
      undefined,
      version,
    )) as SolidProject;
    if (!item) throw new Error();
    restoring = true;
    auto.value = false;
    item.fixtures ??= [];
    item.physics ??= null;
    item.feedback ??= [];
    item.start ??= [0, 0, 0];
    item.holder ??= null;
    state.value = item;
    history.value = (await project("history", name)) as string[];
    saved.value = name;
    dirty.value = version !== undefined;
    message.value = "已恢复输入，请重新计算对比结果";
  } catch {
    message.value = "无法读取本机项目";
  } finally {
    restoring = false;
  }
}
async function removeSaved() {
  if (
    !saved.value ||
    !window.confirm("删除本机保存的项目及全部历史版本？当前工作区输入将保留。")
  )
    return;
  try {
    auto.value = false;
    await project("delete", saved.value);
    saved.value = "";
    history.value = [];
    dirty.value = true;
    await list();
  } catch {
    message.value = "删除失败，请检查存储权限";
  }
}
function changeModel(e: Event) {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  input.value = "";
  if (file.size > 24 * 1024 * 1024) {
    message.value = "STEP 文件上限为 24 MiB";
    return;
  }
  state.value.model = file;
}
function append(name: string, text: string) {
  if (state.value.programs.length >= 4 || !text.trim() || text.length > 400000)
    throw new Error("最多对比四个非空程序，每个不超过 40 万字符");
  state.value.programs.push({
    name,
    text,
    diameter:
      state.value.programs[state.value.programs.length - 1]?.diameter ?? 10,
  });
}
async function importNc(e: Event) {
  const input = e.target as HTMLInputElement;
  const files = Array.from(input.files ?? []);
  input.value = "";
  try {
    if (files.length + state.value.programs.length > 4)
      throw new Error("最多对比四个程序");
    for (const file of files) {
      if (file.size > 1200000) throw new Error("程序文件过大");
      const text = await file.text();
      if (text.includes("\uFFFD")) throw new Error("请另存为 UTF-8 程序后导入");
      append(file.name, text);
    }
  } catch (e) {
    message.value = (e as Error).message;
  }
}
function transfer() {
  try {
    append("当前仿真程序", props.gcode);
  } catch (e) {
    message.value = (e as Error).message;
  }
}
async function optimize(i: number) {
  try {
    const candidate = reorderHoles(state.value.programs[i]);
    if (
      state.value.programs.some(
        (p) => p.text === candidate.text && p.diameter === candidate.diameter,
      )
    )
      throw new Error("已存在该孔序候选。");
    const size = new Blob([
      JSON.stringify({
        ...settings(),
        programs: [...state.value.programs, candidate],
      }),
    ]).size;
    if (size > 1000000)
      throw new Error("加入优化候选后超过 1 MB，请移除其他方案。");
    const next = state.value.programs.push(candidate) - 1;
    await run();
    if (report.value) select(next);
  } catch (e) {
    message.value = (e as Error).message;
  }
}
function settings() {
  const s = state.value;
  return {
    programs: s.programs,
    physics: s.physics
      ? Object.fromEntries(
          Object.entries(s.physics).map(([k, v]) => [k, v === "" ? null : v]),
        )
      : null,
    start: s.start,
    holder: s.holder,
    fixtures: s.fixtures,
    automatic: s.automatic,
    pitch: s.automatic ? 1 : s.pitch,
    origin: s.origin,
    stock: s.custom ? s.stock : null,
    offset: s.offset,
    hourly_rate: s.hourlyRate || null,
    rapid_feed: s.rapid,
  };
}
async function run() {
  const s = state.value;
  if (!s.model || !s.programs.length || busy.value) return;
  reset(false);
  const id = token;
  busy.value = true;
  controller = new AbortController();
  const body = new FormData();
  body.append("file", s.model, s.model.name);
  body.append("options", JSON.stringify(settings()));
  try {
    if (new Blob([JSON.stringify(settings())]).size > 1000000)
      throw new Error("候选程序合计超过 1 MB，请分批分析");
    const { data } = await http.post<{ data: SolidReport }>(
      API_CONFIG.V1 + "/cam-validation/solid-comparison",
      body,
      {
        headers: { "Content-Type": "multipart/form-data" },
        timeout: 180000,
        signal: controller.signal,
      },
    );
    if (id !== token) return;
    report.value = data.data;
    select(
      Math.max(
        0,
        data.data.results.findIndex((r) => !r.error),
      ),
    );
  } catch (e) {
    if (id === token)
      message.value = (e as Error).message || "对比失败，请核对输入";
  } finally {
    if (id === token) busy.value = false;
  }
}
const fields = {
  rpm: "备用转速 rpm",
  torque_nm: "可用扭矩 N·m",
  stiffness_n_um: "等效刚度 N/μm",
  deflection_um: "位移限值 μm",
  band_low_hz: "关注频带下限 Hz",
  band_high_hz: "上限 Hz",
  life_m: "单刀参考行程 m",
} as const;
function togglePhysics() {
  const cfg: PhysicsInput = {
    material: "",
    teeth: 2,
    available_kw: null,
    rpm: null,
    torque_nm: null,
    stiffness_n_um: null,
    deflection_um: null,
    band_low_hz: null,
    band_high_hz: null,
    life_m: null,
  };
  state.value.physics = state.value.physics ? null : cfg;
}
const physics = computed(() => result.value?.physics);
const focal = computed(() =>
  physics.value?.rows.find((x) => x.line === line.value),
);
const ranked = computed(() =>
  [...(physics.value?.rows ?? [])].sort((a, b) => b.kw - a.kw),
);
const fmt = (x?: number | null, d = 2) =>
  x == null ? "—" : Number(x.toFixed(d));
const measured = ref<number | null>(null);
const metric = ref("段均功率 kW");
const estimate = computed(() =>
  metric.value === "运动时间 s" ? result.value?.seconds : focal.value?.kw,
);
function comparisonKey(index: number) {
  const r = report.value?.results[index];
  if (!r || !report.value) return "";
  const { programs, ...input } = settings();
  const p = programs[index];
  return JSON.stringify([
    r.sha256,
    report.value.reference.sha256,
    report.value.reference.pitch,
    r.physics?.model,
    r.physics?.coefficients,
    input,
    p.diameter,
    p.tools ?? [],
  ]);
}
const identity = computed(() => comparisonKey(current.value));
const records = computed(() =>
  state.value.feedback.filter((v) => v.key === identity.value),
);
const errorPct = (pred: number, actual: number) =>
  ((pred - actual) / actual) * 100;
const averageError = computed(() => {
  const subset = records.value.filter((x) => x.metric === metric.value);
  return subset.length
    ? subset.reduce(
        (a, x) => a + Math.abs(errorPct(x.predicted, x.actual)),
        0,
      ) / subset.length
    : null;
});
watch([line, metric, identity], () => {
  measured.value = null;
});
function markFeedback() {
  dirty.value = true;
  revision++;
  clearTimeout(timeout);
  if (auto.value) timeout = setTimeout(() => save(true), 900);
}
function logReading() {
  if (
    !measured.value ||
    !Number.isFinite(measured.value) ||
    measured.value < 0.000001 ||
    !estimate.value ||
    !result.value ||
    state.value.feedback.length >= 500
  )
    return;
  state.value.feedback.unshift({
    at: Date.now(),
    key: identity.value,
    name: result.value.name,
    actual: measured.value,
    predicted: estimate.value,
    metric: metric.value,
    line: metric.value === "运动时间 s" ? 0 : line.value,
  });
  measured.value = null;
  markFeedback();
}
function download() {
  const a = document.createElement("a");
  const { programs, ...input } = settings();
  const keys = new Set(report.value?.results.map((_, i) => comparisonKey(i)));
  const blob = new Blob(
    [
      JSON.stringify({
        input,
        feedback: state.value.feedback.filter((v) => keys.has(v.key)),
        toolTables: programs.map((p) => p.tools ?? []),
        diameters: programs.map((p) => p.diameter),
        ...report.value,
      }),
    ],
    { type: "application/json" },
  );
  a.href = URL.createObjectURL(blob);
  a.download = "solid-comparison.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
</script>
<template>
  <section class="work content-card">
    <header>
      <div>
        <h2>STEP 实体对比</h2>
        <p>
          比较同一零件的三轴平底刀程序。对比独立运行，不会修改审核状态或下发程序。
        </p>
      </div>
      <button
        v-if="report"
        @click="download"
      >
        导出对比报告
      </button>
    </header>
    <details
      v-if="storageReady"
      class="projects"
    >
      <summary>
        本机项目 · {{ saved || "未保存" }} {{ dirty ? "＊" : "" }}
      </summary>
      <div class="row">
        <input
          v-model="state.name"
          aria-label="项目名称"
          placeholder="项目名称"
          maxlength="80"
        >
        <button
          :disabled="!state.name.trim()"
          @click="save()"
        >
          保存输入
        </button>
        <label><input
          v-model="auto"
          type="checkbox"
          :disabled="!saved || state.name.trim() !== saved"
        >自动保存改动</label>
        <select
          aria-label="打开本机项目"
          :value="''"
          @change="
            openSaved(($event.target as HTMLSelectElement).value);
            ($event.target as HTMLSelectElement).value = '';
          "
        >
          <option value="">
            打开已保存项目
          </option>
          <option
            v-for="name in names"
            :key="name"
          >
            {{ name }}
          </option>
        </select>
        <button
          :disabled="!saved"
          @click="removeSaved"
        >
          删除已存副本
        </button>
      </div>
      <div
        v-if="history.length"
        class="row"
      >
        <b>恢复历史输入</b><button
          v-for="v in history"
          :key="v"
          @click="openSaved(saved, Number(v))"
        >
          {{ new Date(Number(v)).toLocaleString() }}
        </button>
      </div>
      <p>
        手动覆盖及首次自动覆盖手动版本时保留旧输入，最多五份。恢复历史后需手动保存。<br>
        仅在选择保存后将 STEP、NC
        原文和参数存入此设备的应用存储，同一设备配置下其他用户可能可见。
      </p>
    </details>
    <form @submit.prevent="run">
      <fieldset :disabled="busy">
        <div class="row">
          <label class="picker">选择 STEP 单实体<input
            type="file"
            accept=".stp,.step"
            @change="changeModel"
          ></label>
          <b>{{ state.model?.name || "未选择" }}</b>
          <label class="picker">导入 NC · 最多四个<input
            type="file"
            multiple
            accept=".nc,.cnc,.tap,.txt,.gcode,.mpf"
            @change="importNc"
          ></label>
          <button
            type="button"
            :disabled="!gcode.trim() || state.programs.length >= 4"
            @click="transfer"
          >
            使用当前仿真程序
          </button>
        </div>
        <div
          v-for="(p, i) in state.programs"
          :key="i"
          class="row entry"
        >
          <b>{{ i + 1 }} · {{ p.name }}</b><label v-if="!p.tools?.length">平底刀直径 mm
            <input
              v-model.number="p.diameter"
              type="number"
              step="any"
              :min="state.automatic ? 0.1 : 2 * state.pitch"
              required
            ></label>
          <div
            v-for="(tool, j) in p.tools"
            :key="j"
            class="row"
          >
            <label>刀号 T<input
              v-model.number="tool.number"
              type="number"
              min="1"
              max="9999"
              required
            ></label>
            <label>直径 mm<input
              v-model.number="tool.diameter"
              type="number"
              step="any"
              min="0.1"
              required
            ></label>
            <button
              type="button"
              @click="p.tools?.splice(j, 1)"
            >
              移除刀具
            </button>
          </div>
          <button
            type="button"
            :disabled="(p.tools?.length ?? 0) >= 32"
            @click="
              (p.tools ??= []).push({
                number:
                  Math.max(0, ...(p.tools ?? []).map((t) => t.number)) + 1,
                diameter: p.diameter,
              })
            "
          >
            添加 T 刀具
          </button>
          <button
            v-if="!p.tools?.length"
            type="button"
            :disabled="!state.model || state.programs.length >= 4"
            title="仅支持独立三行孔组，保留首尾孔、进给和深度，新增候选并重新对比"
            @click="optimize(i)"
          >
            优化孔序并对比
          </button>
          <button
            type="button"
            @click="state.programs.splice(i, 1)"
          >
            移除
          </button>
        </div>
        <p v-if="state.programs.length">
          孔序优化仅用于独立孔组，保留首尾孔并尝试缩短快移。新增候选仅供分析，请复核工序依赖和装夹条件。
        </p>
        <div class="physics-input">
          <button
            type="button"
            class="physics-toggle"
            @click="togglePhysics"
          >
            {{ state.physics ? "关闭物理估算" : "启用加工物理估算" }}
          </button>
          <template v-if="state.physics">
            <div class="row">
              <label>材料<select
                v-model="state.physics.material"
                required
              >
                <option
                  disabled
                  value=""
                >选择材料</option>
                <option
                  v-for="(label, id) in {
                    '45steel': '45 钢',
                    aluminum_6061: '6061 铝',
                    stainless_304: '304 不锈钢',
                    cast_iron_ht200: 'HT200',
                    titanium_tc4: 'TC4',
                    copper: '铜',
                  }"
                  :key="id"
                  :value="id"
                >
                  {{ label }}
                </option>
              </select></label>
              <label>刃数<input
                v-model.number="state.physics.teeth"
                type="number"
                min="1"
                max="100"
                required
              ></label>
              <label>可用轴功率 kW<input
                v-model.number="state.physics.available_kw"
                type="number"
                min="0.0001"
                step="any"
                required
              ></label>
            </div>
            <div class="row">
              <label
                v-for="(label, k) in fields"
                :key="k"
              >{{ label
              }}<input
                v-model.number="state.physics[k]"
                type="number"
                step="any"
                min="0.0001"
                placeholder="选填"
              ></label>
            </div>
            <p>
              所有刀具共用刃数及限值。请核对默认刃数。NC 的 S
              值优先，备用转速仅在缺少 S
              时使用。刚度用于估算静位移，频带须填写上下限。各项均为离线估算。
            </p>
          </template>
        </div>
        <details class="setup">
          <summary>
            干涉检查 · 起点 {{ state.start.join(", ") }} mm ·
            {{ state.holder ? "含刀柄" : "未设刀柄" }} ·
            {{ state.fixtures.length }} 个夹具
          </summary>
          <p>
            按程序坐标填写实际起点。快移按直线检查。刀具表启用后，每次运动前必须已有生效的
            T 和 M6。刀柄尺寸由所有刀具共用。
          </p>
          <div class="row">
            起点 mm<label
              v-for="(axis, k) in ['X', 'Y', 'Z']"
              :key="axis"
            >{{ axis
            }}<input
              v-model.number="state.start[k]"
              type="number"
              step="any"
              required
            ></label>
            <button
              type="button"
              @click="state.holder = state.holder ? null : [30, 40]"
            >
              {{ state.holder ? "移除刀柄" : "添加刀柄" }}
            </button>
            <template v-if="state.holder">
              <label>伸出量 mm<input
                v-model.number="state.holder[0]"
                type="number"
                min="0.01"
                step="any"
                required
              ></label><label>刀柄直径 mm<input
                v-model.number="state.holder[1]"
                type="number"
                min="0.01"
                step="any"
                required
              ></label>
            </template>
          </div>
          <div
            v-for="(box, i) in state.fixtures"
            :key="i"
            class="row"
          >
            夹具 {{ i + 1 }} · 最小角点
            <label
              v-for="(axis, k) in ['X', 'Y', 'Z']"
              :key="axis"
            >{{ axis
            }}<input
              v-model.number="box.corner[k]"
              type="number"
              step="any"
              required
            ></label>
            <label
              v-for="(axis, k) in ['长', '宽', '高']"
              :key="axis"
            >{{ axis
            }}<input
              v-model.number="box.size[k]"
              type="number"
              step="any"
              min="0.01"
              required
            ></label>
            <button
              type="button"
              @click="state.fixtures.splice(i, 1)"
            >
              删除夹具
            </button>
          </div>
          <button
            type="button"
            :disabled="state.fixtures.length >= 16"
            @click="
              state.fixtures.push({ corner: [0, 0, 0], size: [10, 10, 10] })
            "
          >
            添加矩形夹具
          </button>
        </details>
        <div class="row">
          <label><input
            v-model="state.automatic"
            type="checkbox"
          >按毛坯和刀径自动选择分辨率</label>
          <label v-if="!state.automatic">体素 mm
            <input
              v-model.number="state.pitch"
              type="number"
              min=".05"
              max="5"
              step="any"
              required
            ></label>
          <label>快移 mm/min
            <input
              v-model.number="state.rapid"
              type="number"
              min="1"
              step="any"
              required
            ></label>
          <label>机时费 元/h
            <input
              v-model.number="state.hourlyRate"
              type="number"
              min=".01"
              step="any"
              placeholder="可选"
            ></label>
        </div>
        <details>
          <summary>坐标配准与毛坯 · 默认底角对齐，使用实体包络</summary>
          <p>
            单位 mm。STEP
            保持原朝向，包络最小点平移到毛坯原点加偏移。请核对程序坐标。
          </p>
          <div
            v-for="key in ['origin', 'offset', 'stock'] as const"
            :key="key"
            class="row"
          >
            <label v-if="key === 'stock'"><input
              v-model="state.custom"
              type="checkbox"
            >指定毛坯尺寸</label>
            <b v-else>{{ key === "origin" ? "毛坯最小点" : "设计件偏移" }}</b>
            <template v-if="key !== 'stock' || state.custom">
              <label
                v-for="(axis, i) in ['X', 'Y', 'Z']"
                :key="axis"
              >{{ axis }}
                <input
                  v-model.number="state[key][i]"
                  type="number"
                  :min="
                    key === 'origin' ? -100000 : key === 'stock' ? 0.001 : 0
                  "
                  step="any"
                  required
                ></label>
            </template>
          </div>
        </details>
      </fieldset>
      <div class="row">
        <button
          class="primary"
          :disabled="!state.model || !state.programs.length || busy"
        >
          {{ busy ? "正在计算…" : "计算实体差异" }}
        </button>
        <button
          v-if="busy"
          type="button"
          @click="reset(false)"
        >
          停止等待
        </button>
        <span role="status">{{ message }}</span>
      </div>
    </form>
    <article v-if="report">
      <p>
        体素 {{ report.reference.pitch }} mm · 设计体积
        {{ report.reference.cad_mm3.toFixed(2) }} mm³ · 网格体积
        {{ report.reference.sampled_mm3 }} mm³ ·
        {{ report.reference.shape.join(" × ") }} 格 · 平移
        {{ report.reference.translation.map((n) => n.toFixed(3)).join(", ") }}
        mm
      </p>
      <div class="scroll">
        <table>
          <thead>
            <tr>
              <th>候选程序</th>
              <th>过切 mm³</th>
              <th>残留 mm³</th>
              <th>切削 mm</th>
              <th>快移 mm</th>
              <th>运动 s</th>
              <th>机时费 元</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(r, i) in report.results"
              :key="i"
              :class="{ active: i === current }"
              @click="select(i)"
            >
              <td>
                <button @click.stop="select(i)">
                  {{ r.name }}
                </button><strong
                  v-if="r.physics?.review"
                  class="fault"
                >
                  物理复核</strong><strong
                  v-if="Object.keys(r.interference ?? {}).length"
                  class="fault"
                >
                  干涉风险</strong><strong v-if="r.pareto"> 非支配</strong><strong
                  v-else-if="!r.error && (r.overcut_mm3 || r.remaining_mm3)"
                  class="fault"
                >
                  几何异常</strong>
              </td>
              <td
                v-if="r.error"
                colspan="6"
                class="error"
              >
                {{ r.error }}
              </td>
              <template v-else>
                <td :class="{ error: r.overcut_mm3 }">
                  {{ r.overcut_mm3 }}
                </td>
                <td>{{ r.remaining_mm3 }}</td>
                <td>{{ r.cut_mm }}</td>
                <td>{{ r.rapid_mm }}</td>
                <td>{{ r.seconds ?? "缺进给" }}</td>
                <td>{{ r.cost ?? "—" }}</td>
              </template>
            </tr>
          </tbody>
        </table>
      </div>
      <p>
        启用物理估算后，缺少结果或触发复核的方案不参与筛选。仅比较有结束标记、可估算工时且未检出已配置干涉风险和边界带外几何异常的程序。非支配表示没有其他候选在运动时间、切削距离、快移距离上都不差且至少一项更好。
      </p>
      <template v-if="result && !result.error">
        <p
          v-if="!result.program_ended"
          class="error"
        >
          未发现结束标记，请核对程序完整性。
        </p>
        <section
          v-if="physics"
          class="physics-output"
        >
          <div class="row">
            <b>加工物理估算</b><strong
              v-if="physics.review"
              class="fault"
            >需复核</strong>
            <span>最大段均功率 {{ fmt(physics.max_kw, 4) }} kW</span><span>切削能量 {{ fmt(physics.energy_wh, 4) }} Wh</span>
            <span
              v-for="(pct, t) in physics.life_pct"
              :key="t"
              :class="{ fault: pct >= 100 }"
            >{{ t }} 参考行程占比 {{ fmt(pct) }}%</span>
          </div>
          <p
            v-if="!physics.complete"
            class="fault"
          >
            没有有效去料段或部分段缺少有效进给、转速、运动长度或出现停转。仅显示可计算段。
          </p>
          <div class="chips">
            <button
              v-for="n in physics.missing_lines"
              :key="n"
              @click="line = n"
            >
              L{{ n }} 数据不足
            </button>
            <button
              v-for="n in physics.flagged_lines"
              :key="n"
              class="fault"
              @click="line = n"
            >
              L{{ n }} 复核
            </button>
          </div>
          <div class="bars">
            <button
              v-for="v in ranked.slice(0, 8)"
              :key="v.line"
              :class="{ chosen: line === v.line }"
              @click="line = v.line"
            >
              <span>L{{ v.line }} · {{ v.tool }}</span><i><em
                :style="{
                  width: Math.min(v.load_pct, 100) + '%',
                  background: v.issues.length ? '#d35443' : '#08776c',
                }"
              /></i><b>{{ fmt(v.load_pct, 1) }}%</b>
            </button>
          </div>
          <div
            v-if="focal"
            class="row"
          >
            <b>L{{ line }}</b><span>{{ focal.rpm }} rpm ·
              {{ focal.rpm_source === "S" ? "NC" : "备用" }}</span><span>{{ fmt(focal.kw, 4) }} kW</span><span>{{ fmt(focal.torque_nm, 3) }} N·m</span><span>等效切向力 {{ fmt(focal.force_n) }} N</span><span>齿通过 {{ fmt(focal.tooth_hz) }} Hz</span><span v-if="focal.deflection_um != null">静位移 {{ fmt(focal.deflection_um, 3) }} μm</span><b class="fault">{{ focal.issues.join("、") }}</b>
          </div>
          <p>
            按段均功率展示前八段，百分比相对可用轴功率。按首次去料及名义进给估算，包含该段空行程。频带命中仅提示复核，行程占比不能代表实际磨损。段均值不能用于判断瞬时峰值。
          </p>
          <details class="feedback">
            <summary>实测对照 · 当前输入 {{ records.length }} 条</summary>
            <div class="row">
              <select v-model="metric">
                <option>段均功率 kW</option>
                <option>运动时间 s</option>
              </select>
              <span>估算 {{ fmt(estimate, 4) }}</span><label>实测<input
                v-model.number="measured"
                type="number"
                min="0.000001"
                step="any"
              ></label>
              <button
                :disabled="
                  !estimate ||
                    !measured ||
                    measured < 0.000001 ||
                    state.feedback.length >= 500
                "
                @click="logReading"
              >
                记录实测
              </button>
              <span v-if="averageError != null">平均绝对百分比误差 {{ fmt(averageError) }}%</span>
            </div>
            <p>
              功率按当前行净切削功率记录，时间按整份程序运动时间记录。随项目保存，当前输入匹配的记录随报告导出。共
              {{ state.feedback.length }} / 500 条。
            </p>
            <div
              v-for="v in records"
              :key="v.at"
              class="row"
            >
              <span>{{ new Date(v.at).toLocaleString() }} ·
                {{ v.line ? "L" + v.line : "全程" }} · {{ v.metric }} · 实测
                {{ v.actual }} · 偏差
                {{ fmt(errorPct(v.predicted, v.actual)) }}%</span>
              <button
                @click="
                  state.feedback.splice(state.feedback.indexOf(v), 1);
                  markFeedback();
                "
              >
                移除记录
              </button>
            </div>
          </details>
        </section>
        <div class="layout">
          <Scene
            :key="current"
            :reference="report.reference"
            :analysis="result"
            :fixtures="state.fixtures"
            :line="line"
            @pick="line = $event"
          />
          <aside>
            <div class="row">
              <span
                v-for="(mm, t) in result.tool_cut_mm"
                :key="t"
              >{{ t }} · {{ mm }} mm</span>
            </div>
            <div
              v-for="(hits, k) in result.interference"
              :key="k"
              class="chips"
            >
              <strong class="fault">{{ riskLabels[k] }}</strong><button
                v-for="n in hits"
                :key="n"
                @click="line = n"
              >
                L{{ n }}
              </button>
            </div>
            <h3>过切归因 · {{ result.overcut_lines.length }} 行</h3>
            <div class="chips">
              <button
                v-for="hit in result.overcut_lines"
                :key="hit.line"
                :class="{ active: line === hit.line }"
                @click="line = hit.line"
              >
                L{{ hit.line }} · {{ hit.mm3 }} mm³
              </button>
            </div>
            <label>原文件行号
              <input
                v-model.number="line"
                type="number"
                min="1"
                :max="lines.length"
              ></label>
            <input
              v-model.number="line"
              type="range"
              min="1"
              :max="lines.length"
              aria-label="浏览 NC 行"
            >
            <div class="scroll code">
              <button
                v-for="row in nearby"
                :key="row.n"
                :class="{ active: row.n === line }"
                @click="line = row.n"
              >
                <span>{{ row.n }}</span>{{ row.text }}
              </button>
            </div>
          </aside>
        </div>
        <p>
          未扣除边界带时，过切 {{ result.raw_overcut_mm3 }} mm³，残留
          {{ result.raw_remaining_mm3 }}
          mm³。表格与着色排除一层相邻体素，三维视图采用抽样显示。过切归于首次去除该材料的程序行，残留不推断原因。
        </p>
      </template>
    </article>
    <p>
      仅模拟受支持的毫米制三轴轨迹与理想材料去除。工时不含装夹、换刀、停留和控制器开销。结果不能代替公差、碰撞、夹具及现场检验。
    </p>
  </section>
</template>
<style scoped>
.setup {
  padding: 10px 0;
}
.setup summary {
  cursor: pointer;
}
.setup input {
  width: 80px;
}
.physics-input,
.physics-output {
  border: 1px solid var(--el-border-color, #ccd8de);
  border-radius: 8px;
  padding: 12px;
  margin: 12px 0;
}
.bars {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
  gap: 5px;
  margin: 10px 0;
}
.bars button {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}
.bars button.chosen {
  border-color: #08776c;
}
.bars i {
  flex: 1;
  background: #dce7ea;
  height: 6px;
  border-radius: 4px;
}
.bars em {
  display: block;
  height: 100%;
  border-radius: 4px;
}
.work {
  padding: 22px;
  color: var(--text-primary);
  font-size: 14px;
  min-width: 0;
}
header,
.row {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  margin-bottom: 14px;
}
header {
  justify-content: space-between;
}
h2,
h3,
p {
  margin: 0 0 10px;
}
p {
  color: var(--text-secondary);
  font-size: 13px;
  line-height: 1.65;
}
fieldset {
  padding: 0;
  border: none;
  min-width: 0;
  margin: 0;
}
button,
.picker,
select,
input:not([type="checkbox"], [type="range"]) {
  padding: 7px 10px;
  color: inherit;
  background: transparent;
  border: 1px solid var(--el-border-color, #aaa);
  border-radius: 6px;
  font: inherit;
}
input[type="number"] {
  width: 90px;
}
input[type="range"] {
  width: 100%;
  margin: 12px 0;
}
.picker,
button,
summary,
select {
  cursor: pointer;
}
.picker:focus-within {
  outline: 2px solid #399ff5;
}
.picker input {
  width: 1px;
  height: 1px;
  opacity: 0;
}
.primary {
  color: white;
  background: #08776c;
  border-color: transparent;
  padding: 10px 20px;
}
button:disabled {
  opacity: 0.5;
  cursor: default;
}
strong {
  color: #168b7c;
  font-size: 12px;
}
.entry,
.projects {
  background: rgba(95, 150, 155, 0.07);
  padding: 10px;
  border-radius: 6px;
}
details {
  margin-bottom: 14px;
}
details[open] summary {
  margin-bottom: 12px;
}
.layout {
  display: grid;
  grid-template-columns: minmax(0, 1.9fr) minmax(0, 1fr);
  gap: 20px;
  margin: 16px 0;
}
.scroll,
.chips {
  overflow: auto;
}
.chips {
  max-height: 112px;
  margin-bottom: 14px;
}
.chips button {
  margin: 0 5px 5px 0;
}
table {
  width: 100%;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  border-collapse: collapse;
  text-align: left;
  margin-bottom: 10px;
}
td,
th {
  padding: 9px;
  border-bottom: 1px solid #8997aa30;
}
.active {
  background: #228e8825;
  color: var(--el-color-primary, #238379);
}
.error {
  color: var(--el-color-danger, #da4151);
}
.code button {
  display: block;
  white-space: pre;
  text-align: left;
  width: 100%;
  min-width: max-content;
  border: 0;
  border-radius: 0;
  font: 13px/1.35 monospace;
}
.code span {
  display: inline-block;
  width: 4em;
  opacity: 0.65;
}
@media (max-width: 980px) {
  .layout {
    grid-template-columns: 100%;
  }
}

.fault {
  color: #d34b3f;
}
</style>
