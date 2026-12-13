/** 自进化循环、Prompt 版本与 Replay 回归门控 API 客户端 */
import http from "@/utils/http";

export interface RepairPolicySnapshot {
  prompt_id: string;
  prompt_version: number;
  stepdown_recovery: boolean;
  stepdown_margin: number;
  max_recovery_layers: number;
  strict_m30_guard: boolean;
  source: string;
}

export interface EvolutionStatsData {
  stats: {
    total: number;
    failures: number;
    successes: number;
    one_pass_rate: number | null;
    by_source?: Record<string, number>;
    by_code?: Record<string, number>;
  };
  top_failure_classes: string[];
  prompt_versions: Record<string, number[]>;
  active_prompts?: Record<
    string,
    {
      version: number;
      description: string;
      template: string;
    }
  >;
  active_policy?: RepairPolicySnapshot;
}

export interface PromptProposalRecord {
  prompt_id: string;
  version: number;
  template: string;
  rationale: string;
  status: "proposed" | "applied" | "rejected" | "rolled_back";
  base_version?: number;
  updated_at?: string;
  gate?: {
    passed?: boolean;
    inconclusive?: boolean;
    reasons?: string[];
    prompt_version?: number;
    policy?: RepairPolicySnapshot;
    eval_summary?: {
      scored_programs: number;
      mean_composite_score: number | null;
      min_composite_score: number | null;
    };
    per_case?: Array<{
      case_id: string;
      actual_outcome: string;
      error_codes: string[];
      eval_score?: number | null;
    }>;
    baseline_summary?: Record<string, unknown>;
    current_summary?: Record<string, unknown>;
  } | null;
}

export interface EvolutionLoopResult {
  ok: boolean;
  stats: EvolutionStatsData["stats"];
  top_failure_classes: string[];
  proposal: {
    ok: boolean;
    prompt_id: string;
    version: number;
    rationale: string;
  } | null;
  auto_promoted: boolean;
  gate: PromptProposalRecord["gate"];
  report_path: string;
  error: string;
}

export async function getEvolutionStats(): Promise<EvolutionStatsData> {
  const res = await http.get<{ code: number; data: EvolutionStatsData }>("/api/v1/evolution/stats");
  return res.data.data;
}

export async function listEvolutionProposals(): Promise<PromptProposalRecord[]> {
  const res = await http.get<{ code: number; data: { records: PromptProposalRecord[] } }>(
    "/api/v1/evolution/proposals",
  );
  return res.data.data?.records ?? [];
}

export async function runEvolutionLoop(
  allowRuleFallback = true,
): Promise<EvolutionLoopResult> {
  const res = await http.post<{ code: number; data: EvolutionLoopResult }>(
    "/api/v1/evolution/loop/run",
    { allow_rule_fallback: allowRuleFallback },
  );
  return res.data.data;
}

export async function promoteEvolutionProposal(
  promptId: string,
  version: number,
): Promise<{
  ok: boolean;
  final_status: string;
  gate: PromptProposalRecord["gate"];
  error?: string;
}> {
  const res = await http.post(
    `/api/v1/evolution/proposals/${encodeURIComponent(promptId)}/${version}/promote`,
  );
  return res.data.data;
}

export async function rejectEvolutionProposal(
  promptId: string,
  version: number,
): Promise<{ ok: boolean; final_status: string }> {
  const res = await http.post(
    `/api/v1/evolution/proposals/${encodeURIComponent(promptId)}/${version}/reject`,
  );
  return res.data.data;
}

export async function rollbackEvolutionProposal(
  promptId: string,
  version: number,
): Promise<{ ok: boolean; final_status: string }> {
  const res = await http.post(
    `/api/v1/evolution/proposals/${encodeURIComponent(promptId)}/${version}/rollback`,
  );
  return res.data.data;
}
