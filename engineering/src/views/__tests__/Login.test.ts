import { describe, it, expect, vi, beforeEach } from "vitest";
import { mount } from "@vue/test-utils";
import { reactive, ref } from "vue";
import { createRouter, createMemoryHistory } from "vue-router";
import { createPinia, setActivePinia } from "pinia";

const mockStart = vi.fn();
const mockRestart = vi.fn();
const mockTauriMode = ref(true);
const mockBackendState = reactive({
  status: "stopped",
  pid: null as number | null,
  progress: 0,
  message: "后端服务已停止",
  last_error: null as string | null,
  started_at: null as string | null,
  restart_count: 0,
  port: 8765,
});

vi.mock("@/composables/useBackendStatus", () => ({
  useBackendStatus: () => ({
    state: mockBackendState,
    tauriMode: mockTauriMode,
    loading: ref(false),
    refresh: vi.fn(),
    start: mockStart,
    stop: vi.fn(),
    restart: mockRestart,
    ping: vi.fn(),
  }),
}));

vi.mock("@/stores/auth", () => ({
  useAuthStore: () => ({
    isAuthenticated: false,
    login: vi.fn(),
    register: vi.fn(),
    guestLogin: vi.fn(),
  }),
}));

vi.mock("vue-i18n", () => ({
  useI18n: () => ({
    t: (k: string) => k,
  }),
}));

import Login from "../Login.vue";

describe("Login.vue 后端状态恢复提示", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    mockStart.mockReset();
    mockRestart.mockReset();
    mockTauriMode.value = true;
    mockBackendState.status = "stopped";
    mockBackendState.message = "后端服务已停止";
  });

  const mountLogin = () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: "/", component: { template: "<div/>" } }],
    });
    return mount(Login, {
      global: {
        plugins: [router],
        stubs: {
          "el-card": { template: "<div><slot/></div>" },
          "el-form": { template: "<form><slot/></form>" },
          "el-form-item": { template: "<div><slot/></div>" },
          "el-input": { template: "<input/>" },
          "el-button": {
            props: ["loading"],
            template: '<button @click="$emit(\'click\')"><slot/></button>',
          },
          "el-divider": { template: "<div><slot/></div>" },
          "el-icon": { template: "<span><slot/></span>" },
        },
      },
    });
  };

  it("桌面模式下后端停止时显示提示并支持一键启动引擎", async () => {
    const wrapper = mountLogin();
    expect(wrapper.find('[data-testid="backend-status-banner"]').exists()).toBe(true);
    expect(wrapper.text()).toContain("本地引擎未运行");

    await wrapper.find('[data-testid="backend-recover-btn"]').trigger("click");
    expect(mockStart).toHaveBeenCalledTimes(1);
  });

  it("桌面模式下后端崩溃时点击启动引擎触发 restart", async () => {
    mockBackendState.status = "crashed";
    const wrapper = mountLogin();
    await wrapper.find('[data-testid="backend-recover-btn"]').trigger("click");
    expect(mockRestart).toHaveBeenCalledTimes(1);
  });

  it("后端运行中时隐藏异常提示条", () => {
    mockBackendState.status = "running";
    const wrapper = mountLogin();
    expect(wrapper.find('[data-testid="backend-status-banner"]').exists()).toBe(false);
  });
});
