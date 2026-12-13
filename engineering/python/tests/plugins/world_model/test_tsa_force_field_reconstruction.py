"""无编码器盲锁相 TSA 与跨工况瞬时力波形重构单测（合成滑差与物理传递数据）。"""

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
from wm_tsa_force_field_reconstruction import (  # noqa: E402
    fit_order_mimo_transfer,
    reconstruct_ac_waveforms,
    synthesize_full_resultant_waveforms,
)


def _synthetic_slipped_signals(*, true_rpm: float = 4976.0, fs: float = 50_000.0, duration: float = 1.0):
    n = int(fs * duration)
    t = np.arange(n) / fs
    f_s = true_rpm / 60.0
    f_t = 4.0 * f_s
    rng = np.random.default_rng(7)
    # 构造三向脉冲力波（含 1x/2x 齿频）与经未知相移/耦合后的三向振动 + 宽带噪声
    phase0 = 0.7
    fx = 40.0 + 18.0 * np.cos(2 * math.pi * f_t * t + phase0) + 6.0 * np.cos(4 * math.pi * f_t * t + 0.3)
    fy = 25.0 + 14.0 * np.sin(2 * math.pi * f_t * t + phase0) - 4.0 * np.sin(4 * math.pi * f_t * t)
    fz = 15.0 + 8.0 * np.cos(2 * math.pi * f_t * t + phase0 - 0.5)

    # 线性耦合至振动 + 强非同步干扰
    vx = 0.01 * (fx - 40.0) + 0.004 * (fy - 25.0) + 0.3 * np.sin(2 * math.pi * 211.0 * t) + rng.normal(0, 0.15, n)
    vy = 0.008 * (fy - 25.0) - 0.003 * (fx - 40.0) + 0.3 * np.cos(2 * math.pi * 417.0 * t) + rng.normal(0, 0.15, n)
    vz = 0.012 * (fz - 15.0) + rng.normal(0, 0.15, n)
    return np.column_stack([fx, fy, fz, vx, vy, vz])


def test_blind_speed_locking_recovers_slipped_rpm_and_preserves_tsa_amplitude():
    data = _synthetic_slipped_signals(true_rpm=4976.0)
    fs_est = estimate_true_fs_linear_comb(data[:, 3:6], nominal_rpm=5000.0)
    assert fs_est * 60.0 == pytest.approx(4976.0, abs=1.5)

    locked = compute_tsa_cycle(data, fs_est)
    nominal = compute_tsa_cycle(data, 5000.0 / 60.0)
    # 盲锁相 TSA 保留了真实交流振幅，而标称转速 TSA 会因滑差严重衰减
    assert np.std(locked["force_xyz"][0]) > 2.5 * np.std(nominal["force_xyz"][0])


def test_mimo_order_transfer_and_full_waveform_synthesis():
    rng = np.random.default_rng(11)
    n_angles = 120
    theta = np.linspace(0, 2 * math.pi, n_angles, endpoint=False)

    def make_pair(dc_mag: float, scale_ac: float, phase: float):
        fx = dc_mag * 0.8 + scale_ac * (15.0 * np.cos(4 * theta + phase) + 5.0 * np.sin(8 * theta + 2 * phase))
        fy = dc_mag * 0.5 + scale_ac * (12.0 * np.sin(4 * theta + phase) - 4.0 * np.cos(8 * theta + 2 * phase))
        fz = dc_mag * 0.33 + scale_ac * (7.0 * np.cos(4 * theta + phase - 0.4))
        # 未知复数传递：幅值缩放 + 通道交叉耦合 + 滞后
        vx = 0.01 * (fx - fx.mean()) + 0.003 * (fy - fy.mean())
        vy = 0.012 * (fy - fy.mean()) - 0.002 * (fx - fx.mean())
        vz = 0.015 * (fz - fz.mean())
        return np.stack([vx, vy, vz]), np.stack([fx, fy, fz])

    tr_v, tr_f = [], []
    for _ in range(12):
        v, f = make_pair(float(rng.uniform(40, 80)), float(rng.uniform(0.6, 1.4)), float(rng.uniform(0, 2 * math.pi)))
        tr_v.append(v); tr_f.append(f)
    mimo = fit_order_mimo_transfer(np.array(tr_v), np.array(tr_f), orders=(4, 8, 12))

    te_v, te_f = make_pair(100.0, 1.8, 1.23)
    ac_hat = reconstruct_ac_waveforms(mimo, te_v)[0]
    for ax in range(3):
        assert np.corrcoef(te_f[ax] - te_f[ax].mean(), ac_hat[ax])[0, 1] > 0.98

    dc_true_norm = np.array([float(np.linalg.norm(te_f.mean(axis=-1)))])
    full_hat = synthesize_full_resultant_waveforms(mimo, te_v[None, :, :], dc_true_norm)[0]
    full_true = np.linalg.norm(te_f, axis=0)
    assert np.corrcoef(full_true, full_hat)[0, 1] > 0.98
    assert float(np.max(full_hat)) == pytest.approx(float(np.max(full_true)), rel=0.05)
