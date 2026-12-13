"""少样本截距校准、预测区间与磨损漂移核查的单测（合成数据）。"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from wm_param_calibration_and_drift import (  # noqa: E402
    calibrate_intercept,
    evaluate_few_shot_calibration,
    evaluate_wear_drift,
    predict_with_interval,
)

LEVELS = (2.0, 1.8, 1.6, 1.4, 1.2)
GROUPS = {
    "G1": (800.0, 5000.0, 0.0),
    "G2": (800.0, 10000.0, 0.0),
    "G3": (1600.0, 5000.0, 0.0),
    "G4": (800.0, 5000.0, 1.0),
}
OFFSETS = {"G1": 0.0, "G2": -0.35, "G3": 0.40, "G4": 0.55}


def _synthetic_samples(*, drift_per_step: float = 0.0) -> list[dict]:
    rows = []
    for group, (feed, speed, material) in GROUPS.items():
        for index in range(25):
            ap = LEVELS[index // 5]
            ae = LEVELS[index % 5]
            drift = math.exp(drift_per_step * index)
            value = 30.0 * (ap ** 0.65) * (ae ** 0.50) * math.exp(OFFSETS[group]) * drift
            rows.append(
                {
                    "file": f"{group}_{index + 1:02d}.xlsx",
                    "group": group,
                    "index": index + 1,
                    "ap": ap,
                    "ae": ae,
                    "feed": feed,
                    "speed": speed,
                    "material": material,
                    "force_rms": value,
                    "noise_rms": value * 0.01,
                }
            )
    return rows


def test_calibrate_intercept_recovers_offset_and_interval():
    slopes = {"b_ap": 0.65, "b_ae": 0.50}
    cal_rows = [
        {"ap": 2.0, "ae": 2.0, "force_rms": 30.0 * (2.0 ** 0.65) * (2.0 ** 0.50) * math.exp(0.55)},
        {"ap": 1.2, "ae": 1.2, "force_rms": 30.0 * (1.2 ** 0.65) * (1.2 ** 0.50) * math.exp(0.55)},
    ]
    cal = calibrate_intercept(slopes, cal_rows, "force_rms", sigma_log=0.05)
    assert cal["k"] == 2
    assert cal["intercept"] == pytest.approx(math.log(30.0) + 0.55, abs=1e-6)
    assert cal["sigma_pred_log"] == pytest.approx(0.05 * math.sqrt(1.5), abs=1e-6)

    out = predict_with_interval(slopes, cal["intercept"], ap=1.6, ae=1.6, sigma_log=0.05, k_cal=2)
    expected = 30.0 * (1.6 ** 0.65) * (1.6 ** 0.50) * math.exp(0.55)
    assert out["pred"] == pytest.approx(expected, rel=1e-5)
    assert out["lower"] < out["pred"] < out["upper"]


def test_calibrate_intercept_rejects_empty_and_invalid_inputs():
    slopes = {"b_ap": 0.65, "b_ae": 0.50}
    with pytest.raises(ValueError):
        calibrate_intercept(slopes, [], "force_rms")
    with pytest.raises(ValueError):
        predict_with_interval(slopes, 3.0, ap=0.0, ae=1.0, sigma_log=0.05, k_cal=1)


def test_few_shot_calibration_improves_over_zero_shot():
    samples = _synthetic_samples(drift_per_step=0.0)
    res = evaluate_few_shot_calibration(samples, "force_rms", k_values=(1, 3, 5), repeats=5, seed=1)
    lc = res["learning_curve"]
    assert lc["1"]["hier_mae_mean"] < lc["0"]["hier_mae_mean"]
    assert lc["3"]["hier_r2_vs_hold_mean"] > 0.95
    assert lc["5"]["hier_r2_vs_hold_mean"] >= lc["5"]["scratch_r2_vs_hold_mean"] - 0.05


def test_wear_drift_detects_planted_drift_and_null_when_absent():
    clean = evaluate_wear_drift(_synthetic_samples(drift_per_step=0.0), "force_rms")
    assert abs(clean["joint_model"]["pct_drift_25_steps"]) < 0.5

    drifted = evaluate_wear_drift(_synthetic_samples(drift_per_step=0.008), "force_rms")
    assert drifted["joint_model"]["c_per_step"] == pytest.approx(0.008, abs=1e-4)
    assert drifted["joint_model"]["pct_drift_25_steps"] > 15.0
    assert drifted["within_cv_comparison"]["r2_with_index"] > drifted["within_cv_comparison"]["r2_base"]
