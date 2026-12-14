import { mount, flushPromises } from "@vue/test-utils";
import { beforeEach, expect, it, vi } from "vitest";
import { reorderHoles } from "./holeOrder";
import Workbench from "./SolidWorkbench.vue";
import http from "@/utils/http";
import { project } from "./solidProjects";

vi.mock("@/utils/http", () => ({ default: { post: vi.fn() } }));
vi.mock("./solidProjects", () => ({ project: vi.fn() }));
vi.mock("./SolidScene.vue", () => ({
  __esModule: true,
  default: { props: ["line"], template: '<div class="scene">{{line}}</div>' },
}));
const gcode = "G0 X2\nG1 Z1\nG1 X5\nM30";
const result = {
  name: "current",
  seconds: 42,
  program_ended: true,
  path: [[2, "linear", []]],
  overcut_lines: [{ line: 3, mm3: 5 }],
  pareto: true,
};
const report = {
  reference: {
    pitch: 1,
    cad_mm3: 40,
    shape: [20, 20, 4],
    translation: [0, 0, 0],
  },
  results: [result],
};
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(project).mockResolvedValue([]);
  vi.mocked(http.post).mockResolvedValue({ data: { data: report } });
});
async function ready() {
  const w = mount(Workbench, { props: { gcode } });
  await flushPromises();
  const input = w.find("input[type=file]");
  Object.defineProperty(input.element, "files", {
    value: [new File(["test"], "model.step")],
  });
  await input.trigger("change");
  await w
    .findAll("button")
    .find((b) => b.text().includes("当前仿真"))!
    .trigger("click");
  return w;
}
it("posts one STEP and current program, selects original line and invalidates on change", async () => {
  const w = await ready();
  await w.find("form").trigger("submit");
  await flushPromises();
  const [url, body] = vi.mocked(http.post).mock.calls[0];
  expect(url).toBe("/api/v1/cam-validation/solid-comparison");
  expect(
    JSON.parse((body as FormData).get("options") as string).programs[0].text,
  ).toBe(gcode);
  expect(w.find(".code .active").text()).toContain("G1 X5");
  expect(w.text()).toContain("非支配");
  await w.find(".code button").trigger("click");
  expect(w.find(".code .active").text()).toContain("G0 X2");
  await w.find(".entry input").setValue("12");
  expect(w.find("article").exists()).toBe(false);
  w.unmount();
});
it("saves both local files and programs only by choice", async () => {
  const w = await ready();
  expect(vi.mocked(project).mock.calls.map((c) => c[0])).toEqual(["list"]);
  await w.find('input[aria-label="项目名称"]').setValue("demo");
  await w.find(".projects button").trigger("click");
  await flushPromises();
  const data = vi.mocked(project).mock.calls.find((c) => c[0] === "save")?.[2];
  expect(data?.programs[0].text).toBe(gcode);
  expect(data?.model?.name).toBe("model.step");
  await w.find('.projects input[type="checkbox"]').setValue(true);
  await w.find(".entry input").setValue("16");
  w.unmount();
  const saves = vi.mocked(project).mock.calls.filter((c) => c[0] === "save");
  expect(saves).toHaveLength(2);
  expect(saves[1][2]?.programs[0].diameter).toBe(16);
  expect(data?.programs[0].diameter).toBe(10);
});
it("supports a rejected program without fabricating a comparison", async () => {
  const w = await ready();
  vi.mocked(http.post).mockResolvedValue({
    data: {
      data: { ...report, results: [{ name: "bad", error: "不支持的指令" }] },
    },
  });
  await w.find("form").trigger("submit");
  await flushPromises();
  expect(w.text()).toContain("不支持的指令");
  expect(w.find(".layout").exists()).toBe(false);
  w.unmount();
});

it("submits tooling and fixture data and links rapid risk lines", async () => {
  const w = await ready();
  for (const label of [
    "添加 T 刀具",
    "添加 T 刀具",
    "添加刀柄",
    "添加矩形夹具",
  ]) {
    await w
      .findAll("button")
      .find((b) => b.text().includes(label))!
      .trigger("click");
  }
  await w.findAll(".setup input")[2].setValue("15");
  vi.mocked(http.post).mockResolvedValue({
    data: {
      data: {
        ...report,
        results: [
          {
            ...result,
            pareto: false,
            interference: { rapid_stock: [1] },
            tool_cut_mm: { T1: 15 },
          },
        ],
      },
    },
  });
  await w.find("form").trigger("submit");
  await flushPromises();
  const input = JSON.parse(
    (vi.mocked(http.post).mock.calls[0][1] as FormData).get(
      "options",
    ) as string,
  );
  expect(input.start).toEqual([0, 0, 15]);
  expect(input.programs[0].tools).toHaveLength(2);
  expect(input.holder).toEqual([30, 40]);
  expect(input.fixtures).toHaveLength(1);
  expect(w.text()).toContain("快移碰料");
  await w.find(".chips button").trigger("click");
  expect(w.find(".code .active").text()).toContain("G0 X2");
  await w.find(".setup input").setValue("2");
  expect(w.find("article").exists()).toBe(false);
  w.unmount();
});

const holes = (xs: number[]) => ({
  name: "holes",
  diameter: 4,
  text: [
    "G21 G17 G90",
    ...xs.map((x) => "G0 X" + x + " Y0 Z20\nG1 Z0 F" + (100 + x) + "\nG0 Z20"),
    "M30",
  ].join("\n"),
});
it("reorders complete independent blocks while retaining entry and exit", () => {
  const input = holes([0, 20, 10, 30]);
  expect(reorderHoles(input).text).toBe(holes([0, 10, 20, 30]).text);
  expect(input).toEqual(holes([0, 20, 10, 30]));
  for (const item of [
    holes([0, 10, 20, 30]),
    holes([0, 1, 20, 30]),
    holes([0, 10]),
    { ...input, text: input.text.replace("Z20", "Z21") },
    { ...input, text: input.text.replace("G1 Z0", "G2 X1") },
    { ...input, tools: [{ number: 1, diameter: 4 }] },
  ])
    expect(() => reorderHoles(item)).toThrow();
});

it("binds observations to the exact physics inputs and displays error", async () => {
  const w = await ready();
  const physics = {
    model: "voxel-kienzle-v1",
    complete: true,
    review: true,
    flagged_lines: [2],
    missing_lines: [],
    rows: [{ tool: "T1", line: 2, kw: 2, load_pct: 200, issues: ["功率"] }],
  };
  vi.mocked(http.post).mockResolvedValue({
    data: {
      data: {
        ...report,
        results: [{ ...result, pareto: false, sha256: "abc", physics }],
      },
    },
  });
  await w.find(".physics-toggle").trigger("click");
  await w.find(".physics-input select").setValue("45steel");
  const power = w.findAll(".physics-input input")[1];
  await power.setValue("1");
  await w.find("form").trigger("submit");
  await flushPromises();
  expect(w.text()).toContain("物理复核");
  expect(w.find(".code .active").text()).toContain("G1 Z1");
  await w.find(".feedback input").setValue("1.6");
  await w.find(".feedback button").trigger("click");
  expect(w.find(".feedback").text()).toContain("25%");
  await power.setValue("3");
  await w.find("form").trigger("submit");
  await flushPromises();
  expect(w.find(".feedback").text()).toContain("当前输入 0 条");
  await power.setValue("1");
  await w.find("form").trigger("submit");
  await flushPromises();
  expect(w.find(".feedback").text()).toContain("当前输入 1 条");
  await w.findAll(".feedback button")[1].trigger("click");
  expect(w.find(".feedback").text()).toContain("当前输入 0 条");
  w.unmount();
});
