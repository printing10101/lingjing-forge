"""NC代码刀具路径仿真与碰撞检测系统。

提供G代码解析、3D可视化、碰撞检测、体素切削仿真和仿真报告生成功能。
使用延迟导出，避免导入任意子模块（如 toolpath_parser）时急切加载 matplotlib/numba。
"""

from __future__ import annotations

import importlib
from typing import Any

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "StockModel": ("app.simulation.stock_model", "StockModel"),
    "CylindricalStock": ("app.simulation.stock_model", "CylindricalStock"),
    "StockBoundingBox": ("app.simulation.stock_model", "StockBoundingBox"),
    "ToolpathParser": ("app.simulation.toolpath_parser", "ToolpathParser"),
    "ToolpathSegment": ("app.simulation.toolpath_parser", "ToolpathSegment"),
    "CollisionDetector": ("app.simulation.collision_detector", "CollisionDetector"),
    "CollisionEvent": ("app.simulation.collision_detector", "CollisionEvent"),
    "CollisionReport": ("app.simulation.collision_detector", "CollisionReport"),
    "ToolpathVisualizer": ("app.simulation.toolpath_visualizer", "ToolpathVisualizer"),
    "SimulationReport": ("app.simulation.simulation_report", "SimulationReport"),
    "generate_summary_text": ("app.simulation.simulation_report", "generate_summary_text"),
    "VoxelCutter": ("app.simulation.voxel_cutter", "VoxelCutter"),
    "VoxelSimulationResult": ("app.simulation.voxel_cutter", "VoxelSimulationResult"),
    "ToolModel": ("app.simulation.voxel_cutter", "ToolModel"),
    "CollisionInfo": ("app.simulation.voxel_cutter", "CollisionInfo"),
}

__all__ = list(_LAZY_EXPORTS)


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_path, attr = target
    val = getattr(importlib.import_module(mod_path), attr)
    globals()[name] = val
    return val
