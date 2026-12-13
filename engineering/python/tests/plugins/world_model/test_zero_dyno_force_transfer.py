"""无测力计齿频阶次贝叶斯截距迁移模块单测（合成多工况数据）。"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from wm_zero_dyno_force_transfer import (  # noqa: E402
    calibrate_zero_dyno_intercept,
    fit_zero_dyno_transfer_model,
    predict_zero_dyno,
)

LEVELS = (2.0, 1.8, 1.6, 1.4, 1.2)
GROUPS = {"G1": 0.0, "G2": -0.35, "G3": 0.40, "G4": 0.55}


def _synthetic_multimodal_rows(*, noisy_sensor_bias: dict[str, float] | None = None) -> list[dict]:
    bias_map = noisy_sensor_bias or {"G1": 0.0, "G2": 0.0, "G3": 0.0, "G4": 0.0}
    rows = []
    for g, off in GROUPS.items():
        for i in range(25):
            ap = LEVELS[i // 5]
            ae = LEVELS[i % 5]
            force = 35.0 * (ap ** 0.65) * (ae ** 0.50) * math.exp(off)
            # 传感器1：高精度保真传递，自带不同 (ap, ae) 斜率
            s1 = 0.005 * (ap ** 0.20) * (ae ** 0.25) * math.exp(off)
            # 传感器2：跨工况存在明显随机传递偏移（测试贝叶斯自动降权）
            s2 = 0.010 * (ap ** 0.40) * (ae ** 0.15) * math.exp(off + bias_map[g])
            rows.append({
                "group": g,
                "ap": ap,
                "ae": ae,
                "force_rms": force,
                "vib_tpf_1to3": s1,
                "noise_tpf_1to3": s2,
            })
    return rows


def test_bayesian_weights_downweight_mismatched_sensor():
    rows = _synthetic_multimodal_rows(noisy_sensor_bias={"G1": -0.4, "G2": 0.5, "G3": -0.3, "G4": 0.2})
    train = [r for r in rows if r["group"] != "G4"]
    model = fit_zero_dyno_transfer_model(train, "force_rms", ("vib_tpf_1to3", "noise_tpf_1to3"))
    cal = calibrate_zero_dyno_intercept(model, [r for r in rows if r["group"] == "G4"][:3])
    # s1 几乎无跨工况失配，权重应压倒性大于失配严重的 s2
    assert cal["weights"]["vib_tpf_1to3"] > 0.90
    assert cal["weights"]["noise_tpf_1to3"] < 0.10


def test_zero_dyno_recovers_unseen_condition_force_plane():
    rows = _synthetic_multimodal_rows()
    train = [r for r in rows if r["group"] != "G4"]
    hold = [r for r in rows if r["group"] == "G4"]
    model = fit_zero_dyno_transfer_model(train, "force_rms", ("vib_tpf_1to3", "noise_tpf_1to3"))
    cal1 = calibrate_zero_dyno_intercept(model, hold[:1])
    cal5 = calibrate_zero_dyno_intercept(model, hold[:5])
    # 样本越多预测不确定性越窄
    assert cal5["sigma_pred_log"] <= cal1["sigma_pred_log"]
    for row in hold:
        out = predict_zero_dyno(model, cal5, ap=row["ap"], ae=row["ae"])
        assert out["pred"] == pytest.approx(row["force_rms"], rel=0.05)
        assert out["lower"] <= out["pred"] <= out["upper"]


def test_zero_dyno_validates_bad_inputs():
    rows = _synthetic_multimodal_rows()
    with pytest.raises(ValueError):
        fit_zero_dyno_transfer_model([r for r in rows if r["group"] == "G1"], "force_rms", ("vib_tpf_1to3",))
    model = fit_zero_dyno_transfer_model([r for r in rows if r["group"] != "G4"], "force_rms", ("vib_tpf_1to3",))
    with pytest.raises(ValueError):
        calibrate_zero_dyno_intercept(model, [])
    with pytest.raises(ValueError):
        calibrate_zero_dyno_intercept(model, [{"ap": 1.5, "ae": 1.5, "vib_tpf_1to3": 0.0}])
    cal = calibrate_zero_dyno_intercept(model, [r for r in rows if r["group"] == "G4"][:1])
    with pytest.raises(ValueError):
        predict_zero_dyno(model, cal, ap=-1.0, ae=1.5)
