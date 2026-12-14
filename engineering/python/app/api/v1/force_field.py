"""无编码器-无测力计切削力场重构与逐齿跳动过载诊断 REST API。"""

from __future__ import annotations

import logging
import math
from typing import Any

import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth.permissions import require_permission
from app.services.force_field_diagnosis import (
    diagnose_cross_speed_transfer,
    diagnose_runout_from_vibration,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/force-field", tags=["Force Field & Runout Diagnosis"])


def _demo_cycles(
    *,
    n_angles: int = 64,
    n_samples: int = 3,
    runout_overload: float = 0.45,
    rpm_scale: float = 1.0,
) -> tuple[np.ndarray, np.ndarray]:
    """生成确定性的 4 齿铣削三向振动（及用于 FRF 迁移演示的参考力）信号。"""
    theta = np.linspace(0.0, 2.0 * math.pi, n_angles, endpoint=False)
    # 4 齿切入主峰 + 1x/2x 偏心跳动调制 + 物理谐波相位
    overload = max(0.0, min(1.5, float(runout_overload)))
    phase_offset = 0.35
    base_tooth = np.maximum(0.0, np.cos(4.0 * (theta - phase_offset)))
    tooth_env = 1.0 + overload * np.cos(theta - phase_offset - 0.15)
    vib_samples = np.empty((n_samples, 3, n_angles), dtype=np.float64)
    force_samples = np.empty((n_samples, 3, n_angles), dtype=np.float64)
    for i in range(n_samples):
        gain = (1.0 + 0.04 * i) * rpm_scale
        vx = gain * base_tooth * tooth_env * 2.4 + 0.18 * np.sin(2.0 * theta + 0.1 * i)
        vy = gain * base_tooth * tooth_env * 1.9 + 0.15 * np.cos(2.0 * theta - 0.1 * i)
        vz = gain * base_tooth * tooth_env * 0.9 + 0.08 * np.sin(8.0 * theta)
        vib_samples[i, 0] = vx
        vib_samples[i, 1] = vy
        vib_samples[i, 2] = vz
        # 标定示例的物理力场（N）：180 N ~ 320 N 量级，包含静态 DC + 逐齿峰谷
        force_samples[i, 0] = 95.0 + 185.0 * (base_tooth * tooth_env) * (1.0 + 0.03 * i)
        force_samples[i, 1] = 75.0 + 140.0 * (base_tooth * tooth_env) * (1.0 + 0.03 * i)
        force_samples[i, 2] = 45.0 + 70.0 * (base_tooth * tooth_env) * (1.0 + 0.03 * i)
    return vib_samples, force_samples


class DiagnoseRunoutRequest(BaseModel):
    vibration_3ch: list[Any] | None = Field(None, description="三向振动周期波形 (3, N) 或 (B, 3, N)")
    n_teeth: int = Field(4, ge=1, le=16, description="铣刀齿数（默认 4 齿）")
    ref_axis: int = Field(0, ge=0, le=2, description="参考对齐轴 0=X,1=Y,2=Z")
    dc_norm_n: float | None = Field(None, description="可选物理静态分力幅值（N）")
    ac_rms_n: float | None = Field(None, description="可选物理动态分力 RMS（N）")
    frf_model: dict[str, Any] | None = Field(None, description="可选 FRF 标定模型")
    sample_demo: bool = Field(False, description="无输入时使用确定性演示信号")
    demo_runout_overload: float = Field(0.45, ge=0.0, le=1.5, description="演示信号逐齿偏心强度")


class TransferFrfRequest(BaseModel):
    vib_train: list[Any] | None = Field(None, description="源转速三向振动 (N, 3, angles)")
    force_train: list[Any] | None = Field(None, description="源转速三向切削力 (N, 3, angles)")
    source_rpm: float = Field(2250.0, gt=0.0, description="源工况主轴转速 RPM")
    vib_test: list[Any] | None = Field(None, description="目标转速三向振动 (M, 3, angles)")
    target_rpm: float = Field(3600.0, gt=0.0, description="目标工况主轴转速 RPM")
    dc_norms_hat: list[float] | None = Field(None, description="可选目标工况静态合力幅值估计（N）")
    ac_rms_hat: list[float] | None = Field(None, description="可选目标工况动态分力 RMS 估计（N）")
    bandwidth_hz: float = Field(250.0, gt=0.0, description="FRF 核回归物理带宽 (Hz)")
    n_teeth: int = Field(4, ge=1, le=16, description="铣刀齿数")
    sample_demo: bool = Field(False, description="使用确定性跨转速演示波形")
    demo_runout_overload: float = Field(0.45, ge=0.0, le=1.5, description="演示信号逐齿偏心强度")


class ForceFieldResponse(BaseModel):
    ok: bool
    data: dict[str, Any]


@router.post(
    "/diagnose-runout",
    response_model=ForceFieldResponse,
    dependencies=[Depends(require_permission("chatter_prediction:read"))],
)
def diagnose_runout_endpoint(req: DiagnoseRunoutRequest) -> dict[str, Any]:
    """无编码器 4x+1x 消歧逐齿跳动过载诊断。"""
    try:
        if req.vibration_3ch is None:
            if not req.sample_demo:
                raise ValueError("vibration_3ch 不能为空（或设置 sample_demo=true 运行标准示例）")
            vib, _ = _demo_cycles(runout_overload=req.demo_runout_overload)
        else:
            vib = np.asarray(req.vibration_3ch, dtype=np.float64)
        result = diagnose_runout_from_vibration(
            vib,
            frf_model=req.frf_model,
            dc_norm_n=req.dc_norm_n,
            ac_rms_n=req.ac_rms_n,
            n_teeth=req.n_teeth,
            ref_axis=req.ref_axis,
        )
        return {"ok": True, "data": result}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("force-field diagnose-runout failed")
        raise HTTPException(status_code=500, detail="力场跳动诊断计算失败") from exc


@router.post(
    "/transfer-frf",
    response_model=ForceFieldResponse,
    dependencies=[Depends(require_permission("chatter_prediction:read"))],
)
def transfer_frf_endpoint(req: TransferFrfRequest) -> dict[str, Any]:
    """免锤击连续物理频率 FRF 跨转速迁移诊断。"""
    try:
        dc_hat: Any = req.dc_norms_hat
        ac_hat: Any = req.ac_rms_hat
        if req.vib_train is None or req.force_train is None:
            if not req.sample_demo:
                raise ValueError("vib_train 与 force_train 不能为空（或开启 sample_demo=true）")
            src_vib, src_force = _demo_cycles(runout_overload=req.demo_runout_overload, rpm_scale=1.0)
            tgt_vib, tgt_force = _demo_cycles(
                runout_overload=min(1.5, req.demo_runout_overload * 1.1),
                rpm_scale=req.target_rpm / max(req.source_rpm, 1.0),
            )
            # 由演示力场直接导出目标转速标量静态合力/动态 RMS，演示完整物理单位迁移
            dc_vec = np.mean(tgt_force, axis=-1)
            dc_hat = np.linalg.norm(dc_vec, axis=-1).tolist()
            ac_vec = tgt_force - dc_vec[:, :, None]
            ac_hat = np.sqrt(np.mean(ac_vec**2, axis=(-2, -1))).tolist()
        else:
            src_vib = np.asarray(req.vib_train, dtype=np.float64)
            src_force = np.asarray(req.force_train, dtype=np.float64)
            tgt_vib = np.asarray(req.vib_test, dtype=np.float64) if req.vib_test is not None else None
        result = diagnose_cross_speed_transfer(
            src_vib,
            src_force,
            source_rpm=req.source_rpm,
            target_rpm=req.target_rpm,
            bandwidth_hz=req.bandwidth_hz,
            vib_test=tgt_vib,
            dc_norms_hat=dc_hat,
            ac_rms_hat=ac_hat,
            n_teeth=req.n_teeth,
        )
        return {"ok": True, "data": result}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("force-field transfer-frf failed")
        raise HTTPException(status_code=500, detail="FRF 跨转速迁移计算失败") from exc
