import { describe, expect, it, vi } from "vitest";
import { mount, flushPromises } from "@vue/test-utils";
import OntologyGovernancePanel from "@/components/knowledge/OntologyGovernancePanel.vue";
import ForceFieldRunoutPanel from "@/components/equipment/ForceFieldRunoutPanel.vue";
import FlywheelEvolutionPanel from "@/components/flywheel/FlywheelEvolutionPanel.vue";
import * as ontoApi from "@/api/ontologyGovernance";
import * as ffApi from "@/api/forceField";
import * as evoApi from "@/api/evolution";

vi.mock("@/api/ontologyGovernance", () => ({
  getOntologyRegistry: vi.fn(),
  listOntologyProposals: vi.fn(),
  scanOntologyCandidate: vi.fn(),
  approveOntologyProposal: vi.fn(),
  rejectOntologyProposal: vi.fn(),
  auditNationalStandards: vi.fn(),
}));

vi.mock("@/api/forceField", () => ({
  diagnoseRunoutDemo: vi.fn(),
  transferFrfDemo: vi.fn(),
}));

vi.mock("@/api/evolution", () => ({
  getEvolutionStats: vi.fn(),
  listEvolutionProposals: vi.fn(),
  runEvolutionLoop: vi.fn(),
  promoteEvolutionProposal: vi.fn(),
  rejectEvolutionProposal: vi.fn(),
  rollbackEvolutionProposal: vi.fn(),
}));

vi.mock("element-plus", () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() },
  ElCard: { template: '<div class="el-card"><slot name="header" /><slot /></div>' },
  ElButton: { template: '<button class="el-button" @click="$emit(\'click\')"><slot /></button>', emits: ["click"] },
  ElTag: { template: '<span class="el-tag"><slot /></span>' },
  ElAlert: { template: '<div class="el-alert"><slot /></div>' },
  ElEmpty: { template: '<div class="el-empty" />' },
  ElSlider: { template: '<input type="range" />' },
  ElInputNumber: { template: '<input type="number" />' },
}));

describe("Competition Innovation Panels", () => {
  it("renders OntologyGovernancePanel with proposals and standards audit", async () => {
    vi.mocked(ontoApi.getOntologyRegistry).mockResolvedValue({
      ok: true,
      fixed: { entity_types: ["Material"], relation_types: ["uses_tool"], property_keys: ["hardness_hrc"] },
      approved: { entity_types: ["CoolantType"], relation_types: [], property_keys: [] },
      active: { entity_types: ["Material", "CoolantType"], relation_types: ["uses_tool"], property_keys: ["hardness_hrc"] },
    });
    vi.mocked(ontoApi.listOntologyProposals).mockResolvedValue({
      ok: true,
      counts: { total: 1, pending: 1, approved: 0, rejected: 0 },
      proposals: [
        {
          proposal_id: "p-1",
          kind: "property_key",
          name: "hardness",
          status: "pending",
          rationale: "conditions 出现未登记属性键",
          evidence: [{ source_id: "dormer-1", field: "conditions.hardness", excerpt: "", doc_sha256: "" }],
          first_seen: "2026-11-26T00:00:00Z",
          last_seen: "2026-11-26T00:00:00Z",
          occurrences: 2,
          reviewer: "",
          reviewed_at: "",
        },
      ],
    });
    vi.mocked(ontoApi.auditNationalStandards).mockResolvedValue({
      ok: true,
      as_of: "2026-11-26",
      counts: { total: 1, usable: 0, blocked: 1, gaps: 0, clause_level_unverified: 1 },
      results: [
        {
          rule_id: "R-SAFE",
          rule_name: "安全防护",
          as_of: "2026-11-26",
          usable: false,
          state: "repealed",
          standard: { code: "GB 15760-2004", title: "安全防护", effective: "2004-01-01", replaced_by: "GB 15760-2025" },
          clause_level: "unverified",
          may_claim_compliance: false,
          message: "GB 15760-2004 已废止",
        },
      ],
    });

    const wrapper = mount(OntologyGovernancePanel);
    await flushPromises();
    expect(wrapper.text()).toContain("CoolantType");
    expect(wrapper.text()).toContain("hardness");
    expect(wrapper.text()).toContain("GB 15760-2004");
    expect(wrapper.text()).toContain("禁止宣称符合条款");
  });

  it("runs ForceFieldRunoutPanel diagnosis and cross-speed FRF prediction", async () => {
    vi.mocked(ffApi.diagnoseRunoutDemo).mockResolvedValue({
      n_cycles: 3,
      n_angles: 64,
      n_teeth: 4,
      calibration_mode: "uncalibrated_vibration_envelope",
      force_calibrated: false,
      unit: "vibration_envelope",
      tooth_peaks: [3.2, 2.1, 1.5, 2.4],
      dominant_tooth: 1,
      imbalance_ratio: 0.73,
      max_cycle_imbalance_ratio: 0.78,
      imbalance_pct: 73.0,
      peak_value: 3.2,
      peak_exceeded: false,
      risk_level: "critical",
      recommendations: ["建议降低进给"],
      advisory_only: true,
    });
    vi.mocked(ffApi.transferFrfDemo).mockResolvedValue({
      source_rpm: 2250,
      target_rpm: 3600,
      source_freqs_hz: [150, 300],
      target_freqs_hz: [240, 480],
      target_orders: [4, 8],
      extrapolated_beyond_source_band: false,
      matrix_frobenius_norms: { "4": 1.2 },
      mean_u_dc: [0.8, 0.5, 0.3],
      advisory_only: true,
      target_diagnosis: {
        n_cycles: 3,
        n_angles: 64,
        n_teeth: 4,
        calibration_mode: "calibrated_frf",
        force_calibrated: true,
        unit: "N",
        tooth_peaks: [290, 210, 165, 230],
        dominant_tooth: 1,
        imbalance_ratio: 0.56,
        max_cycle_imbalance_ratio: 0.6,
        imbalance_pct: 56.0,
        peak_value: 290,
        peak_exceeded: false,
        risk_level: "critical",
        recommendations: ["跨转速迁移"],
        advisory_only: true,
      },
    });

    const wrapper = mount(ForceFieldRunoutPanel);
    await wrapper.get("button").trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("第 1 齿");
    expect(wrapper.text()).toContain("290.0 N");
    expect(wrapper.text()).toContain("calibrated_frf");
  });

  it("renders FlywheelEvolutionPanel active policy and replay gate telemetry", async () => {
    vi.mocked(evoApi.getEvolutionStats).mockResolvedValue({
      stats: { total: 641, successes: 419, failures: 222, one_pass_rate: 0.6537 },
      top_failure_classes: ["UNSTABLE_FEATURES"],
      prompt_versions: { "orchestrator.gcode_repair.system": [1, 2] },
      active_policy: {
        prompt_id: "orchestrator.gcode_repair.system",
        prompt_version: 2,
        stepdown_recovery: true,
        stepdown_margin: 0.9,
        max_recovery_layers: 6,
        strict_m30_guard: true,
        source: "prompt_policy_block",
      },
    });
    vi.mocked(evoApi.listEvolutionProposals).mockResolvedValue([
      {
        prompt_id: "orchestrator.gcode_repair.system",
        version: 2,
        template: "保守分层 [POLICY: stepdown_recovery=true; stepdown_margin=0.90]",
        rationale: "收紧余量",
        status: "applied",
        gate: {
          passed: true,
          inconclusive: false,
          reasons: ["通过门控"],
          eval_summary: { scored_programs: 8, mean_composite_score: 96.5, min_composite_score: 92.0 },
        },
      },
    ]);

    const wrapper = mount(FlywheelEvolutionPanel);
    await flushPromises();
    expect(wrapper.text()).toContain("641");
    expect(wrapper.text()).toContain("65.37%");
    expect(wrapper.text()).toContain("96.5 / 100");
  });
});
