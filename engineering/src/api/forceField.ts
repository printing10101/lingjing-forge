/** 无编码器-无测力计切削力场重构与逐齿跳动诊断 API 客户端 */
import http from "@/utils/http";

export interface RunoutDiagnosisResult {
  n_cycles: number;
  n_angles: number;
  n_teeth: number;
  calibration_mode: "calibrated_frf" | "uncalibrated_vibration_envelope";
  force_calibrated: boolean;
  unit: string;
  tooth_peaks: number[];
  dominant_tooth: number;
  imbalance_ratio: number;
  max_cycle_imbalance_ratio: number;
  imbalance_pct: number;
  peak_value: number;
  peak_exceeded: boolean;
  risk_level: "normal" | "warning" | "critical";
  recommendations: string[];
  advisory_only: boolean;
}

export interface TransferFrfResult {
  source_rpm: number;
  target_rpm: number;
  source_freqs_hz: number[];
  target_freqs_hz: number[];
  target_orders: number[];
  extrapolated_beyond_source_band: boolean;
  matrix_frobenius_norms: Record<string, number>;
  mean_u_dc: number[];
  advisory_only: boolean;
  warning?: string;
  target_diagnosis?: RunoutDiagnosisResult;
}

export async function diagnoseRunoutDemo(params: {
  n_teeth?: number;
  demo_runout_overload: number;
}): Promise<RunoutDiagnosisResult> {
  const res = await http.post<{ ok: boolean; data: RunoutDiagnosisResult }>(
    "/api/v1/force-field/diagnose-runout",
    {
      sample_demo: true,
      n_teeth: params.n_teeth ?? 4,
      demo_runout_overload: params.demo_runout_overload,
    },
  );
  return res.data.data;
}

export async function transferFrfDemo(params: {
  source_rpm: number;
  target_rpm: number;
  n_teeth?: number;
  demo_runout_overload: number;
}): Promise<TransferFrfResult> {
  const res = await http.post<{ ok: boolean; data: TransferFrfResult }>(
    "/api/v1/force-field/transfer-frf",
    {
      sample_demo: true,
      source_rpm: params.source_rpm,
      target_rpm: params.target_rpm,
      n_teeth: params.n_teeth ?? 4,
      demo_runout_overload: params.demo_runout_overload,
    },
  );
  return res.data.data;
}
