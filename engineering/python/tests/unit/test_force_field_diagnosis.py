"""力场重构与逐齿跳动过载诊断服务单测（app.services.force_field_diagnosis）。"""

from __future__ import annotations

import math

import numpy as np
import pytest

from app.services.force_field_diagnosis import (
    diagnose_cross_speed_transfer,
    diagnose_runout_from_vibration,
    fit_frequency_matched_mimo,
)


def _make_runout_vibration(n_angles: int = 120, runout_mod: float = 0.0) -> np.ndarray:
    theta = np.linspace(0, 2 * math.pi, n_angles, endpoint=False)
    mod = 1.0 + runout_mod * np.cos(theta)
    vx = mod * 10.0 * np.cos(4 * theta) + 1.5 * runout_mod * np.cos(theta)
    vy = mod * 8.0 * np.sin(4 * theta) + 1.0 * runout_mod * np.sin(theta)
    vz = mod * 5.0 * np.cos(4 * theta - 0.3)
    return np.stack([vx, vy, vz])


def test_uncalibrated_vibration_envelope_marks_honest_mode_and_risk():
    balanced = _make_runout_vibration(runout_mod=0.0)
    res_ok = diagnose_runout_from_vibration(balanced)
    assert res_ok["force_calibrated"] is False
    assert res_ok["calibration_mode"] == "uncalibrated_vibration_envelope"
    assert res_ok["unit"] == "vib_rms_unit"
    assert res_ok["risk_level"] == "normal"
    assert res_ok["imbalance_ratio"] < 0.05

    skewed = _make_runout_vibration(runout_mod=0.35)
    # 施加 +90 度采样延迟，验证 4x+1x 消歧后仍能准确锁定同一主导齿与高不均度
    skewed_shifted = np.roll(skewed, 30, axis=-1)
    res_a = diagnose_runout_from_vibration(skewed)
    res_b = diagnose_runout_from_vibration(skewed_shifted)
    assert res_a["risk_level"] == "critical"
    assert res_a["dominant_tooth"] == res_b["dominant_tooth"]
    assert res_a["imbalance_ratio"] == pytest.approx(res_b["imbalance_ratio"], abs=1e-3)
    assert any("不均度" in r for r in res_a["recommendations"])


def test_calibrated_frf_diagnosis_outputs_newtons_and_limit_check():
    rng = np.random.default_rng(7)
    n_angles = 120
    theta = np.linspace(0, 2 * math.pi, n_angles, endpoint=False)
    tr_v, tr_f = [], []
    for _ in range(8):
        ph = float(rng.uniform(0, 2 * math.pi))
        fx = 70.0 + 16.0 * np.cos(4 * theta + ph) + 4.0 * np.cos(theta + ph)
        fy = 45.0 + 12.0 * np.sin(4 * theta + ph) + 3.0 * np.sin(theta + ph)
        fz = 25.0 + 6.0 * np.cos(4 * theta + ph)
        vx = 0.01 * (fx - fx.mean())
        vy = 0.01 * (fy - fy.mean())
        vz = 0.01 * (fz - fz.mean())
        tr_v.append(np.stack([vx, vy, vz]))
        tr_f.append(np.stack([fx, fy, fz]))

    frf = fit_frequency_matched_mimo(
        np.array(tr_v),
        np.array(tr_f),
        train_orders=(1, 4, 8, 12),
        target_orders=(1, 4, 8, 12),
    )
    res = diagnose_runout_from_vibration(
        tr_v[0],
        frf_model=frf,
        dc_norm_n=87.0,
        ac_rms_n=15.0,
        peak_force_limit_n=80.0,
    )
    assert res["force_calibrated"] is True
    assert res["calibration_mode"] == "calibrated_frf"
    assert res["unit"] == "N"
    assert res["peak_exceeded"] is True
    assert res["risk_level"] == "critical"


def test_cross_speed_transfer_service_with_extrapolation_warning():
    rng = np.random.default_rng(13)
    n_angles = 120
    theta = np.linspace(0, 2 * math.pi, n_angles, endpoint=False)
    tr_v, tr_f = [], []
    for _ in range(6):
        ph = float(rng.uniform(0, 2 * math.pi))
        fx = 60.0 + 12.0 * np.cos(4 * theta + ph) + 5.0 * np.cos(8 * theta + ph)
        fy = 40.0 + 10.0 * np.sin(4 * theta + ph) + 4.0 * np.sin(8 * theta + ph)
        fz = 20.0 + 5.0 * np.cos(4 * theta + ph)
        tr_v.append(np.stack([0.01 * (fx - fx.mean()), 0.01 * (fy - fy.mean()), 0.01 * (fz - fz.mean())]))
        tr_f.append(np.stack([fx, fy, fz]))

    out = diagnose_cross_speed_transfer(
        np.array(tr_v),
        np.array(tr_f),
        source_rpm=5000.0,
        target_rpm=10000.0,
        source_orders=(4, 8, 12),
        target_orders=(4, 8, 12),
        vib_test=tr_v[0],
        dc_norms_hat=[75.0],
        ac_rms_hat=[12.0],
    )
    assert out["extrapolated_beyond_source_band"] is True
    assert "warning" in out
    assert out["target_diagnosis"]["force_calibrated"] is True
    assert set(out["matrix_frobenius_norms"].keys()) == {"4", "8", "12"}


def test_invalid_inputs_rejected():
    with pytest.raises(ValueError):
        diagnose_runout_from_vibration(np.ones((2, 120)))
    with pytest.raises(ValueError):
        diagnose_runout_from_vibration(np.full((3, 120), np.nan))
    with pytest.raises(ValueError):
        diagnose_runout_from_vibration(_make_runout_vibration(), imbalance_warn_threshold=0.3, imbalance_critical_threshold=0.2)
