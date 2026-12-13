"""无编码器-无测力计切削力场与逐齿跳动诊断 MCP 工具组.

把科研侧 ``app/services/force_field_diagnosis.py`` 的核心能力（4x+1x 消歧
逐齿跳动过载诊断、免锤击连续运行 FRF 跨转速迁移）暴露给 Nexent 与桌面智能体。

开关：``LINGJING_MCP_FORCE_FIELD_TOOLS=0`` 可关闭本组工具。
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Any

def _format_success(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


def _format_error(message: str, detail: Any = None) -> str:
    payload: dict[str, Any] = {"error": True, "message": message}
    if detail is not None:
        payload["detail"] = detail
    return json.dumps(payload, indent=2, ensure_ascii=False)

logger = logging.getLogger("lingjing-mcp")
_REPO_ROOT = Path(__file__).resolve().parents[1]
_APP_ROOT = _REPO_ROOT / "engineering" / "python"
_MAX_PAYLOAD_BYTES = 512 * 1024


def _ensure_app_importable() -> None:
    target = str(_APP_ROOT)
    if target not in sys.path:
        sys.path.insert(0, target)


def _check_payload_size(obj: Any, name: str) -> None:
    encoded = json.dumps(obj, allow_nan=False).encode("utf-8")
    if len(encoded) > _MAX_PAYLOAD_BYTES:
        raise ValueError(f"{name} 超过 {_MAX_PAYLOAD_BYTES // 1024}KB 限制")


def handle_diagnose_runout(
    vibration_3ch: list,
    n_teeth: int = 4,
    imbalance_warn_threshold: float = 0.12,
    imbalance_critical_threshold: float = 0.20,
    peak_force_limit_n: float | None = None,
) -> str:
    """运行无编码器 4x+1x 消歧逐齿跳动过载诊断（只读分析）。"""
    try:
        if not isinstance(vibration_3ch, list) or not vibration_3ch:
            raise ValueError("vibration_3ch 必须是非空数组（形状 (3, N_angles) 或 (N_cycles, 3, N_angles)）")
        _check_payload_size(vibration_3ch, "vibration_3ch")
        _ensure_app_importable()
        from app.services.force_field_diagnosis import diagnose_runout_from_vibration

        result = diagnose_runout_from_vibration(
            vibration_3ch,
            n_teeth=n_teeth,
            imbalance_warn_threshold=imbalance_warn_threshold,
            imbalance_critical_threshold=imbalance_critical_threshold,
            peak_force_limit_n=peak_force_limit_n,
        )
        return _format_success(result)
    except Exception as exc:  # noqa: BLE001
        logger.warning("force_field_diagnose_runout 失败: %s", exc)
        return _format_error(str(exc))


def handle_transfer_frf(
    vib_train: list,
    force_train: list,
    source_rpm: float,
    target_rpm: float,
    bandwidth_hz: float = 250.0,
    vib_test: list | None = None,
    dc_norms_hat: list[float] | None = None,
    ac_rms_hat: list[float] | None = None,
    n_teeth: int = 4,
) -> str:
    """运行免锤击连续运行 FRF 跨转速迁移分析（只读分析）。"""
    try:
        if not isinstance(vib_train, list) or not isinstance(force_train, list):
            raise ValueError("vib_train 与 force_train 必须是嵌套列表")
        _check_payload_size(
            {"vib_train": vib_train, "force_train": force_train, "vib_test": vib_test},
            "transfer_frf_payload",
        )
        _ensure_app_importable()
        from app.services.force_field_diagnosis import diagnose_cross_speed_transfer

        result = diagnose_cross_speed_transfer(
            vib_train,
            force_train,
            source_rpm=source_rpm,
            target_rpm=target_rpm,
            bandwidth_hz=bandwidth_hz,
            vib_test=vib_test,
            dc_norms_hat=dc_norms_hat,
            ac_rms_hat=ac_rms_hat,
            n_teeth=n_teeth,
        )
        return _format_success(result)
    except Exception as exc:  # noqa: BLE001
        logger.warning("force_field_transfer_frf 失败: %s", exc)
        return _format_error(str(exc))


def register_force_field_tools(server) -> None:
    """在 FastMCP server 上注册力场诊断与跨转速 FRF 迁移工具（均为 R 只读分析）。"""

    @server.tool(
        name="force_field_diagnose_runout",
        description="无编码器 4x+1x 消歧逐齿跳动过载诊断（R，只读分析）：输入三向单转振动波形，返回各齿峰值、载荷不均度、风险等级与降载建议；仅输出参考建议，不修改机床参数或下发 NC",
    )
    async def force_field_diagnose_runout(
        vibration_3ch: list,
        n_teeth: int = 4,
        imbalance_warn_threshold: float = 0.12,
        imbalance_critical_threshold: float = 0.20,
        peak_force_limit_n: float | None = None,
    ) -> list[dict]:
        return [
            {
                "type": "text",
                "text": handle_diagnose_runout(
                    vibration_3ch=vibration_3ch,
                    n_teeth=n_teeth,
                    imbalance_warn_threshold=imbalance_warn_threshold,
                    imbalance_critical_threshold=imbalance_critical_threshold,
                    peak_force_limit_n=peak_force_limit_n,
                ),
            }
        ]

    @server.tool(
        name="force_field_transfer_frf",
        description="免锤击连续物理频率 FRF 跨转速迁移（R，只读分析）：从源转速振动-力训练周期推导任意目标转速 MIMO 传递矩阵，并可选重构目标转速逐齿载荷分布；仅输出分析参考",
    )
    async def force_field_transfer_frf(
        vib_train: list,
        force_train: list,
        source_rpm: float,
        target_rpm: float,
        bandwidth_hz: float = 250.0,
        vib_test: list | None = None,
        dc_norms_hat: list[float] | None = None,
        ac_rms_hat: list[float] | None = None,
        n_teeth: int = 4,
    ) -> list[dict]:
        return [
            {
                "type": "text",
                "text": handle_transfer_frf(
                    vib_train=vib_train,
                    force_train=force_train,
                    source_rpm=source_rpm,
                    target_rpm=target_rpm,
                    bandwidth_hz=bandwidth_hz,
                    vib_test=vib_test,
                    dc_norms_hat=dc_norms_hat,
                    ac_rms_hat=ac_rms_hat,
                    n_teeth=n_teeth,
                ),
            }
        ]
