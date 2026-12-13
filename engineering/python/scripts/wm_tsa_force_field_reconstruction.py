"""无编码器-无测力计双无约束下的多尺度铣削力场物理可逆重构.

融合两条物理互补支路：
1. **交流动力学支路（Order-Domain MIMO Transfer）**：
   基于盲锁相虚拟编码器 TSA 提取的单转三向振动波形，在齿频谐波阶次 (4, 8, 12)
   通过复数 MIMO 传递矩阵 H(m) 反演瞬时三向交流切削力波形 F_AC(theta)；
2. **静态直流基座支路（Zero-Dyno Bayesian Intercept Transfer）**：
   鉴于加速度计物理上盲于 0 Hz 静态力分量，利用分层截距同构迁移与贝叶斯声振融合
   反演未知工况在 (ap, ae) 处的静态直流合力基座与源工况主直流方向矢量 u_DC；
3. **矢量全波形合成**：
   F(theta) = || F_DC_hat + F_AC_hat(theta) ||_2，同时输出单转瞬时合力波形、
   瞬时峰值力 F_max 及峰峰值动态波动。
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from wm_zero_dyno_force_transfer import (  # noqa: E402
    calibrate_zero_dyno_intercept,
    fit_zero_dyno_transfer_model,
    predict_zero_dyno,
)

DEFAULT_ORDERS = (4, 8, 12)


def align_cycles_to_tpf_peak(cycles_3ch: np.ndarray, *, ref_axis: int = 0, harmonic: int = 4) -> np.ndarray:
    """将三向周期波形 (N, 3, N_ANGLES) 平移对齐至参考轴基频谐波零相位峰值.

    物理意义：消除无硬件触发同步下不同传感器采集卡之间的未知启动延迟，
    同时严格保留三向通道间的相对相位及高阶谐波 (8x, 12x) 的波形形态耦合。
    """
    n_samples, _, n_angles = cycles_3ch.shape
    aligned = np.empty_like(cycles_3ch)
    for i in range(n_samples):
        c_ref = np.fft.rfft(cycles_3ch[i, ref_axis])[harmonic]
        phi_shift = np.angle(c_ref) / float(harmonic)  # radians to shift so harmonic phase -> 0
        spec = np.fft.rfft(cycles_3ch[i], axis=-1)
        orders = np.arange(spec.shape[-1], dtype=np.float64)
        rot = np.exp(-1j * orders * phi_shift)[None, :]
        aligned[i] = np.fft.irfft(spec * rot, n=n_angles, axis=-1)
    return aligned


def fit_order_mimo_transfer(
    vib_cycles: np.ndarray,
    force_cycles: np.ndarray,
    *,
    orders: tuple[int, ...] = DEFAULT_ORDERS,
    reg_frac: float = 0.005,
) -> dict:
    """拟合角域阶次复数 MIMO 传递矩阵 H(m): V_xyz(m) -> F_xyz(m)，并估计源工况平均直流方向。"""
    if vib_cycles.ndim != 3 or force_cycles.ndim != 3 or vib_cycles.shape != force_cycles.shape:
        raise ValueError("vib_cycles 与 force_cycles 形状必须为 (N, 3, N_ANGLES)")
    n_samples, _, n_angles = vib_cycles.shape
    if n_samples < 3:
        raise ValueError("训练样本不足")

    v_spec = np.fft.rfft(vib_cycles, axis=-1)
    f_spec = np.fft.rfft(force_cycles, axis=-1)

    order_matrices = {}
    for m in orders:
        if m >= v_spec.shape[-1]:
            raise ValueError(f"阶次 {m} 超出 Nyquist 范围")
        x = v_spec[:, :, m]  # (N, 3)
        y = f_spec[:, :, m]  # (N, 3)
        scale = float(np.mean(np.abs(x) ** 2)) + 1e-12
        reg = np.eye(3, dtype=np.complex128) * (reg_frac * scale)
        w = np.linalg.solve(x.conj().T @ x + reg, x.conj().T @ y)
        order_matrices[int(m)] = w

    # 源工况平均归一化直流力矢量方向（顺铣坐标系下保持物理一致性）
    f_dc = np.mean(force_cycles, axis=-1)  # (N, 3)
    dc_norms = np.linalg.norm(f_dc, axis=-1, keepdims=True)
    unit_dc = f_dc / np.maximum(dc_norms, 1e-8)
    mean_u_dc = np.mean(unit_dc, axis=0)
    mean_u_dc = mean_u_dc / max(float(np.linalg.norm(mean_u_dc)), 1e-8)

    return {
        "n_angles": n_angles,
        "orders": list(orders),
        "matrices": order_matrices,
        "mean_u_dc": mean_u_dc,
    }


def reconstruct_ac_waveforms(transfer_model: dict, vib_cycles: np.ndarray) -> np.ndarray:
    """由单转三向振动波形 (N, 3, N_ANGLES) 无测力计反演三向交流力波形 (N, 3, N_ANGLES)。"""
    n_angles = transfer_model["n_angles"]
    if vib_cycles.ndim == 2:
        vib_cycles = vib_cycles[None, :, :]
    v_spec = np.fft.rfft(vib_cycles, axis=-1)
    f_ac_spec = np.zeros_like(v_spec, dtype=np.complex128)
    for m in transfer_model["orders"]:
        w = transfer_model["matrices"][int(m)]
        f_ac_spec[:, :, m] = v_spec[:, :, m] @ w
    return np.fft.irfft(f_ac_spec, n=n_angles, axis=-1)


def synthesize_full_resultant_waveforms(
    transfer_model: dict,
    vib_cycles: np.ndarray,
    dc_norms_hat: np.ndarray,
    ac_rms_targets: np.ndarray | None = None,
) -> np.ndarray:
    """合成完整单转瞬时合力波形 F(theta) = || dc_hat * u_DC + F_AC_hat(theta) ||_2.

    当提供 ``ac_rms_targets``（来自跨转速守恒的齿频能量传递模型）时，对复数 MIMO 反演波
    执行总交流 RMS 能量守恒缩放，以防止高频未见共振峰放大波形幅值。
    """
    f_ac = reconstruct_ac_waveforms(transfer_model, vib_cycles)
    if ac_rms_targets is not None:
        raw_ac_rms = np.sqrt(np.mean(np.sum(f_ac ** 2, axis=1), axis=-1))
        scale = ac_rms_targets / np.maximum(raw_ac_rms, 1e-8)
        f_ac = f_ac * scale[:, None, None]
    u_dc = transfer_model["mean_u_dc"][None, :, None]  # (1, 3, 1)
    f_dc = dc_norms_hat[:, None, None] * u_dc
    f_full_xyz = f_dc + f_ac
    return np.linalg.norm(f_full_xyz, axis=1)


def _safe_corr(a: np.ndarray, b: np.ndarray) -> float:
    sa, sb = float(np.std(a)), float(np.std(b))
    if sa < 1e-12 or sb < 1e-12:
        return 0.0
    return float(np.corrcoef(a, b)[0, 1])


def _evaluate_tsa_mode(
    samples: list[dict],
    vib_cycles: np.ndarray,
    force_cycles: np.ndarray,
    *,
    orders: tuple[int, ...] = DEFAULT_ORDERS,
    k_cal: int | None = 3,
    conserve_ac_energy: bool = True,
    align_tpf_phase: bool = True,
    seed: int = 42,
) -> dict:
    groups = sorted({r["group"] for r in samples})
    group_arr = np.array([r["group"] for r in samples])
    rng = np.random.default_rng(seed)

    if align_tpf_phase:
        vib_cycles = align_cycles_to_tpf_peak(vib_cycles, ref_axis=0, harmonic=4)
        force_cycles = align_cycles_to_tpf_peak(force_cycles, ref_axis=0, harmonic=4)

    # 真实单转瞬时合力与直流基准
    f_dc_true = np.mean(force_cycles, axis=-1)
    f_dc_true_norm = np.linalg.norm(f_dc_true, axis=-1)
    enriched = [{**r, "force_dc_norm": float(f_dc_true_norm[i])} for i, r in enumerate(samples)]

    axis_corrs = {0: [], 1: [], 2: []}
    res_corrs = []
    shift_inv_corrs = []
    fmax_preds, fmax_trues = [], []
    fpp_preds, fpp_trues = [], []
    per_group = {}
    n_angles = force_cycles.shape[-1]

    for g in groups:
        tr_mask = group_arr != g
        te_mask = group_arr == g
        tr_rows = [enriched[i] for i in np.where(tr_mask)[0]]
        te_rows = [enriched[i] for i in np.where(te_mask)[0]]

        mimo = fit_order_mimo_transfer(vib_cycles[tr_mask], force_cycles[tr_mask], orders=orders, reg_frac=0.02)
        dc_model = fit_zero_dyno_transfer_model(tr_rows, "force_dc_norm", ("vib_tpf_1to3", "noise_tpf_1to3"))

        if k_cal is None:
            cal_rows = te_rows
        else:
            idx = rng.choice(len(te_rows), size=k_cal, replace=False)
            cal_rows = [te_rows[int(i)] for i in idx]
        cal = calibrate_zero_dyno_intercept(dc_model, cal_rows)
        dc_hat = np.array([predict_zero_dyno(dc_model, cal, ap=r["ap"], ae=r["ae"])["pred"] for r in te_rows])

        ac_rms_hat = None
        if conserve_ac_energy:
            ac_model = fit_zero_dyno_transfer_model(tr_rows, "force_tpf_1to3", ("vib_tpf_1to3",))
            cal_ac = calibrate_zero_dyno_intercept(ac_model, cal_rows)
            ac_rms_hat = np.array([predict_zero_dyno(ac_model, cal_ac, ap=r["ap"], ae=r["ae"])["pred"] for r in te_rows])

        f_ac_hat = reconstruct_ac_waveforms(mimo, vib_cycles[te_mask])
        if ac_rms_hat is not None:
            raw_ac_rms = np.sqrt(np.mean(np.sum(f_ac_hat ** 2, axis=1), axis=-1))
            f_ac_hat = f_ac_hat * (ac_rms_hat / np.maximum(raw_ac_rms, 1e-8))[:, None, None]
        f_res_hat = synthesize_full_resultant_waveforms(mimo, vib_cycles[te_mask], dc_hat, ac_rms_targets=ac_rms_hat)

        f_true_te = force_cycles[te_mask]
        f_ac_true = f_true_te - np.mean(f_true_te, axis=-1, keepdims=True)
        f_res_true = np.linalg.norm(f_true_te, axis=1)

        g_res_corrs, g_shift_corrs, g_fmax_err, g_fpp_err = [], [], [], []
        for idx_i in range(len(te_rows)):
            for ax in range(3):
                axis_corrs[ax].append(_safe_corr(f_ac_true[idx_i, ax], f_ac_hat[idx_i, ax]))
            rc = _safe_corr(f_res_true[idx_i], f_res_hat[idx_i])
            sc = max(_safe_corr(np.roll(f_res_true[idx_i], s), f_res_hat[idx_i]) for s in range(n_angles))
            res_corrs.append(rc)
            shift_inv_corrs.append(sc)
            g_res_corrs.append(rc)
            g_shift_corrs.append(sc)

            fm_t = float(np.max(f_res_true[idx_i]))
            fm_p = float(np.max(f_res_hat[idx_i]))
            fp_t = float(np.max(f_res_true[idx_i]) - np.min(f_res_true[idx_i]))
            fp_p = float(np.max(f_res_hat[idx_i]) - np.min(f_res_hat[idx_i]))
            fmax_trues.append(fm_t)
            fmax_preds.append(fm_p)
            fpp_trues.append(fp_t)
            fpp_preds.append(fp_p)
            g_fmax_err.append(abs(fm_p - fm_t))
            g_fpp_err.append(abs(fp_p - fp_t))

        per_group[g] = {
            "resultant_corr_mean": float(np.mean(g_res_corrs)),
            "shift_inv_corr_mean": float(np.mean(g_shift_corrs)),
            "fmax_mae": float(np.mean(g_fmax_err)),
            "fpp_mae": float(np.mean(g_fpp_err)),
        }

    fmax_t_a, fmax_p_a = np.array(fmax_trues), np.array(fmax_preds)
    fpp_t_a, fpp_p_a = np.array(fpp_trues), np.array(fpp_preds)
    return {
        "ac_corr_mean": {
            "Fx": float(np.mean(axis_corrs[0])),
            "Fy": float(np.mean(axis_corrs[1])),
            "Fz": float(np.mean(axis_corrs[2])),
        },
        "resultant_corr_mean": float(np.mean(res_corrs)),
        "resultant_corr_median": float(np.median(res_corrs)),
        "shift_inv_corr_mean": float(np.mean(shift_inv_corrs)),
        "shift_inv_corr_median": float(np.median(shift_inv_corrs)),
        "fmax_mae": float(np.mean(np.abs(fmax_p_a - fmax_t_a))),
        "fmax_r2": 1.0 - float(np.mean((fmax_p_a - fmax_t_a) ** 2)) / max(float(np.var(fmax_t_a)), 1e-12),
        "fpp_mae": float(np.mean(np.abs(fpp_p_a - fpp_t_a))),
        "per_group": per_group,
    }


def run(samples_path: Path, tsa_npz: Path, out_path: Path, *, seed: int = 42) -> dict:
    if out_path.exists():
        raise FileExistsError("输出已存在，请使用新路径")
    samples = json.loads(samples_path.read_text(encoding="utf-8"))["samples"]
    npz = np.load(tsa_npz, allow_pickle=False)

    # 校验文件顺序一致
    if list(npz["files"]) != [r["file"] for r in samples]:
        raise ValueError("TSA 缓存与样本文件顺序不一致")

    rpm_diff = np.abs(npz["vib_locked_rpm"] - npz["force_true_rpm"])
    rpm_slip_from_nominal = np.abs(npz["force_true_rpm"] - npz["nominal_rpm"])

    report = {
        "source": {"samples_path": str(samples_path.resolve()), "tsa_npz": str(tsa_npz.resolve()), "n_samples": len(samples)},
        "blind_speed_locking_accuracy": {
            "mean_abs_rpm_err_vs_force": float(np.mean(rpm_diff)),
            "median_abs_rpm_err_vs_force": float(np.median(rpm_diff)),
            "max_abs_rpm_err_vs_force": float(np.max(rpm_diff)),
            "mean_true_slip_from_nominal_rpm": float(np.mean(rpm_slip_from_nominal)),
        },
        "ablation_nominal_rpm_tsa_all": _evaluate_tsa_mode(samples, npz["v_nominal"], npz["f_nominal"], k_cal=None, conserve_ac_energy=True, seed=seed),
        "ablation_no_energy_conserve_all": _evaluate_tsa_mode(samples, npz["v_locked"], npz["f_locked"], k_cal=None, conserve_ac_energy=False, seed=seed),
        "ours_locked_tsa_k3": _evaluate_tsa_mode(samples, npz["v_locked"], npz["f_locked"], k_cal=3, conserve_ac_energy=True, seed=seed),
        "ours_locked_tsa_all": _evaluate_tsa_mode(samples, npz["v_locked"], npz["f_locked"], k_cal=None, conserve_ac_energy=True, seed=seed),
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
        print(f"[tsa_reconstruction failed] {exc}", file=sys.stderr)
        return 1
    sp = report["blind_speed_locking_accuracy"]
    print(f"[Speed Locking] mean_err={sp['mean_abs_rpm_err_vs_force']:.2f} rpm (median={sp['median_abs_rpm_err_vs_force']:.2f}) "
          f"vs nominal slip={sp['mean_true_slip_from_nominal_rpm']:.2f} rpm")
    for key in ("ablation_nominal_rpm_tsa_all", "ablation_no_energy_conserve_all", "ours_locked_tsa_k3", "ours_locked_tsa_all"):
        e = report[key]
        ac = e["ac_corr_mean"]
        print(f"[{key}] AC_corr=(Fx:{ac['Fx']:+.3f}, Fy:{ac['Fy']:+.3f}, Fz:{ac['Fz']:+.3f}) | "
              f"Full_corr={e['resultant_corr_mean']:+.3f} shift_inv={e['shift_inv_corr_mean']:+.3f} (med={e['shift_inv_corr_median']:+.3f}) | "
              f"F_max MAE={e['fmax_mae']:.2f}N (R2={e['fmax_r2']:+.3f}) F_pp MAE={e['fpp_mae']:.2f}N")
    return 0


if __name__ == "__main__":
    sys.exit(main())
