"""从 JUST_CAS 原始 50 kHz 多物理场时序提取阶次谐波与 Park 电流特征并缓存.

物理动机：
- 既往全频带 RMS 混杂了结构宽带振动、环境噪声与主轴空载供电基波，掩盖了切削参数响应；
- 本脚本按每段主轴转速 f_s = speed/60 与四刃齿通过频率 f_t = 4 * f_s，在频域提取
  1~3 阶齿频窄带能量与 1x 转频偏心能量，并对三相电流 (IU, IV, IW) 构造 Clarke/Park
  矢量模长以剥离工频载波，提取直流负载水平与齿频调制幅值。
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
import time

import numpy as np
import openpyxl

FS = 50_000.0
Z_TEETH = 4


def _narrowband_amp(freqs: np.ndarray, mag_spectrum: np.ndarray, target_hz: float, bw_hz: float = 4.0) -> float:
    """Parseval 等效窄带正弦幅值：sqrt(sum(|X(f)|^2) / 1) in [target-bw, target+bw]."""
    mask = (freqs >= target_hz - bw_hz) & (freqs <= target_hz + bw_hz)
    if not np.any(mask):
        return 0.0
    return float(math.sqrt(float(np.sum(mag_spectrum[mask] ** 2))))


def _harmonic_energy(signal: np.ndarray, fs: float, f_s: float, n_harmonics: int = 3) -> dict[str, float]:
    n = len(signal)
    centered = signal - float(np.mean(signal))
    # 单边幅值谱（除以 n * sqrt(2) 使得 sum(amp^2) 等于时域方差贡献）
    spec = np.fft.rfft(centered)
    freqs = np.fft.rfftfreq(n, d=1.0 / fs)
    # 单边功率谱密度的离散幅值（Parseval: sum(p) = mean(centered^2)）
    amp = np.abs(spec) / n
    amp[1:-1] *= math.sqrt(2.0)
    f_t = Z_TEETH * f_s

    one_x = _narrowband_amp(freqs, amp, f_s, bw_hz=3.0)
    tpf1 = _narrowband_amp(freqs, amp, f_t, bw_hz=4.0)
    tpf2 = _narrowband_amp(freqs, amp, 2.0 * f_t, bw_hz=5.0)
    tpf3 = _narrowband_amp(freqs, amp, 3.0 * f_t, bw_hz=6.0)
    tpf_total = math.sqrt(tpf1 ** 2 + tpf2 ** 2 + tpf3 ** 2)
    total_ac_rms = float(math.sqrt(float(np.mean(centered ** 2))))
    non_tpf_rms = float(math.sqrt(max(total_ac_rms ** 2 - tpf_total ** 2, 0.0)))
    return {
        "ac_rms": total_ac_rms,
        "amp_1x": one_x,
        "amp_tpf1": tpf1,
        "amp_tpf_1to3": tpf_total,
        "non_tpf_rms": non_tpf_rms,
    }


def _clarke_park_features(iu: np.ndarray, iv: np.ndarray, iw: np.ndarray, fs: float, f_s: float) -> dict[str, float]:
    """三相电流 Clarke 变换为 alpha-beta 矢量模长，天然消除工频载波。"""
    c = math.sqrt(2.0 / 3.0)
    i_alpha = c * (iu - 0.5 * iv - 0.5 * iw)
    i_beta = c * (math.sqrt(3.0) / 2.0) * (iv - iw)
    i_park_mag = np.sqrt(i_alpha ** 2 + i_beta ** 2)
    harm = _harmonic_energy(i_park_mag, fs, f_s)
    # 有功/无功或基频幅值估计：各相 RMS 均值
    phase_rms = float(math.sqrt((np.mean(iu ** 2) + np.mean(iv ** 2) + np.mean(iw ** 2)) / 3.0))
    return {
        "phase_rms": phase_rms,
        "park_dc": float(np.mean(i_park_mag)),
        "park_ac_rms": harm["ac_rms"],
        "park_amp_1x": harm["amp_1x"],
        "park_amp_tpf1": harm["amp_tpf1"],
        "park_amp_tpf_1to3": harm["amp_tpf_1to3"],
    }


def extract_file_features(xlsx_path: Path, speed_rpm: float) -> dict[str, float]:
    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    wb.close()
    data = np.asarray(rows, dtype=np.float64)
    fx, fy, fz = data[:, 0], data[:, 1], data[:, 2]
    vx, vy, vz = data[:, 3], data[:, 4], data[:, 5]
    sn = data[:, 6]
    iu, iv, iw = data[:, 7], data[:, 8], data[:, 9]

    f_s = speed_rpm / 60.0
    f_mag = np.sqrt(fx ** 2 + fy ** 2 + fz ** 2)
    v_mag = np.sqrt(vx ** 2 + vy ** 2 + vz ** 2)

    # 三向各自算齿频后矢量合成（保留方向正交能量）
    fx_h = _harmonic_energy(fx, FS, f_s)
    fy_h = _harmonic_energy(fy, FS, f_s)
    fz_h = _harmonic_energy(fz, FS, f_s)
    vx_h = _harmonic_energy(vx, FS, f_s)
    vy_h = _harmonic_energy(vy, FS, f_s)
    vz_h = _harmonic_energy(vz, FS, f_s)
    sn_h = _harmonic_energy(sn, FS, f_s)
    cur_f = _clarke_park_features(iu, iv, iw, FS, f_s)

    return {
        "force_rms": float(np.sqrt(np.mean(f_mag ** 2))),
        "force_mean": float(np.mean(f_mag)),
        "force_p95": float(np.percentile(f_mag, 95)),
        "force_tpf1": float(math.sqrt(fx_h["amp_tpf1"] ** 2 + fy_h["amp_tpf1"] ** 2 + fz_h["amp_tpf1"] ** 2)),
        "force_tpf_1to3": float(math.sqrt(fx_h["amp_tpf_1to3"] ** 2 + fy_h["amp_tpf_1to3"] ** 2 + fz_h["amp_tpf_1to3"] ** 2)),
        "force_1x": float(math.sqrt(fx_h["amp_1x"] ** 2 + fy_h["amp_1x"] ** 2 + fz_h["amp_1x"] ** 2)),
        "force_dc_xy": float(math.sqrt(np.mean(fx) ** 2 + np.mean(fy) ** 2)),
        "fx_rms": float(np.sqrt(np.mean(fx ** 2))),
        "fy_rms": float(np.sqrt(np.mean(fy ** 2))),
        "fz_rms": float(np.sqrt(np.mean(fz ** 2))),
        "vibration_rms": float(np.sqrt(np.mean(v_mag ** 2))),
        "vib_tpf1": float(math.sqrt(vx_h["amp_tpf1"] ** 2 + vy_h["amp_tpf1"] ** 2 + vz_h["amp_tpf1"] ** 2)),
        "vib_tpf_1to3": float(math.sqrt(vx_h["amp_tpf_1to3"] ** 2 + vy_h["amp_tpf_1to3"] ** 2 + vz_h["amp_tpf_1to3"] ** 2)),
        "vib_1x": float(math.sqrt(vx_h["amp_1x"] ** 2 + vy_h["amp_1x"] ** 2 + vz_h["amp_1x"] ** 2)),
        "vib_non_tpf": float(math.sqrt(vx_h["non_tpf_rms"] ** 2 + vy_h["non_tpf_rms"] ** 2 + vz_h["non_tpf_rms"] ** 2)),
        "noise_rms": float(np.sqrt(np.mean(sn ** 2))),
        "noise_tpf1": sn_h["amp_tpf1"],
        "noise_tpf_1to3": sn_h["amp_tpf_1to3"],
        "noise_1x": sn_h["amp_1x"],
        "current_rms": cur_f["phase_rms"],
        "current_park_dc": cur_f["park_dc"],
        "current_park_ac": cur_f["park_ac_rms"],
        "current_park_tpf1": cur_f["park_amp_tpf1"],
        "current_park_tpf_1to3": cur_f["park_amp_tpf_1to3"],
        "current_park_1x": cur_f["park_amp_1x"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    t0 = time.perf_counter()
    payload = json.loads(args.samples.read_text(encoding="utf-8"))
    enriched = []
    for i, row in enumerate(payload["samples"], start=1):
        xlsx_path = args.data_dir / row["file"]
        feats = extract_file_features(xlsx_path, float(row["speed"]))
        merged = {**row, **feats}
        enriched.append(merged)
        if i % 25 == 0:
            print(f"extracted {i}/{len(payload['samples'])} in {time.perf_counter() - t0:.1f}s")

    out_payload = {"source": payload["source"], "n_samples": len(enriched), "samples": enriched}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"saved {len(enriched)} records to {args.out} ({time.perf_counter() - t0:.1f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
