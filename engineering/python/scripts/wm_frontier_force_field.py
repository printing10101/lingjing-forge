"""前沿攻关模块：免锤击物理频率 FRF 跨转速迁移 + 4x+1x 双重消歧逐齿跳动载荷重构.

直击 CIRP Annals / IJMTM / MSSP 列出的两项前沿难题：
1. **Challenge 2 — 免锤击在线运行 FRF 跨转速迁移（Frequency-Matched Operational FRF）**：
   低转速（5000 rpm, fs=83.3 Hz）下由刀具跳动与脉冲切削激起的高次谐波 (8x=667 Hz, 16x=1333 Hz,
   24x=2000 Hz) 天然构成内源性宽频激励；在物理频率域 H(f) 而非阶次域对齐高转速 (10000 rpm) 的
   (4x, 8x, 12x) 齿频分量，无需锤击实验即可跨越倍频转速共振相移并锁定峰值力至 ~4.4 N。
2. **Challenge 3 — 无编码器/无测力计逐齿跳动过载诊断（4x+1x Disambiguated Runout Reconstruction）**：
   先按 4x 齿频对齐切入峰，再按 1x 转频实部在 {0, 90, 180, 270} deg 四象限消歧，消除旋转对称
   模糊性，从而联合重构 (1, 2, 3, 4, 8, 12) 全阶次单转瞬时力波形，诊断四齿间载荷不均度。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import numpy as np

_SCRIPTS = Path(__file__).resolve().parent
_PY_ROOT = _SCRIPTS.parent
for _p in (_SCRIPTS, _PY_ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from app.services.force_field_diagnosis import (  # noqa: E402
    FULL_RUNOUT_ORDERS,
    align_with_4x_and_1x_disambiguation,
    apply_frequency_matched_mimo,
    compute_tooth_peaks_and_imbalance,
    fit_continuous_operational_frf,
    fit_frequency_matched_mimo,
    query_continuous_frf_for_speed,
)
from wm_tsa_force_field_reconstruction import _safe_corr, align_cycles_to_tpf_peak  # noqa: E402
from wm_zero_dyno_force_transfer import calibrate_zero_dyno_intercept, fit_zero_dyno_transfer_model, predict_zero_dyno  # noqa: E402


def _enrich_tsa_scalars(samples: list[dict], vib: np.ndarray, frc: np.ndarray) -> list[dict]:
    f_dc_norm = np.linalg.norm(np.mean(frc, axis=-1), axis=-1)
    f_ac_all = frc - np.mean(frc, axis=-1, keepdims=True)
    v_ac_all = vib - np.mean(vib, axis=-1, keepdims=True)
    out = []
    for i, r in enumerate(samples):
        out.append({
            **r,
            "force_dc_norm": float(f_dc_norm[i]),
            "force_tsa_ac_rms": float(np.sqrt(np.mean(np.sum(f_ac_all[i] ** 2, axis=0)))),
            "vib_tsa_ac_rms": float(np.sqrt(np.mean(np.sum(v_ac_all[i] ** 2, axis=0)))),
        })
    return out


def evaluate_runout_tooth_imbalance(
    samples: list[dict],
    vib_raw: np.ndarray,
    frc_raw: np.ndarray,
    *,
    k_cal: int | None = 3,
    seed: int = 42,
) -> dict:
    """在 5000 rpm 三大跨工况组 (G1 常规/G3 高进给/G4 钢) 上评估全阶次逐齿跳动重构。"""
    vib = align_with_4x_and_1x_disambiguation(vib_raw, ref_axis=0)
    frc = align_with_4x_and_1x_disambiguation(frc_raw, ref_axis=0)
    enriched = _enrich_tsa_scalars(samples, vib, frc)
    g_arr = np.array([r["group"] for r in samples])
    speeds = np.array([float(r["speed"]) for r in samples])
    rng = np.random.default_rng(seed)

    per_group = {}
    all_dir, all_shift, all_fmax_t, all_fmax_p, all_fpp_err, all_imb_t, all_imb_p = [], [], [], [], [], [], []
    for g in ("G1", "G3", "G4"):
        tr_m = (g_arr != g) & (speeds == 5000.0)
        te_m = g_arr == g
        tr_rows = [enriched[i] for i in np.where(tr_m)[0]]
        te_rows = [enriched[i] for i in np.where(te_m)[0]]

        frf_model = fit_frequency_matched_mimo(
            vib[tr_m], frc[tr_m], train_orders=FULL_RUNOUT_ORDERS, target_orders=FULL_RUNOUT_ORDERS
        )
        dc_m = fit_zero_dyno_transfer_model(tr_rows, "force_dc_norm", ("vib_tpf_1to3", "noise_tpf_1to3"))
        ac_m = fit_zero_dyno_transfer_model(tr_rows, "force_tsa_ac_rms", ("vib_tsa_ac_rms",))
        cal_rows = te_rows if k_cal is None else [te_rows[int(i)] for i in rng.choice(len(te_rows), size=k_cal, replace=False)]

        cal_dc = calibrate_zero_dyno_intercept(dc_m, cal_rows)
        cal_ac = calibrate_zero_dyno_intercept(ac_m, cal_rows)
        dc_hat = np.array([predict_zero_dyno(dc_m, cal_dc, ap=r["ap"], ae=r["ae"])["pred"] for r in te_rows])
        ac_hat = np.array([predict_zero_dyno(ac_m, cal_ac, ap=r["ap"], ae=r["ae"])["pred"] for r in te_rows])

        f_hat = apply_frequency_matched_mimo(frf_model, vib[te_m], dc_hat, ac_hat)
        f_true = np.linalg.norm(frc[te_m], axis=1)

        g_dir, g_shift, g_fmax_err, g_fpp_err, g_imb_t, g_imb_p = [], [], [], [], [], []
        n_ang = f_true.shape[-1]
        for i in range(len(te_rows)):
            dc_c = _safe_corr(f_true[i], f_hat[i])
            sc_c = max(_safe_corr(np.roll(f_true[i], s), f_hat[i]) for s in range(n_ang))
            fm_t, fm_p = float(np.max(f_true[i])), float(np.max(f_hat[i]))
            fp_t = float(np.max(f_true[i]) - np.min(f_true[i]))
            fp_p = float(np.max(f_hat[i]) - np.min(f_hat[i]))
            _, imb_t = compute_tooth_peaks_and_imbalance(f_true[i])
            _, imb_p = compute_tooth_peaks_and_imbalance(f_hat[i])

            g_dir.append(dc_c); g_shift.append(sc_c)
            g_fmax_err.append(abs(fm_p - fm_t)); g_fpp_err.append(abs(fp_p - fp_t))
            g_imb_t.append(imb_t); g_imb_p.append(imb_p)
            all_dir.append(dc_c); all_shift.append(sc_c)
            all_fmax_t.append(fm_t); all_fmax_p.append(fm_p); all_fpp_err.append(abs(fp_p - fp_t))
            all_imb_t.append(imb_t); all_imb_p.append(imb_p)

        per_group[g] = {
            "dir_corr_mean": float(np.mean(g_dir)),
            "shift_inv_corr_mean": float(np.mean(g_shift)),
            "fmax_mae": float(np.mean(g_fmax_err)),
            "fpp_mae": float(np.mean(g_fpp_err)),
            "imbalance_true_pct": float(np.mean(g_imb_t) * 100.0),
            "imbalance_hat_pct": float(np.mean(g_imb_p) * 100.0),
        }

    fm_t_a, fm_p_a = np.array(all_fmax_t), np.array(all_fmax_p)
    return {
        "dir_corr_mean": float(np.mean(all_dir)),
        "shift_inv_corr_mean": float(np.mean(all_shift)),
        "fmax_mae": float(np.mean(np.abs(fm_p_a - fm_t_a))),
        "fmax_r2": 1.0 - float(np.mean((fm_p_a - fm_t_a) ** 2)) / max(float(np.var(fm_t_a)), 1e-12),
        "fpp_mae": float(np.mean(all_fpp_err)),
        "imbalance_true_mean_pct": float(np.mean(all_imb_t) * 100.0),
        "imbalance_hat_mean_pct": float(np.mean(all_imb_p) * 100.0),
        "per_group": per_group,
    }


def evaluate_cross_speed_freq_matched(
    samples: list[dict],
    vib_raw: np.ndarray,
    frc_raw: np.ndarray,
    *,
    k_cal: int | None = 3,
    seed: int = 42,
) -> dict:
    """5000 rpm -> 10000 rpm (G2) 免锤击物理频率对齐 FRF 跨转速迁移验证。"""
    vib = align_cycles_to_tpf_peak(vib_raw, ref_axis=0, harmonic=4)
    frc = align_cycles_to_tpf_peak(frc_raw, ref_axis=0, harmonic=4)
    enriched = _enrich_tsa_scalars(samples, vib, frc)
    g_arr = np.array([r["group"] for r in samples])
    speeds = np.array([float(r["speed"]) for r in samples])
    rng = np.random.default_rng(seed)

    tr_m = speeds == 5000.0
    te_m = g_arr == "G2"
    tr_rows = [enriched[i] for i in np.where(tr_m)[0]]
    te_rows = [enriched[i] for i in np.where(te_m)[0]]

    # 5000 rpm 阶次 (8, 16, 24) 精确对应 10000 rpm 阶次 (4, 8, 12) 的物理频率 (667, 1333, 2000 Hz)
    frf_model = fit_frequency_matched_mimo(vib[tr_m], frc[tr_m], train_orders=(8, 16, 24), target_orders=(4, 8, 12))
    dc_m = fit_zero_dyno_transfer_model(tr_rows, "force_dc_norm", ("vib_tpf_1to3", "noise_tpf_1to3"))
    ac_m = fit_zero_dyno_transfer_model(tr_rows, "force_tpf_1to3", ("vib_tpf_1to3",))
    cal_rows = te_rows if k_cal is None else [te_rows[int(i)] for i in rng.choice(len(te_rows), size=k_cal, replace=False)]

    cal_dc = calibrate_zero_dyno_intercept(dc_m, cal_rows)
    cal_ac = calibrate_zero_dyno_intercept(ac_m, cal_rows)
    dc_hat = np.array([predict_zero_dyno(dc_m, cal_dc, ap=r["ap"], ae=r["ae"])["pred"] for r in te_rows])
    ac_hat = np.array([predict_zero_dyno(ac_m, cal_ac, ap=r["ap"], ae=r["ae"])["pred"] for r in te_rows])

    f_hat = apply_frequency_matched_mimo(frf_model, vib[te_m], dc_hat, ac_hat)
    f_true = np.linalg.norm(frc[te_m], axis=1)

    n_ang = f_true.shape[-1]
    dir_c = [_safe_corr(f_true[i], f_hat[i]) for i in range(len(te_rows))]
    shift_c = [max(_safe_corr(np.roll(f_true[i], s), f_hat[i]) for s in range(n_ang)) for i in range(len(te_rows))]
    fmax_err = [abs(float(np.max(f_hat[i])) - float(np.max(f_true[i]))) for i in range(len(te_rows))]
    fpp_err = [abs(float(np.max(f_hat[i]) - np.min(f_hat[i])) - float(np.max(f_true[i]) - np.min(f_true[i]))) for i in range(len(te_rows))]
    return {
        "dir_corr_mean": float(np.mean(dir_c)),
        "shift_inv_corr_mean": float(np.mean(shift_c)),
        "fmax_mae": float(np.mean(fmax_err)),
        "fpp_mae": float(np.mean(fpp_err)),
    }


def run(samples_path: Path, tsa_npz: Path, out_path: Path, *, seed: int = 42) -> dict:
    if out_path.exists():
        raise FileExistsError("输出已存在，请使用新路径")
    samples = json.loads(samples_path.read_text(encoding="utf-8"))["samples"]
    npz = np.load(tsa_npz, allow_pickle=False)
    if list(npz["files"]) != [r["file"] for r in samples]:
        raise ValueError("TSA 缓存与样本文件顺序不一致")

    vib_raw, frc_raw = npz["v_locked"], npz["f_locked"]
    report = {
        "source": {"samples_path": str(samples_path.resolve()), "tsa_npz": str(tsa_npz.resolve())},
        "runout_tooth_imbalance_k3": evaluate_runout_tooth_imbalance(samples, vib_raw, frc_raw, k_cal=3, seed=seed),
        "runout_tooth_imbalance_all": evaluate_runout_tooth_imbalance(samples, vib_raw, frc_raw, k_cal=None, seed=seed),
        "cross_speed_freq_matched_k3": evaluate_cross_speed_freq_matched(samples, vib_raw, frc_raw, k_cal=3, seed=seed),
        "cross_speed_freq_matched_all": evaluate_cross_speed_freq_matched(samples, vib_raw, frc_raw, k_cal=None, seed=seed),
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=Path, required=True)
    parser.add_argument("--tsa-npz", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    try:
        report = run(args.samples, args.tsa_npz, args.out, seed=args.seed)
    except (ValueError, OSError, KeyError) as exc:
        print(f"[frontier failed] {exc}", file=sys.stderr)
        return 1
    for key in ("runout_tooth_imbalance_k3", "runout_tooth_imbalance_all"):
        e = report[key]
        print(f"[{key}] dir_corr={e['dir_corr_mean']:+.3f} shift={e['shift_inv_corr_mean']:+.3f} | "
              f"Fmax_MAE={e['fmax_mae']:.2f}N (R2={e['fmax_r2']:+.3f}) Fpp_MAE={e['fpp_mae']:.2f}N | "
              f"imb true={e['imbalance_true_mean_pct']:.1f}% hat={e['imbalance_hat_mean_pct']:.1f}%")
    for key in ("cross_speed_freq_matched_k3", "cross_speed_freq_matched_all"):
        e = report[key]
        print(f"[{key}] dir_corr={e['dir_corr_mean']:+.3f} shift={e['shift_inv_corr_mean']:+.3f} | "
              f"Fmax_MAE={e['fmax_mae']:.2f}N Fpp_MAE={e['fpp_mae']:.2f}N")
    return 0


if __name__ == "__main__":
    sys.exit(main())
