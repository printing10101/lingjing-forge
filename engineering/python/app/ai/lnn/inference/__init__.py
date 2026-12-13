"""LNN 推理子包（延迟导出，避免启动阶段急切加载 torch）。"""

from __future__ import annotations

import importlib
from typing import Any

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "LNNPredictor": ("app.ai.lnn.inference.predictor", "LNNPredictor"),
    "PredictionResult": ("app.ai.lnn.inference.predictor_types", "PredictionResult"),
    "LNNModelRegistry": ("app.ai.lnn.inference.registry", "LNNModelRegistry"),
    "ModelInfo": ("app.ai.lnn.inference.registry", "ModelInfo"),
    "ModelRegistry": ("app.ai.lnn.inference.registry", "ModelRegistry"),
    "BatchInferenceEngine": ("app.ai.lnn.inference.batch_inference", "BatchInferenceEngine"),
    "ModelCache": ("app.ai.lnn.inference.model_cache", "ModelCache"),
    # 流式长时序推理（借鉴 lingbot-map GCT 架构思想）
    "StreamingConfig": ("app.ai.lnn.inference.streaming", "StreamingConfig"),
    "KeyframeDecision": ("app.ai.lnn.inference.streaming", "KeyframeDecision"),
    "HiddenStatePage": ("app.ai.lnn.inference.streaming", "HiddenStatePage"),
    "PagedHiddenStateCache": ("app.ai.lnn.inference.streaming", "PagedHiddenStateCache"),
    "KeyframeSelector": ("app.ai.lnn.inference.streaming", "KeyframeSelector"),
    "AnchorContext": ("app.ai.lnn.inference.streaming", "AnchorContext"),
    "TrajectoryMemory": ("app.ai.lnn.inference.streaming", "TrajectoryMemory"),
    "StreamingPredictor": ("app.ai.lnn.inference.streaming", "StreamingPredictor"),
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

