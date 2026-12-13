"""前沿模块单测：4x+1x 双重消歧跳动对齐、逐齿载荷不均度与物理频率对齐 FRF。"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from wm_extract_just_cas_tsa import compute_tsa_cycle, estimate_true_fs_linear_comb  # noqa: E402
from wm_frontier_force_field import (  # noqa: E402
    align_with_4x_and_1x_disambiguation,
    apply_frequency_matched_mimo,
    compute_tooth_peaks_and_imbalance,
    fit_continuous_operational_frf,
    fit_frequency_matched_mimo,
    query_continuous_frf_for_speed,
)


def test_disambiguation_removes_90deg_tooth_ambiguity():
    n_angles = 120
    theta = np.linspace(0, 2 * math.pi, n_angles, endpoint=False)
    # 构造带显著 1x 偏心跳动 + 4x 齿频的波形，人为施加 90 度与 180 度离散转角偏移
    base_x = 10.0 * np.cos(4 * theta) + 4.0 * np.cos(theta)
    base_y = 8.0 * np.sin(4 * theta) + 3.0 * np.sin(theta)
    base_z = 5.0 * np.cos(4 * theta - 0.3)
    c0 = np.stack([base_x, base_y, base_z])
    c1 = np.roll(c0, 30, axis=-1)   # +90 deg
    c2 = np.roll(c0, 65, axis=-1)   # +195 deg

    aligned = align_with_4x_and_1x_disambiguation(np.stack([c0, c1, c2]), ref_axis=0)
    assert np.corrcoef(aligned[0, 0], aligned[1, 0])[0, 1] > 0.999
    assert np.corrcoef(aligned[0, 0], aligned[2, 0])[0, 1] > 0.995
    assert np.corrcoef(aligned[0, 1], aligned[2, 1])[0, 1] > 0.995


def test_tooth_imbalance_and_freq_matched_frf():
    rng = np.random.default_rng(21)
    n_angles = 120
    theta = np.linspace(0, 2 * math.pi, n_angles, endpoint=False)

    # 低转速训练集：能量落在 8x (= 2 * 4x) 与 16x (= 2 * 8x)
    tr_v, tr_f = [], []
    for _ in range(10):
        dc = float(rng.uniform(50, 90))
        ph = float(rng.uniform(0, 2 * math.pi))
        fx = dc * 0.8 + 14.0 * np.cos(8 * theta + ph) + 5.0 * np.sin(16 * theta + 2 * ph)
        fy = dc * 0.5 + 11.0 * np.sin(8 * theta + ph) - 4.0 * np.cos(16 * theta + 2 * ph)
        fz = dc * 0.3 + 6.0 * np.cos(8 * theta + ph)
        vx = 0.01 * (fx - fx.mean()) + 0.002 * (fy - fy.mean())
        vy = 0.012 * (fy - fy.mean())
        vz = 0.015 * (fz - fz.mean())
        tr_v.append(np.stack([vx, vy, vz]))
        tr_f.append(np.stack([fx, fy, fz]))

    frf = fit_frequency_matched_mimo(np.array(tr_v), np.array(tr_f), train_orders=(8, 16), target_orders=(4, 8))

    # 高转速测试集（翻倍）：相同物理频率落在 4x, 8x！
    fx_t = 70.0 + 16.0 * np.cos(4 * theta + 0.5) + 6.0 * np.sin(8 * theta + 1.0)
    fy_t = 44.0 + 13.0 * np.sin(4 * theta + 0.5) - 5.0 * np.cos(8 * theta + 1.0)
    fz_t = 26.0 + 7.0 * np.cos(4 * theta + 0.5)
    f_t = np.stack([fx_t, fy_t, fz_t])
    v_t = np.stack([0.01 * (fx_t - fx_t.mean()) + 0.002 * (fy_t - fy_t.mean()),
                    0.012 * (fy_t - fy_t.mean()), 0.015 * (fz_t - fz_t.mean())])

    dc_norm = np.array([float(np.linalg.norm(f_t.mean(axis=-1)))])
    ac_rms = np.array([float(np.sqrt(np.mean(np.sum((f_t - f_t.mean(axis=-1, keepdims=True)) ** 2, axis=0))))])
    f_hat = apply_frequency_matched_mimo(frf, v_t[None, :, :], dc_norm, ac_rms)[0]
    f_true = np.linalg.norm(f_t, axis=0)
    assert np.corrcoef(f_true, f_hat)[0, 1] > 0.97

    # 校验单齿不均度计算
    peaks, imb = compute_tooth_peaks_and_imbalance(np.array([10.0] * 30 + [15.0] * 30 + [10.0] * 30 + [5.0] * 30))
    assert list(peaks) == pytest.approx([10.0, 15.0, 10.0, 5.0])
    assert imb == pytest.approx(1.0)


def test_continuous_frf_interpolation_and_short_window_tracking():
    # 1. 连续非整数倍转速 FRF 查询：仅从 (4, 12, 20) 源谐波插值预测任意目标转频 (如 1.46x 转速)
    rng = np.random.default_rng(99)
    theta = np.linspace(0, 2 * math.pi, 120, endpoint=False)
    tr_v, tr_f = [], []
    for _ in range(8):
        ph = float(rng.uniform(0, 2 * math.pi))
        fx = 60.0 + 12.0 * np.cos(4 * theta + ph) + 6.0 * np.cos(12 * theta + 3 * ph)
        fy = 40.0 + 10.0 * np.sin(4 * theta + ph) + 5.0 * np.sin(12 * theta + 3 * ph)
        fz = 25.0 + 5.0 * np.cos(4 * theta + ph)
        vx, vy, vz = 0.01 * (fx - fx.mean()), 0.01 * (fy - fy.mean()), 0.01 * (fz - fz.mean())
        tr_v.append(np.stack([vx, vy, vz]))
        tr_f.append(np.stack([fx, fy, fz]))

    c_frf = fit_continuous_operational_frf(
        np.array(tr_v), np.array(tr_f), source_fs_hz=83.3, source_orders=(4, 12, 20)
    )
    q_frf = query_continuous_frf_for_speed(c_frf, target_fs_hz=121.7, target_orders=(4, 8, 12))
    assert set(q_frf["matrices"].keys()) == {4, 8, 12}

    # 2. 0.25s 短窗盲锁相抗滑差（仅 12,500 点，约 20 转）
    fs = 50_000.0
    t = np.arange(12_500) / fs
    f_t = 4.0 * (4975.0 / 60.0)
    fx_s = 15.0 * np.cos(2 * math.pi * f_t * t)
    fy_s = 12.0 * np.sin(2 * math.pi * f_t * t)
    fz_s = 6.0 * np.cos(2 * math.pi * f_t * t)
    v_short = np.column_stack([0.01 * fx_s, 0.01 * fy_s, 0.01 * fz_s]) + rng.normal(0, 0.05, (12_500, 3))
    fs_est = estimate_true_fs_linear_comb(v_short, nominal_rpm=5000.0)
    assert fs_est * 60.0 == pytest.approx(4975.0, abs=3.0)
    cyc = compute_tsa_cycle(np.column_stack([fx_s, fy_s, fz_s, v_short]), fs_est)
    assert cyc["force_xyz"].shape == (3, 120)
