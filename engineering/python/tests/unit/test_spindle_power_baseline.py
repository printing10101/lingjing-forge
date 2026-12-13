"""低成本主轴功率颤振基线单元测试。"""

from __future__ import annotations

import numpy as np
import pytest

from app.chatter_prediction.spindle_power_baseline import (
    MAX_BASELINE_CONFIDENCE,
    assess_spindle_power_chatter,
)

pytestmark = pytest.mark.unit


def test_steady_tooth_passing_signal_classified_stable():
    fs = 1000.0
    t = np.arange(0, 1.0, 1.0 / fs)
    # 3000 RPM = 50 Hz; 4齿刀齿通过频率 = 200 Hz（属正常周期切削力，非颤振）
    signal = 4.0 + 0.12 * np.sin(2 * np.pi * 200.0 * t) + 0.05 * np.sin(2 * np.pi * 50.0 * t)
    report = assess_spindle_power_chatter(signal, sample_rate_hz=fs, spindle_rpm=3000.0, tooth_count=4)
    assert report.state == "stable"
    assert report.confidence <= MAX_BASELINE_CONFIDENCE
    assert report.non_harmonic_energy_ratio < 0.2


def test_non_harmonic_chatter_modulation_detected():
    fs = 1000.0
    t = np.arange(0, 1.0, 1.0 / fs)
    # 3000 RPM (50 Hz), 4 齿 (200 Hz)；注入 137 Hz 非谐波高幅值颤振分量
    signal = (
        4.0
        + 0.10 * np.sin(2 * np.pi * 200.0 * t)
        + 1.15 * np.sin(2 * np.pi * 137.0 * t)
    )
    report = assess_spindle_power_chatter(signal, sample_rate_hz=fs, spindle_rpm=3000.0, tooth_count=4)
    assert report.state == "chatter"
    assert report.confidence <= MAX_BASELINE_CONFIDENCE
    assert report.dominant_anomaly_hz is not None
    assert abs(report.dominant_anomaly_hz - 137.0) <= 3.0
    assert any("疑似颤振" in w for w in report.warnings)


def test_invalid_inputs_rejected_fail_closed():
    with pytest.raises(ValueError, match="16"):
        assess_spindle_power_chatter([1.0, 2.0], sample_rate_hz=1000.0, spindle_rpm=3000.0)
    with pytest.raises(ValueError, match="NaN"):
        assess_spindle_power_chatter([1.0] * 15 + [float("nan")], sample_rate_hz=1000.0, spindle_rpm=3000.0)
    with pytest.raises(ValueError, match="sample_rate_hz"):
        assess_spindle_power_chatter([1.0] * 32, sample_rate_hz=0.0, spindle_rpm=3000.0)
