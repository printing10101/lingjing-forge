import { mount, flushPromises } from "@vue/test-utils";
import { beforeEach, expect, it, vi } from "vitest";
import Panel from "./GeometryCheckPanel.vue";
import http from "@/utils/http";

vi.mock("@/utils/http", () => ({ default: { get: vi.fn(), post: vi.fn() } }));
const path = "/api/v1/cam-validation/tasks";
const feature = {
  type: "hole",
  x: 10,
  y: 15,
  diameter: 12,
  depth: 8,
  status: "passed",
  residual_ratio: 0,
};
const result = {
  task_id: "cam1",
  status: "validated",
  warnings: [],
  errors: [],
  voxel_check_passed: true,
  kinematics_check_passed: true,
  geometry_check: {
    status: "partial",
    scope: "partial",
    source: "explicit",
    voxel_size_mm: 1,
    remaining_mm3: 0,
    overcut_mm3: null,
    stock: { x_min: 0, y_min: 0, width: 30, length: 40, height: 15 },
    features: [
      { ...feature, feature_id: "A" },
      { ...feature, feature_id: "B", x: 25 },
    ],
  },
};
beforeEach(() => vi.resetAllMocks());
it("creates and runs a separate CAM task and links the drawing to feature results", async () => {
  const w = mount(Panel);
  vi.mocked(http.post).mockResolvedValue({ data: { data: result } });
  vi.mocked(http.get).mockResolvedValue({ data: { data: result } });
  await w.find("input").setValue("gc1");
  await w.find("form").trigger("submit");
  await flushPromises();
  expect(http.post).toHaveBeenNthCalledWith(
    1,
    path,
    expect.objectContaining({ source_gcode_generation_task_id: "gc1" }),
  );
  expect(http.post).toHaveBeenNthCalledWith(2, path + "/cam1/run");
  expect(w.text()).toContain("过切 未检查");
  expect(w.text()).toContain("部分检查完成");
  await w.findAll("svg g")[1].trigger("click");
  expect(w.find("tbody td").text()).toBe("B");
  w.unmount();
});
it("does not silently fall back on invalid input", async () => {
  const w = mount(Panel);
  await w.find("input").setValue("gc1");
  await w.find("textarea").setValue("null");
  await w.find("form").trigger("submit");
  expect(w.find("[role=alert]").exists()).toBe(true);
  expect(http.post).not.toHaveBeenCalled();
  w.unmount();
});
it("shows existing reports without creating tasks and clears stale results on errors", async () => {
  const w = mount(Panel);
  vi.mocked(http.get)
    .mockResolvedValueOnce({
      data: { data: { ...result, geometry_check: { status: "not_run" } } },
    })
    .mockRejectedValueOnce(new Error("任务不存在"));
  const form = w.findAll("form")[1];
  await form.find("input").setValue("cam1");
  await form.trigger("submit");
  await flushPromises();
  expect(w.text()).toContain("目标几何 · 未执行");
  expect(w.find("svg").exists()).toBe(false);
  await form.trigger("submit");
  await flushPromises();
  expect(w.find("article").exists()).toBe(false);
  expect(w.text()).toContain("任务不存在");
  expect(http.post).not.toHaveBeenCalled();
  w.unmount();
});

it("projects overcut cells and copies only the design fields", async () => {
  const w = mount(Panel);
  const check = {
    ...result.geometry_check,
    status: "failed",
    scope: "complete",
    overcut_mm3: 1,
    projection: [{ x: 1, y: 2, width: 1, height: 1, remaining: 0, overcut: 1 }],
  };
  vi.mocked(http.get).mockResolvedValueOnce({
    data: { data: { ...result, geometry_check: check } },
  });
  const form = w.findAll("form")[1];
  await form.find("input").setValue("cam1");
  await form.trigger("submit");
  await flushPromises();
  expect(w.find('svg rect[fill="#db3748"]').attributes("y")).toBe("-3");
  await w.find("details button").trigger("click");
  const target = JSON.parse(w.find("textarea").element.value);
  expect(target.features[0]).not.toHaveProperty("status");
  expect(target.scope).toBe("complete");
  w.unmount();
});
