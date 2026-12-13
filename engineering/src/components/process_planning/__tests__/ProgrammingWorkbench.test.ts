import { describe, it, expect, vi, beforeEach } from "vitest";
import { mount, flushPromises } from "@vue/test-utils";
import { createRouter, createMemoryHistory } from "vue-router";

const mockPost = vi.fn();

vi.mock("@/utils/http", () => ({
  default: {
    post: (...args: unknown[]) => mockPost(...args),
  },
}));

vi.mock("element-plus", () => ({
  ElMessage: {
    success: vi.fn(),
    warning: vi.fn(),
    error: vi.fn(),
  },
}));

import ProgrammingWorkbench from "../ProgrammingWorkbench.vue";

describe("ProgrammingWorkbench.vue", () => {
  let router: ReturnType<typeof createRouter>;

  const installDefaultMock = (overrides?: {
    previewOutput?: string;
    previewFail?: boolean;
    simData?: Record<string, unknown>;
    simError?: Error;
  }) => {
    mockPost.mockImplementation((url: string, body: Record<string, unknown>) => {
      if (url.includes("/postprocessor/dialects/preview")) {
        if (overrides?.previewFail) {
          return Promise.reject(new Error("preview offline"));
        }
        const dialect = String(body.dialect_id ?? "fanuc_0i").toUpperCase();
        return Promise.resolve({
          data: {
            data: {
              dialect_id: body.dialect_id,
              output:
                overrides?.previewOutput ??
                `%\nO1042 (${dialect})\nG00 X0. Y0. Z50.\nG01 X40. Y20. Z-2. F600\nM30\n%`,
            },
          },
        });
      }
      if (overrides?.simError) {
        return Promise.reject(overrides.simError);
      }
      return Promise.resolve({
        data: {
          data: overrides?.simData ?? {
            collision_detected: false,
            removed_voxel_count: 1420,
            collision_details: { count: 0 },
          },
        },
      });
    });
  };

  beforeEach(() => {
    mockPost.mockReset();
    router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: "/", component: { template: "<div/>" } },
        { path: "/equipment-monitor", component: { template: "<div/>" } },
      ],
    });
  });

  const mountWorkbench = () =>
    mount(ProgrammingWorkbench, {
      props: {
        routes: [
          {
            id: 7,
            name: "法兰端盖",
            material_type: "45#钢",
            steps: [
              { name: "端面铣削", description: "Ø50 面铣刀", duration: "3m" },
            ],
          },
        ],
        selectedRouteId: 7,
      },
      global: {
        plugins: [router],
      },
    });

  it("初始默认 fail-closed 锁定 DNC 下发按钮，并拉取实时方言预览与动态轨迹", async () => {
    installDefaultMock();
    const wrapper = mountWorkbench();
    await flushPromises();

    const btn = wrapper.find(".dnc-dispatch-btn");
    expect((btn.element as HTMLButtonElement).disabled).toBe(true);
    expect(wrapper.text()).toContain("硬闸锁定：等待物理校验");
    expect(wrapper.text()).toContain("实时方言引擎");
    expect(wrapper.text()).toContain("1 切削段 · 40×20mm");
  });

  it("体素仿真无碰撞且有材料去除时放行 DNC 硬闸", async () => {
    installDefaultMock({
      simData: {
        collision_detected: false,
        removed_voxel_count: 1420,
        collision_details: { count: 0 },
      },
    });
    const wrapper = mountWorkbench();
    await flushPromises();

    await wrapper.find(".gate-verify-btn").trigger("click");
    await flushPromises();

    const btn = wrapper.find(".dnc-dispatch-btn");
    expect((btn.element as HTMLButtonElement).disabled).toBe(false);
    expect(wrapper.text()).toContain("体素物理校验：已放行");
    expect(wrapper.text()).toContain("1420 体素");
  });

  it("检测到碰撞或请求异常时保持 fail-closed 锁定", async () => {
    installDefaultMock({
      simData: {
        collision_detected: true,
        removed_voxel_count: 100,
        collision_details: { count: 3 },
      },
    });
    const wrapper = mountWorkbench();
    await flushPromises();

    await wrapper.find(".gate-verify-btn").trigger("click");
    await flushPromises();
    expect(
      (wrapper.find(".dnc-dispatch-btn").element as HTMLButtonElement).disabled,
    ).toBe(true);
    expect(wrapper.text()).toContain("硬闸拦截：校验未通过");

    installDefaultMock({ simError: new Error("timeout") });
    await wrapper.find(".gate-verify-btn").trigger("click");
    await flushPromises();
    expect(
      (wrapper.find(".dnc-dispatch-btn").element as HTMLButtonElement).disabled,
    ).toBe(true);
    expect(wrapper.text()).toContain("fail-closed");
  });

  it("切换控制器方言后自动重置硬闸并刷新对应方言 NC 代码", async () => {
    installDefaultMock();
    const wrapper = mountWorkbench();
    await flushPromises();

    await wrapper.find(".gate-verify-btn").trigger("click");
    await flushPromises();
    expect(
      (wrapper.find(".dnc-dispatch-btn").element as HTMLButtonElement).disabled,
    ).toBe(false);

    await wrapper.find(".gate-dialect-select").setValue("gsk_980_25i");
    await flushPromises();
    expect(
      (wrapper.find(".dnc-dispatch-btn").element as HTMLButtonElement).disabled,
    ).toBe(true);
    expect(wrapper.text()).toContain("GSK_980_25I");
  });

  it("方言预览接口离线时降级为离线示例而不阻塞工作台", async () => {
    installDefaultMock({ previewFail: true });
    const wrapper = mountWorkbench();
    await flushPromises();

    expect(wrapper.text()).toContain("离线示例");
    expect(
      (wrapper.find(".dnc-dispatch-btn").element as HTMLButtonElement).disabled,
    ).toBe(true);
  });
});
