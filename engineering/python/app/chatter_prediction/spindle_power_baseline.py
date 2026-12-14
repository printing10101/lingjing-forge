"""低成本主轴功率/电流颤振降级基线（无外接测力计/高采样加速度计时适用）。

设计背景（对标工业现场与 FANUC AI Servo Monitor 思路）：
    中小机加车间通常没有 Kistler 测力计或 25.6kHz 加速度计，但支持 OPC UA /
    FOCAS 的机床能稳定提供 100Hz~1kHz 主轴功率或伺服负载电流序列。
    本模块仅依赖 NumPy，通过剥离主轴转频与刀齿通过频率谐波，提取非谐波
    调制能量占比，输出保守的趋势预警与试验降级基线。

安全边界：
    - 置信度上限强制锁定为 0.65（仅作趋势预警与试验降级兜底，不替代
      加速度计/测力计精标定与人工审核）。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

MAX_BASELINE_CONFIDENCE: float = 0.65
BASELINE_DISCLAIMER: str = (
    "低成本主轴功率/电流基线：仅作趋势预警与无外接传感器车间降级兜底，不替代三向加速度计/测力计精标定与工程师审核。"
)


@dataclass
class SpindlePowerChatterReport:
    """低成本主轴功率颤振评估报告。"""

    state: str  # "stable" | "marginal" | "chatter"
    confidence: float
    mean_power: float
    rms_power: float
    power_cv: float
    non_harmonic_energy_ratio: float
    dominant_anomaly_hz: float | None
    sample_count: int
    warnings: list[str] = field(default_factory=list)
    disclaimer: str = BASELINE_DISCLAIMER

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "confidence": round(self.confidence, 4),
            "mean_power": round(self.mean_power, 4),
            "rms_power": round(self.rms_power, 4),
            "power_cv": round(self.power_cv, 4),
            "non_harmonic_energy_ratio": round(self.non_harmonic_energy_ratio, 4),
            "dominant_anomaly_hz": (
                round(self.dominant_anomaly_hz, 2) if self.dominant_anomaly_hz is not None else None
            ),
            "sample_count": self.sample_count,
            "warnings": list(self.warnings),
            "disclaimer": self.disclaimer,
        }


def assess_spindle_power_chatter(
    power_series: Sequence[float] | np.ndarray,
    *,
    sample_rate_hz: float,
    spindle_rpm: float,
    tooth_count: int = 4,
    harmonic_tolerance_hz: float = 5.0,
) -> SpindlePowerChatterReport:
    """基于主轴功率/伺服电流序列评估颤振倾向。

    Args:
        power_series: 主轴功率（kW）或负载电流（A/%）采样序列（至少 16 点）。
        sample_rate_hz: 采样频率（Hz，推荐 ≥ 100 Hz，OPC UA 典型 100~1000 Hz）。
        spindle_rpm: 当前主轴转速（RPM）。
        tooth_count: 刀具齿数（用于排除正常刀齿通过频率及其谐波）。
        harmonic_tolerance_hz: 谐波剔除半带宽（Hz）。

    Raises:
        ValueError: 输入长度不足、含非有限值或采样/转速参数非法（fail-closed）。
    """
    arr = np.asarray(power_series, dtype=np.float64)
    if arr.ndim != 1 or arr.size < 16:
        raise ValueError("power_series 必须为至少 16 个点的一维序列")
    if not np.all(np.isfinite(arr)):
        raise ValueError("power_series 包含 NaN 或 Inf，拒绝评估")
    if sample_rate_hz <= 0:
        raise ValueError("sample_rate_hz 必须为正")
    if spindle_rpm <= 0:
        raise ValueError("spindle_rpm 必须为正")
    if tooth_count < 1:
        raise ValueError("tooth_count 必须 ≥ 1")

    mean_power = float(np.mean(arr))
    rms_power = float(np.sqrt(np.mean(arr**2)))
    ac = arr - mean_power
    ac_std = float(np.std(ac))
    denom = max(abs(mean_power), 1e-6)
    power_cv = ac_std / denom

    # 加汉宁窗做单边谱分析，抑制频谱泄漏
    window = np.hanning(arr.size)
    spectrum = np.fft.rfft(ac * window)
    power_spec = np.abs(spectrum) ** 2
    freqs = (
        np.fft.rfft_frequencies(arr.size, d=1.0 / sample_rate_hz)
        if hasattr(np.fft, "rfft_frequencies")
        else np.fft.rfftfreq(arr.size, d=1.0 / sample_rate_hz)
    )

    # 排除极低频漂移（<= 2 Hz）
    valid_mask = freqs > 2.0
    total_ac_energy = float(np.sum(power_spec[valid_mask]))

    # 排除主轴基频及其倍频、刀齿通过频率（f_tooth = f_spindle * Z）及其前 5 次谐波
    non_harmonic_mask = valid_mask.copy()
    f_spindle = spindle_rpm / 60.0
    f_tooth = f_spindle * tooth_count
    harmonic_centers = [f_spindle, 2.0 * f_spindle] + [k * f_tooth for k in range(1, 6)]
    for center in harmonic_centers:
        if center <= freqs[-1] + harmonic_tolerance_hz:
            non_harmonic_mask &= np.abs(freqs - center) > harmonic_tolerance_hz

    if total_ac_energy <= 1e-12 or not np.any(non_harmonic_mask):
        non_harmonic_ratio = 0.0
        dominant_anomaly_hz = None
    else:
        non_harmonic_energy = float(np.sum(power_spec[non_harmonic_mask]))
        non_harmonic_ratio = min(1.0, non_harmonic_energy / total_ac_energy)
        masked_spec = np.where(non_harmonic_mask, power_spec, -1.0)
        peak_idx = int(np.argmax(masked_spec))
        dominant_anomaly_hz = float(freqs[peak_idx]) if masked_spec[peak_idx] > 0 else None

    warnings: list[str] = []
    if sample_rate_hz < 100.0:
        warnings.append(f"当前采样率 {sample_rate_hz:.1f}Hz 低于 100Hz，高频颤振模态可能混叠，仅作低频负载趋势参考。")

    if power_cv >= 0.15 and non_harmonic_ratio >= 0.45:
        state = "chatter"
        confidence = min(MAX_BASELINE_CONFIDENCE, 0.45 + 0.20 * min(1.0, power_cv / 0.30))
        warnings.append(
            f"检测到高幅值非谐波主轴负载波动（CV={power_cv:.3f}, 非谐波占比={non_harmonic_ratio:.2f}），疑似颤振。"
        )
    elif power_cv >= 0.08 and non_harmonic_ratio >= 0.30:
        state = "marginal"
        confidence = min(MAX_BASELINE_CONFIDENCE, 0.40 + 0.15 * min(1.0, power_cv / 0.20))
        warnings.append(
            f"检测到中等非谐波功率波动（CV={power_cv:.3f}, 非谐波占比={non_harmonic_ratio:.2f}），建议关注切削稳定性。"
        )
    else:
        state = "stable"
        confidence = min(MAX_BASELINE_CONFIDENCE, 0.55 if sample_rate_hz >= 100.0 else 0.40)

    return SpindlePowerChatterReport(
        state=state,
        confidence=confidence,
        mean_power=mean_power,
        rms_power=rms_power,
        power_cv=power_cv,
        non_harmonic_energy_ratio=non_harmonic_ratio,
        dominant_anomaly_hz=dominant_anomaly_hz,
        sample_count=int(arr.size),
        warnings=warnings,
    )
