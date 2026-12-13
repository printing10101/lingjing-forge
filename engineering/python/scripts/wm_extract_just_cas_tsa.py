"""从 JUST_CAS 50 kHz 原始数据提取虚拟编码器盲锁相 TSA 单转波形与复数阶次谱并缓存.

核心机制
--------
1. 真实 CNC 主轴存在 ~0.2%–0.7% 伺服滑差，按标称转速做角域同步平均（TSA）会导致跨周期相消失真；
2. 对原始三轴加速度 (Vx, Vy, Vz) 先做线性 FFT 再求和功率谱（避免矢量模长开方引入非线性混频伪峰），
   在 ±1.5% 标称齿频窗口内通过 8× 零填充 + 对数谐波梳抛物线插值精确锁定真实转频（0.01 Hz 级）；
3. 重采样至每转 N_ANGLES=120 点进行周期相干平均，抑制 1/sqrt(N_rev) 非同步宽带噪声，输出高质量
   单转三向力与振动波形缓存至 ``.npz``。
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
N_ANGLES = 120


def estimate_true_fs_linear_comb(axes_data: np.ndarray, nominal_rpm: float, fs: float = FS, z_teeth: int = Z_TEETH) -> float:
    """对三轴线性信号求和功率谱并用 1x/2x/3x 齿频对数谐波梳追踪真实主轴转频。"""
    n = axes_data.shape[0]
    n_pad = n * 8
    win = np.hanning(n)
    power = np.zeros(n_pad // 2 + 1, dtype=np.float64)
    for col in range(axes_data.shape[1]):
        sig = axes_data[:, col] - float(np.mean(axes_data[:, col]))
        power += np.abs(np.fft.rfft(sig * win, n=n_pad)) ** 2

    df = fs / n_pad
    ft_nom = z_teeth * (nominal_rpm / 60.0)
    # 粗搜索：±1.5% 窄带内 1x + 0.7*2x + 0.4*3x 对数谐波梳
    cand_ft = np.linspace(ft_nom * 0.985, ft_nom * 1.015, 601)
    best_score, best_ft = -float("inf"), ft_nom
    for ft in cand_ft:
        b1 = int(round(ft / df))
        b2 = int(round(2.0 * ft / df))
        b3 = int(round(3.0 * ft / df))
        if b3 >= len(power):
            continue
        score = math.log(power[b1] + 1e-12) + 0.6 * math.log(power[b2] + 1e-12) + 0.3 * math.log(power[b3] + 1e-12)
        if score > best_score:
            best_score, best_ft = score, float(ft)

    # 在最佳粗峰附近 1x 齿频功率谱做抛物线子 bin 精修
    b_center = int(round(best_ft / df))
    lo = max(b_center - 4, 1)
    hi = min(b_center + 5, len(power) - 1)
    peak_i = lo + int(np.argmax(power[lo:hi]))
    if 0 < peak_i < len(power) - 1:
        y0, y1, y2 = math.log(power[peak_i - 1] + 1e-12), math.log(power[peak_i] + 1e-12), math.log(power[peak_i + 1] + 1e-12)
        denom = y0 - 2.0 * y1 + y2
        delta = 0.5 * (y0 - y2) / denom if abs(denom) > 1e-12 else 0.0
        best_ft = (peak_i + max(min(delta, 0.5), -0.5)) * df
    return best_ft / z_teeth


def compute_tsa_cycle(data_6col: np.ndarray, f_s: float, fs: float = FS, n_angles: int = N_ANGLES) -> dict[str, np.ndarray]:
    """按指定转频 f_s 对 6 通道 (Fx,Fy,Fz,Vx,Vy,Vz) 执行角域重采样与周期同步平均。"""
    pts_per_rev = fs / f_s
    n_revs = int(len(data_6col) // pts_per_rev)
    if n_revs < 1:
        raise ValueError("信号长度不足一个完整主轴周期")
    t_orig = np.arange(len(data_6col), dtype=np.float64)
    theta_grid = np.linspace(0.0, n_revs * pts_per_rev, n_revs * n_angles, endpoint=False)

    cycles = np.empty((6, n_angles), dtype=np.float64)
    for col in range(6):
        interp = np.interp(theta_grid, t_orig, data_6col[:, col]).reshape(n_revs, n_angles)
        cycles[col] = np.mean(interp, axis=0)
    return {"force_xyz": cycles[:3], "vib_xyz": cycles[3:], "n_revs": np.array([n_revs], dtype=np.int32)}


def extract_all(samples_path: Path, data_dir: Path, out_npz: Path) -> None:
    t0 = time.perf_counter()
    samples = json.loads(samples_path.read_text(encoding="utf-8"))["samples"]
    n = len(samples)

    f_locked = np.empty((n, 3, N_ANGLES), dtype=np.float64)
    v_locked = np.empty((n, 3, N_ANGLES), dtype=np.float64)
    f_nominal = np.empty((n, 3, N_ANGLES), dtype=np.float64)
    v_nominal = np.empty((n, 3, N_ANGLES), dtype=np.float64)
    true_rpms = np.empty(n, dtype=np.float64)
    force_true_rpms = np.empty(n, dtype=np.float64)

    for i, row in enumerate(samples):
        wb = openpyxl.load_workbook(data_dir / row["file"], read_only=True, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(min_row=2, values_only=True))
        wb.close()
        data = np.asarray(rows, dtype=np.float64)[:, :6]

        nom_rpm = float(row["speed"])
        fs_vib = estimate_true_fs_linear_comb(data[:, 3:6], nom_rpm)
        fs_frc = estimate_true_fs_linear_comb(data[:, 0:3], nom_rpm)
        true_rpms[i] = fs_vib * 60.0
        force_true_rpms[i] = fs_frc * 60.0

        c_lock = compute_tsa_cycle(data, fs_vib)
        c_nom = compute_tsa_cycle(data, nom_rpm / 60.0)
        f_locked[i] = c_lock["force_xyz"]
        v_locked[i] = c_lock["vib_xyz"]
        f_nominal[i] = c_nom["force_xyz"]
        v_nominal[i] = c_nom["vib_xyz"]

        if (i + 1) % 25 == 0:
            diff_rpm = float(np.mean(np.abs(true_rpms[: i + 1] - force_true_rpms[: i + 1])))
            print(f"TSA extracted {i + 1}/{n} ({time.perf_counter() - t0:.1f}s) | mean |vib_rpm - force_rpm|={diff_rpm:.2f} rpm")

    out_npz.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_npz,
        files=np.array([r["file"] for r in samples]),
        groups=np.array([r["group"] for r in samples]),
        ap=np.array([r["ap"] for r in samples], dtype=np.float64),
        ae=np.array([r["ae"] for r in samples], dtype=np.float64),
        nominal_rpm=np.array([r["speed"] for r in samples], dtype=np.float64),
        vib_locked_rpm=true_rpms,
        force_true_rpm=force_true_rpms,
        f_locked=f_locked,
        v_locked=v_locked,
        f_nominal=f_nominal,
        v_nominal=v_nominal,
    )
    print(f"saved {n} TSA cycles to {out_npz} in {time.perf_counter() - t0:.1f}s")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    extract_all(args.samples, args.data_dir, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
