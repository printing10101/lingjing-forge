export interface SolidReference {
  pitch: number;
  shape: number[];
  origin: number[];
  stock: number[];
  translation: number[];
  surface: number[][];
  cad_mm3: number;
  sampled_mm3: number;
  sha256: string;
}
export interface Candidate {
  name: string;
  text: string;
  tools?: { number: number; diameter: number }[];
  diameter: number;
}
export interface PhysicsInput {
  material: string;
  teeth: number;
  available_kw: number | null;
  rpm: number | null;
  torque_nm: number | null;
  stiffness_n_um: number | null;
  deflection_um: number | null;
  band_low_hz: number | null;
  band_high_hz: number | null;
  life_m: number | null;
}
export interface PhysicsRow {
  line: number;
  tool: string;
  kw: number;
  torque_nm: number;
  force_n: number;
  load_pct: number;
  rpm: number;
  rpm_source: string;
  tooth_hz: number;
  deflection_um: number | null;
  issues: string[];
}
export interface Feedback {
  key: string;
  at: number;
  name: string;
  predicted: number;
  actual: number;
  metric: string;
  line: number;
}
export interface Analysis {
  physics?: {
    model: string;
    coefficients: Record<string,number>;
    rows: PhysicsRow[];
    review: boolean;
    complete: boolean;
    missing_lines: number[];
    flagged_lines: number[];
    life_pct: Record<string, number>;
    energy_wh: number | null;
    max_kw: number | null;
  } | null;
  name: string;
  error?: string;
  interference?: Record<string, number[]>;
  tool_cut_mm?: Record<string, number>;
  sha256: string;
  path: [number, string, number[][]][];
  remaining: number[][];
  overcut: number[][];
  overcut_lines: { line: number; mm3: number }[];
  overcut_mm3: number;
  remaining_mm3: number;
  raw_overcut_mm3: number;
  raw_remaining_mm3: number;
  cut_mm: number;
  rapid_mm: number;
  seconds: number | null;
  cost: number | null;
  program_ended: boolean;
  pareto?: boolean;
}
export interface SolidReport {
  reference: SolidReference;
  results: Analysis[];
}
