"""无编码器-无测力计切削力场重构与逐齿跳动过载诊断服务.

将科研侧前沿突破（4x 齿频锁相 + 1x 转频四象限消歧、免锤击物理频率对齐
连续运行 FRF 跨转速迁移）收敛为可被 AgentRuntime、MCP 网关与后端路由
复用的确定性物理诊断能力。

工程诚实契约
------------
1. 提供完整标定矩阵 ``frf_model`` 与标量幅值（``dc_norm_n``、``ac_rms_n``）时，
   输出物理力单位（N），``calibration_mode="calibrated_frf"``，``force_calibrated=True``；
2. 仅提供三向振动周期波形时，输出角域振动包络与无量纲跳动载荷不均度
   ``imbalance_ratio``，显式标记 ``calibration_mode="uncalibrated_vibration_envelope"``
   与 ``force_calibrated=False``，绝不将未标定振动幅值冒充为牛顿力。
"""

from __future__ import annotations

from typing import Any

import numpy as np

FULL_RUNOUT_ORDERS: tuple[int, ...] = (1, 2, 3, 4, 8, 12)


def _validate_cycles_3ch(cycles: Any, name: str = "cycles_3ch") -> np.ndarray:
    arr = np.asarray(cycles, dtype=np.float64)
    if arr.ndim == 2:
        arr = arr[None, :, :]
    if arr.ndim != 3 or arr.shape[1] != 3 or arr.shape[0] < 1 or arr.shape[2] < 8:
        raise ValueError(f"{name} 形状必须为 (3, N_angles) 或 (N_samples, 3, N_angles)，且 N_angles >= 8")
    if not np.all(np.isfinite(arr)):
        raise ValueError(f"{name} 包含 NaN 或 Inf")
    return arr


def align_with_4x_and_1x_disambiguation(cycles_3ch: np.ndarray, *, ref_axis: int = 0) -> np.ndarray:
    """4x 齿频切入峰对齐 + 1x 转频四象限消歧，消除 1x/2x/3x 跳动谐波的 90 度旋转模糊。"""
    arr = _validate_cycles_3ch(cycles_3ch, "cycles_3ch")
    if not (0 <= ref_axis < 3):
        raise ValueError("ref_axis 必须为 0、1 或 2")
    n_samples, _, n_angles = arr.shape
    if n_angles % 4 != 0:
        raise ValueError("n_angles 必须能被 4 整除")
    aligned = np.empty_like(arr)
    quarter = n_angles // 4
    for i in range(n_samples):
        spec_ref = np.fft.rfft(arr[i, ref_axis])
        phi_shift = float(np.angle(spec_ref[4])) / 4.0
        spec = np.fft.rfft(arr[i], axis=-1)
        orders = np.arange(spec.shape[-1], dtype=np.float64)
        cand = np.fft.irfft(spec * np.exp(-1j * orders * phi_shift)[None, :], n=n_angles, axis=-1)
        best_q, best_re = 0, -float("inf")
        for q in range(4):
            rolled = np.roll(cand[ref_axis], -q * quarter)
            re_1x = float(np.real(np.fft.rfft(rolled)[1]))
            if re_1x > best_re:
                best_re, best_q = re_1x, q
        aligned[i] = np.roll(cand, -best_q * quarter, axis=-1)
    return aligned


def compute_tooth_peaks_and_imbalance(wave_1rev: np.ndarray, n_teeth: int = 4) -> tuple[np.ndarray, float]:
    """将单转合力波形按 n_teeth 个刀齿扇区切分，返回各齿峰值力及不均度 (max - min) / mean。"""
    wave = np.asarray(wave_1rev, dtype=np.float64)
    if wave.ndim != 1 or not np.all(np.isfinite(wave)):
        raise ValueError("wave_1rev 必须是有限一维数组")
    if n_teeth < 1:
        raise ValueError("n_teeth 必须 >= 1")
    n_angles = len(wave)
    if n_angles % n_teeth != 0:
        raise ValueError("n_angles 必须能被 n_teeth 整除")
    step = n_angles // n_teeth
    peaks = np.array([float(np.max(wave[q * step : (q + 1) * step])) for q in range(n_teeth)])
    mean_p = float(np.mean(peaks))
    imbalance = float((np.max(peaks) - np.min(peaks)) / max(mean_p, 1e-8))
    return peaks, imbalance


def _mean_unit_dc(force_train: np.ndarray) -> np.ndarray:
    f_dc = np.mean(force_train, axis=-1)
    unit_dc = f_dc / np.maximum(np.linalg.norm(f_dc, axis=-1, keepdims=True), 1e-8)
    mean_u_dc = np.mean(unit_dc, axis=0)
    return mean_u_dc / max(float(np.linalg.norm(mean_u_dc)), 1e-8)


def _solve_mimo_order(x: np.ndarray, y: np.ndarray, reg_frac: float) -> np.ndarray:
    scale = float(np.mean(np.abs(x) ** 2)) + 1e-12
    reg = np.eye(3, dtype=np.complex128) * (reg_frac * scale)
    return np.linalg.solve(x.conj().T @ x + reg, x.conj().T @ y)


def fit_frequency_matched_mimo(
    vib_train: np.ndarray,
    force_train: np.ndarray,
    *,
    train_orders: tuple[int, ...],
    target_orders: tuple[int, ...],
    reg_frac: float = 0.02,
) -> dict[str, Any]:
    """在物理频率对齐的阶次对 (train_order -> target_order) 上拟合复数 MIMO 传递矩阵。"""
    vib_arr = _validate_cycles_3ch(vib_train, "vib_train")
    frc_arr = _validate_cycles_3ch(force_train, "force_train")
    if vib_arr.shape != frc_arr.shape:
        raise ValueError("vib_train 与 force_train 形状必须一致")
    if len(train_orders) != len(target_orders) or not train_orders:
        raise ValueError("train_orders 与 target_orders 长度必须一致且非空")
    v_spec = np.fft.rfft(vib_arr, axis=-1)
    f_spec = np.fft.rfft(frc_arr, axis=-1)
    matrices: dict[int, np.ndarray] = {}
    for m_tr, m_te in zip(train_orders, target_orders):
        if m_tr >= v_spec.shape[-1] or m_te >= v_spec.shape[-1]:
            raise ValueError("阶次超出 Nyquist 范围")
        matrices[int(m_te)] = _solve_mimo_order(v_spec[:, :, m_tr], f_spec[:, :, m_tr], reg_frac)

    return {
        "n_angles": vib_arr.shape[-1],
        "target_orders": list(target_orders),
        "matrices": matrices,
        "mean_u_dc": _mean_unit_dc(frc_arr),
    }


def apply_frequency_matched_mimo(
    frf_model: dict[str, Any],
    vib_test: np.ndarray,
    dc_norms_hat: np.ndarray,
    ac_rms_hat: np.ndarray,
) -> np.ndarray:
    """应用物理频率对齐 MIMO 传递矩阵 + 能量守恒缩放，重构目标转速瞬时合力波形。"""
    vib_arr = _validate_cycles_3ch(vib_test, "vib_test")
    n_angles = int(frf_model["n_angles"])
    if vib_arr.shape[-1] != n_angles:
        raise ValueError(f"vib_test 角点数 ({vib_arr.shape[-1]}) 与模型 ({n_angles}) 不匹配")
    dc_arr = np.asarray(dc_norms_hat, dtype=np.float64)
    ac_arr = np.asarray(ac_rms_hat, dtype=np.float64)
    if dc_arr.shape != (vib_arr.shape[0],) or ac_arr.shape != (vib_arr.shape[0],):
        raise ValueError("dc_norms_hat 与 ac_rms_hat 长度必须等于样本数")

    v_spec = np.fft.rfft(vib_arr, axis=-1)
    f_ac_spec = np.zeros_like(v_spec, dtype=np.complex128)
    for m_te in frf_model["target_orders"]:
        f_ac_spec[:, :, m_te] = v_spec[:, :, m_te] @ np.asarray(frf_model["matrices"][int(m_te)], dtype=np.complex128)
    f_ac = np.fft.irfft(f_ac_spec, n=n_angles, axis=-1)
    raw_ac = np.sqrt(np.mean(np.sum(f_ac**2, axis=1), axis=-1))
    f_ac = f_ac * (ac_arr / np.maximum(raw_ac, 1e-8))[:, None, None]
    u_dc = np.asarray(frf_model["mean_u_dc"], dtype=np.float64)[None, :, None]
    return np.linalg.norm(dc_arr[:, None, None] * u_dc + f_ac, axis=1)


def fit_continuous_operational_frf(
    vib_train: np.ndarray,
    force_train: np.ndarray,
    *,
    source_fs_hz: float,
    source_orders: tuple[int, ...] = (4, 12, 20, 28),
    reg_frac: float = 0.03,
) -> dict[str, Any]:
    """从源工况离散谐波建立连续物理频率域传递模型，支持任意非整数倍转速插值查询。"""
    if source_fs_hz <= 0:
        raise ValueError("source_fs_hz 必须为正")
    vib_arr = _validate_cycles_3ch(vib_train, "vib_train")
    frc_arr = _validate_cycles_3ch(force_train, "force_train")
    if vib_arr.shape != frc_arr.shape:
        raise ValueError("vib_train 与 force_train 形状必须一致")
    v_spec = np.fft.rfft(vib_arr, axis=-1)
    f_spec = np.fft.rfft(frc_arr, axis=-1)
    freqs_hz, matrices = [], []
    for m in source_orders:
        if m >= v_spec.shape[-1]:
            continue
        w = _solve_mimo_order(v_spec[:, :, m], f_spec[:, :, m], reg_frac)
        freqs_hz.append(m * float(source_fs_hz))
        matrices.append(w)
    if not freqs_hz:
        raise ValueError("无有效源谐波阶次")

    return {
        "n_angles": vib_arr.shape[-1],
        "source_freqs_hz": np.array(freqs_hz, dtype=np.float64),
        "source_matrices": np.array(matrices, dtype=np.complex128),
        "mean_u_dc": _mean_unit_dc(frc_arr),
    }


def query_continuous_frf_for_speed(
    continuous_model: dict[str, Any],
    *,
    target_fs_hz: float,
    target_orders: tuple[int, ...] = (4, 8, 12),
    bandwidth_hz: float = 250.0,
) -> dict[str, Any]:
    """按任意目标转频 target_fs_hz 在物理频率域高斯核插值生成 MIMO 传递矩阵。"""
    if target_fs_hz <= 0 or bandwidth_hz <= 0:
        raise ValueError("target_fs_hz 与 bandwidth_hz 必须为正")
    freqs_av = np.asarray(continuous_model["source_freqs_hz"], dtype=np.float64)
    h_av = np.asarray(continuous_model["source_matrices"], dtype=np.complex128)
    matrices: dict[int, np.ndarray] = {}
    for m in target_orders:
        tf = m * float(target_fs_hz)
        kw = np.exp(-0.5 * ((freqs_av - tf) / bandwidth_hz) ** 2)
        kw = kw / max(float(np.sum(kw)), 1e-12)
        matrices[int(m)] = np.tensordot(kw, h_av, axes=(0, 0))
    return {
        "n_angles": int(continuous_model["n_angles"]),
        "target_orders": list(target_orders),
        "matrices": matrices,
        "mean_u_dc": np.asarray(continuous_model["mean_u_dc"], dtype=np.float64),
    }


def _build_runout_recommendations(
    *,
    risk_level: str,
    imbalance_ratio: float,
    dominant_tooth: int,
    peak_exceeded: bool,
    force_calibrated: bool,
) -> list[str]:
    recs: list[str] = []
    if not force_calibrated:
        recs.append("当前处于未标定振动包络模式，载荷不均度可信，但绝对幅值非牛顿力单位。")
    if risk_level == "critical":
        recs.append(
            f"第 {dominant_tooth} 齿载荷显著偏高（不均度 {imbalance_ratio * 100:.1f}%），建议停机检查刀柄跳动、夹头偏心及单齿崩刃。"
        )
        recs.append("若需继续试切，建议将进给速度下调 20% 至 30% 并复核表面质量。")
    elif risk_level == "warning":
        recs.append(
            f"第 {dominant_tooth} 齿载荷略偏高（不均度 {imbalance_ratio * 100:.1f}%），建议下次换刀前复测径向跳动并适当保守设定进给。"
        )
    else:
        recs.append(f"各齿载荷分布较均衡（不均度 {imbalance_ratio * 100:.1f}%），未检出明显单齿跳动过载。")
    if peak_exceeded:
        recs.append("重构峰值力已超过设定限值，严禁直接提升主轴进给，需经物理与工艺审核后再行调整。")
    return recs


def diagnose_runout_from_vibration(
    vibration_3ch: Any,
    *,
    n_teeth: int = 4,
    ref_axis: int = 0,
    imbalance_warn_threshold: float = 0.12,
    imbalance_critical_threshold: float = 0.20,
    peak_force_limit_n: float | None = None,
    frf_model: dict[str, Any] | None = None,
    dc_norm_n: float | list[float] | np.ndarray | None = None,
    ac_rms_n: float | list[float] | np.ndarray | None = None,
) -> dict[str, Any]:
    """无编码器 4x+1x 消歧逐齿跳动过载诊断主入口。"""
    if imbalance_warn_threshold <= 0 or imbalance_critical_threshold <= imbalance_warn_threshold:
        raise ValueError("阈值需满足 0 < imbalance_warn_threshold < imbalance_critical_threshold")
    if peak_force_limit_n is not None and peak_force_limit_n <= 0:
        raise ValueError("peak_force_limit_n 必须为正")

    aligned = align_with_4x_and_1x_disambiguation(vibration_3ch, ref_axis=ref_axis)
    n_samples = aligned.shape[0]

    has_calibration = frf_model is not None and dc_norm_n is not None and ac_rms_n is not None
    if has_calibration:
        dc_arr = (
            np.full(n_samples, float(dc_norm_n), dtype=np.float64)
            if np.ndim(dc_norm_n) == 0
            else np.asarray(dc_norm_n, dtype=np.float64)
        )
        ac_arr = (
            np.full(n_samples, float(ac_rms_n), dtype=np.float64)
            if np.ndim(ac_rms_n) == 0
            else np.asarray(ac_rms_n, dtype=np.float64)
        )
        envelopes = apply_frequency_matched_mimo(frf_model, aligned, dc_arr, ac_arr)
        calibration_mode = "calibrated_frf"
        unit = "N"
    else:
        # 未标定模式下：去除通道直流偏置后计算三向合成动态振动包络，确保不把加速度偏置误作静态力
        ac_vib = aligned - np.mean(aligned, axis=-1, keepdims=True)
        envelopes = np.linalg.norm(ac_vib, axis=1)
        calibration_mode = "uncalibrated_vibration_envelope"
        unit = "vib_rms_unit"

    per_cycle_peaks = []
    per_cycle_imbalance = []
    half_sector = aligned.shape[-1] // (2 * n_teeth)
    for i in range(n_samples):
        # 4x+1x 锁相将第 1..n_teeth 齿的峰值对齐在 0, step, 2*step... 处；
        # 平移半个齿距使各齿峰值位于扇区正中，避免相邻齿峰跨扇区边界污染 max()
        centered_env = np.roll(envelopes[i], half_sector) if half_sector > 0 else envelopes[i]
        peaks_i, imb_i = compute_tooth_peaks_and_imbalance(centered_env, n_teeth=n_teeth)
        per_cycle_peaks.append(peaks_i)
        per_cycle_imbalance.append(imb_i)

    mean_peaks = np.mean(np.stack(per_cycle_peaks, axis=0), axis=0)
    mean_imbalance = float(np.mean(per_cycle_imbalance))
    max_imbalance = float(np.max(per_cycle_imbalance))
    # 风险判定取最严值，防止多转平均掩盖单转突发过载
    effective_imbalance = max(mean_imbalance, max_imbalance)
    dominant_tooth = int(np.argmax(mean_peaks)) + 1
    peak_max = float(np.max(envelopes))

    peak_exceeded = bool(has_calibration and peak_force_limit_n is not None and peak_max > peak_force_limit_n)
    if effective_imbalance >= imbalance_critical_threshold or peak_exceeded:
        risk_level = "critical"
    elif effective_imbalance >= imbalance_warn_threshold:
        risk_level = "warning"
    else:
        risk_level = "normal"

    return {
        "n_cycles": n_samples,
        "n_angles": int(aligned.shape[-1]),
        "n_teeth": n_teeth,
        "calibration_mode": calibration_mode,
        "force_calibrated": has_calibration,
        "unit": unit,
        "tooth_peaks": [round(float(x), 4) for x in mean_peaks],
        "dominant_tooth": dominant_tooth,
        "imbalance_ratio": round(mean_imbalance, 4),
        "max_cycle_imbalance_ratio": round(max_imbalance, 4),
        "imbalance_pct": round(mean_imbalance * 100.0, 2),
        "peak_value": round(peak_max, 4),
        "peak_exceeded": peak_exceeded,
        "risk_level": risk_level,
        "recommendations": _build_runout_recommendations(
            risk_level=risk_level,
            imbalance_ratio=effective_imbalance,
            dominant_tooth=dominant_tooth,
            peak_exceeded=peak_exceeded,
            force_calibrated=has_calibration,
        ),
        "advisory_only": True,
    }


def diagnose_cross_speed_transfer(
    vib_train: Any,
    force_train: Any,
    *,
    source_rpm: float,
    target_rpm: float,
    source_orders: tuple[int, ...] = (4, 8, 12, 16, 20, 24),
    target_orders: tuple[int, ...] = (4, 8, 12),
    bandwidth_hz: float = 250.0,
    vib_test: Any | None = None,
    dc_norms_hat: Any | None = None,
    ac_rms_hat: Any | None = None,
    n_teeth: int = 4,
) -> dict[str, Any]:
    """免锤击连续物理频率域 FRF 跨转速迁移服务接口。"""
    if source_rpm <= 0 or target_rpm <= 0:
        raise ValueError("source_rpm 与 target_rpm 必须为正")
    vib_aligned = align_with_4x_and_1x_disambiguation(vib_train, ref_axis=0)
    frc_aligned = align_with_4x_and_1x_disambiguation(force_train, ref_axis=0)
    source_fs_hz = float(source_rpm) / 60.0
    target_fs_hz = float(target_rpm) / 60.0

    c_model = fit_continuous_operational_frf(
        vib_aligned,
        frc_aligned,
        source_fs_hz=source_fs_hz,
        source_orders=source_orders,
    )
    q_model = query_continuous_frf_for_speed(
        c_model,
        target_fs_hz=target_fs_hz,
        target_orders=target_orders,
        bandwidth_hz=bandwidth_hz,
    )

    src_freqs = c_model["source_freqs_hz"]
    tgt_freqs = np.array([m * target_fs_hz for m in target_orders], dtype=np.float64)
    extrapolated = bool(np.max(tgt_freqs) > np.max(src_freqs) or np.min(tgt_freqs) < np.min(src_freqs))

    result: dict[str, Any] = {
        "source_rpm": float(source_rpm),
        "target_rpm": float(target_rpm),
        "source_freqs_hz": [round(float(f), 2) for f in src_freqs],
        "target_freqs_hz": [round(float(f), 2) for f in tgt_freqs],
        "target_orders": list(q_model["target_orders"]),
        "extrapolated_beyond_source_band": extrapolated,
        "matrix_frobenius_norms": {
            str(m): round(float(np.linalg.norm(mat)), 4) for m, mat in q_model["matrices"].items()
        },
        "mean_u_dc": [round(float(v), 5) for v in q_model["mean_u_dc"]],
        "advisory_only": True,
    }
    if extrapolated:
        result["warning"] = "部分目标齿频超出源转速谐波频率覆盖范围，属于核插值外推，需结合试切复核。"

    if vib_test is not None and dc_norms_hat is not None and ac_rms_hat is not None:
        diag = diagnose_runout_from_vibration(
            vib_test,
            n_teeth=n_teeth,
            frf_model=q_model,
            dc_norm_n=dc_norms_hat,
            ac_rms_n=ac_rms_hat,
        )
        result["target_diagnosis"] = diag

    return result
