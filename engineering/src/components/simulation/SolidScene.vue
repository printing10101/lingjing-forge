<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import * as T from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { Analysis, SolidReference } from "./solidTypes";

const props = defineProps<{
  reference: SolidReference;
  analysis: Analysis;
  fixtures: { corner: number[]; size: number[] }[];
  line: number;
}>();
const emit = defineEmits<{ pick: [line: number] }>();
const host = ref<HTMLElement>();
const issue = ref("");
const surface = ref(true);
const path = ref(true);
const remaining = ref(true);
const excess = ref(true);
const scene = new T.Scene();
const camera = new T.PerspectiveCamera(38, 1, 0.01, 10000);
camera.up.set(0, 0, 1);
let renderer: T.WebGLRenderer | undefined;
let controls: OrbitControls | undefined;
let observer: ResizeObserver | undefined;
let track: T.LineSegments;
let highlight: T.LineSegments;
let target: T.InstancedMesh;
let blue: T.InstancedMesh;
let red: T.InstancedMesh;
const owners: number[] = [];
const radius = Math.hypot(...props.reference.stock);
const center = new T.Vector3(...props.reference.stock).multiplyScalar(0.5);
const origin = new T.Vector3(...props.reference.origin);
function draw() {
  renderer?.render(scene, camera);
}
function home(view = "iso") {
  camera.near = radius / 1000;
  camera.far = radius * 100;
  camera.up.set(0, view === "top" ? 1 : 0, view === "top" ? 0 : 1);
  const direction =
    view === "top"
      ? new T.Vector3(0, 0, 1.7)
      : view === "front"
        ? new T.Vector3(0, -1.7, 0)
        : view === "side"
          ? new T.Vector3(1.7, 0, 0)
          : new T.Vector3(0.72, -1, 0.83);
  camera.position.copy(center).add(direction.multiplyScalar(radius));
  controls?.target.copy(center);
  controls?.update();
  camera.updateProjectionMatrix();
  draw();
}
function resize() {
  if (!host.value || !renderer) return;
  const { clientWidth: w, clientHeight: h } = host.value;
  if (!w || !h) return;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  draw();
}
function cells(data: number[][], color: number, opacity: number) {
  const pitch = props.reference.pitch;
  const geometry = new T.BoxGeometry(pitch, pitch, pitch);
  const material = new T.MeshBasicMaterial({
    color,
    transparent: opacity < 1,
    opacity,
    depthWrite: opacity === 1,
  });
  const mesh = new T.InstancedMesh(geometry, material, data.length);
  const matrix = new T.Matrix4();
  data.forEach(([i, j, k], n) =>
    mesh.setMatrixAt(
      n,
      matrix.makeTranslation(
        (i + 0.5) * pitch,
        (j + 0.5) * pitch,
        (k + 0.5) * pitch,
      ),
    ),
  );
  scene.add(mesh);
  return mesh;
}
function lineObject(points: T.Vector3[], color: number, selected = false) {
  const geometry = new T.BufferGeometry().setFromPoints(points);
  const material = new T.LineBasicMaterial({
    color,
    transparent: true,
    opacity: selected ? 1 : 0.6,
    depthTest: !selected,
  });
  const obj = new T.LineSegments(geometry, material);
  obj.renderOrder = selected ? 5 : 1;
  scene.add(obj);
  return obj;
}
const segments = new Map<number, T.Vector3[]>();
function focus() {
  if (!red) return;
  red.visible = excess.value;
  blue.visible = remaining.value;
  track.visible = path.value;
  target.visible = surface.value;
  highlight.geometry.dispose();
  highlight.geometry = new T.BufferGeometry().setFromPoints(
    segments.get(props.line) ?? [],
  );
  const color = new T.Color();
  props.analysis.overcut.forEach((v, i) =>
    red.setColorAt(i, color.set(v[3] === props.line ? 0xffdc5d : 0xf05262)),
  );
  if (red.instanceColor) red.instanceColor.needsUpdate = true;
  draw();
}
watch([surface, path, remaining, excess, () => props.line], focus);
let down = [0, 0];
function pick(e: MouseEvent) {
  if (
    !host.value ||
    !renderer ||
    Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4
  )
    return;
  const rect = host.value.getBoundingClientRect();
  const ray = new T.Raycaster();
  ray.params.Line.threshold = radius * 0.008;
  ray.setFromCamera(
    new T.Vector2(
      ((e.clientX - rect.left) / rect.width) * 2 - 1,
      1 - ((e.clientY - rect.top) / rect.height) * 2,
    ),
    camera,
  );
  const hit = red.visible ? ray.intersectObject(red)[0] : undefined;
  if (hit?.instanceId != null)
    emit("pick", props.analysis.overcut[hit.instanceId][3]);
  else if (track.visible) {
    const seg = ray.intersectObject(track)[0];
    if (seg?.index != null) emit("pick", owners[Math.floor(seg.index / 2)]);
  }
}
onMounted(() => {
  if (!host.value) return;
  try {
    renderer = new T.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    host.value.appendChild(renderer.domElement);
    controls = new OrbitControls(camera, renderer.domElement);
    controls.addEventListener("change", draw);
    const box = new T.Box3Helper(
      new T.Box3(new T.Vector3(), new T.Vector3(...props.reference.stock)),
      0x7696af,
    );
    scene.add(box);
    for (const f of props.fixtures) {
      const min = new T.Vector3(...f.corner).sub(origin);
      scene.add(
        new T.Box3Helper(
          new T.Box3(min, min.clone().add(new T.Vector3(...f.size))),
          0xff9944,
        ),
      );
    }
    target = cells(props.reference.surface, 0x88afc6, 0.16);
    blue = cells(props.analysis.remaining, 0x399ff5, 1);
    red = cells(props.analysis.overcut, 0xffffff, 1);
    const points: T.Vector3[] = [];
    for (const [line, kind, coords] of props.analysis.path) {
      const local = segments.get(line) ?? [];
      for (let i = 1; i < coords.length; i++) {
        const a = new T.Vector3(...coords[i - 1]).sub(origin);
        const b = new T.Vector3(...coords[i]).sub(origin);
        if (kind !== "rapid") {
          points.push(a, b);
          owners.push(line);
        }
        local.push(a, b);
      }
      segments.set(line, local);
    }
    track = lineObject(points, 0x43e4bf);
    highlight = lineObject([], 0xffdc5d, true);
    observer = new ResizeObserver(resize);
    observer.observe(host.value);
    resize();
    home();
    focus();
  } catch {
    issue.value = "当前环境无法初始化三维视图，可继续查看差异表和 NC 行号。";
  }
});
onBeforeUnmount(() => {
  observer?.disconnect();
  controls?.dispose();
  scene.traverse((obj) => {
    if (obj instanceof T.Mesh || obj instanceof T.Line) {
      obj.geometry.dispose();
      const materials = Array.isArray(obj.material)
        ? obj.material
        : [obj.material];
      materials.forEach((m) => m.dispose());
      if (obj instanceof T.InstancedMesh) obj.dispose();
    }
  });
  renderer?.dispose();
});
</script>
<template>
  <div class="scene">
    <div class="bar">
      <label><input
        v-model="surface"
        type="checkbox"
      >目标外形</label>
      <label style="color: #67dcca"><input
        v-model="path"
        type="checkbox"
      >切削轨迹</label>
      <label style="color: #80c8ff"><input
        v-model="remaining"
        type="checkbox"
      >残留</label>
      <label style="color: #ff94a0"><input
        v-model="excess"
        type="checkbox"
      >过切</label>
      <button
        type="button"
        @click="home()"
      >
        复位
      </button>
      <button
        type="button"
        @click="home('top')"
      >
        俯视
      </button>
      <button
        type="button"
        @click="home('front')"
      >
        正视
      </button>
      <button
        type="button"
        @click="home('side')"
      >
        侧视
      </button>
    </div>
    <div
      ref="host"
      class="view"
      @pointerdown="down = [$event.clientX, $event.clientY]"
      @click="pick"
    >
      <p v-if="issue">
        {{ issue }}
      </p>
    </div>
    <small>拖动旋转 · 滚轮缩放 · 点击红色体素或刀轨定位程序行 · 橙框为夹具 ·
      黄色为当前选择</small>
  </div>
</template>
<style scoped>
.scene {
  background: radial-gradient(ellipse at 50% 40%, #20394e, #101f31);
  color: #e6f4ff;
  border-radius: 12px;
  padding: 12px;
  min-width: 0;
}
.bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 13px;
}
.view {
  height: clamp(280px, 38vh, 510px);
  cursor: crosshair;
}
.view :deep(canvas) {
  height: 100%;
  width: 100%;
  display: block;
}
small {
  color: #b4cad9;
}
button {
  color: inherit;
  background: transparent;
  border: 1px solid #7696af;
  padding: 4px 10px;
  border-radius: 6px;
  cursor: pointer;
  margin-left: auto;
}
</style>
