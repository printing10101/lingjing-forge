"""切削力 PINN 仿真模块。

提供基于物理约束神经网络 (PINN) 的切削力预测能力，
结合 Kienzle 解析公式与残差学习网络。

torch 为软依赖：桌面 MVP 打包时排除 torch，此时仅 Kienzle 解析公式可用，
PINN 模型与基于 torch 的预测接口不可用。

子模块:
    - kienzle: Kienzle 切削力解析计算（无 torch 依赖）
    - pinn: PINN 模型架构与损失函数（依赖 torch）
    - trainer: 模型训练逻辑（依赖 torch）
    - predictor: 推理接口（依赖 torch）
"""

from __future__ import annotations

from typing import Any

from app.simulation.cutting_force.kienzle import (
    KienzleParams,
    compute_cutting_force_fz,
    compute_cutting_forces,
    compute_specific_cutting_force,
    get_kienzle_coefficients,
    DEFAULT_MATERIAL_COEFFICIENTS,
)
from app.simulation.cutting_force.adaptive_milling import (
    AdaptiveMillingParams,
    AdaptiveMillingResult,
    AdaptiveMillingSolver,
    SegmentSolution,
    DEFAULT_TARGET_FORCE_N,
    DEFAULT_MAX_AXIAL_DEPTH_MM,
    DEFAULT_MIN_AXIAL_DEPTH_MM,
    DEFAULT_MAX_FZ_MM,
    DEFAULT_MIN_FZ_MM,
    DEFAULT_MAX_FEED_MM_PER_MIN,
)

import importlib.util as _importlib_util

# pinn / predictor / trainer 依赖 torch，桌面 MVP 排除 torch 时软降级。
# 使用 find_spec 轻量探测 torch，避免模块导入阶段急切加载 torch (~4s 冷启动开销)，
# 真实调用 predict_cutting_force / CuttingForcePINN 时再按需导入。
_HAS_TORCH: bool = _importlib_util.find_spec("torch") is not None

_LAZY_SUBMODULES: dict[str, tuple[str, str]] = {
    "CuttingForcePINN": ("app.simulation.cutting_force.pinn", "CuttingForcePINN"),
    "PINNLoss": ("app.simulation.cutting_force.pinn", "PINNLoss"),
    "ResidualBlock": ("app.simulation.cutting_force.pinn", "ResidualBlock"),
    "predict_cutting_force": ("app.simulation.cutting_force.predictor", "predict_cutting_force"),
    "predict_cutting_force_batch": ("app.simulation.cutting_force.predictor", "predict_cutting_force_batch"),
}


def __getattr__(name: str) -> Any:
    if name in _LAZY_SUBMODULES:
        mod_path, attr = _LAZY_SUBMODULES[name]
        if not _HAS_TORCH:
            return None
        try:
            import importlib

            mod = importlib.import_module(mod_path)
            val = getattr(mod, attr)
            globals()[name] = val
            return val
        except ImportError:
            globals()[name] = None
            return None
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "KienzleParams",
    "compute_cutting_force_fz",
    "compute_cutting_forces",
    "compute_specific_cutting_force",
    "get_kienzle_coefficients",
    "DEFAULT_MATERIAL_COEFFICIENTS",
    "CuttingForcePINN",
    "PINNLoss",
    "ResidualBlock",
    "predict_cutting_force",
    "predict_cutting_force_batch",
    "_HAS_TORCH",
    # Adaptive Milling
    "AdaptiveMillingParams",
    "AdaptiveMillingResult",
    "AdaptiveMillingSolver",
    "SegmentSolution",
    "DEFAULT_TARGET_FORCE_N",
    "DEFAULT_MAX_AXIAL_DEPTH_MM",
    "DEFAULT_MIN_AXIAL_DEPTH_MM",
    "DEFAULT_MAX_FZ_MM",
    "DEFAULT_MIN_FZ_MM",
    "DEFAULT_MAX_FEED_MM_PER_MIN",
]
