"""提示词策略指令解析器（Prompt Policy Bridge）。

将 PromptRegistry 中版本化的提示词文本与确定性数控安全/降参恢复策略桥接起来，
使提示词版本演进（v1 -> v2 -> ...）在灰度重放与回归门控中具备可观测、
可复现的因果物理效果，而非仅停留于文本元数据变化。

支持的声明格式（可在提示词末尾或注释段附加，大小写不敏感）::

    [POLICY: stepdown_recovery=true; stepdown_margin=0.90; max_recovery_layers=6]
"""

from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass
from typing import Any

logger = logging.getLogger(__name__)

__all__ = [
    "RepairPolicy",
    "parse_repair_policy",
    "resolve_active_repair_policy",
]

_POLICY_BLOCK_RE = re.compile(r"\[POLICY\s*:\s*([^\]]+)\]", re.IGNORECASE)
_KV_RE = re.compile(r"([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*([^\s;,\]]+)")


@dataclass(frozen=True)
class RepairPolicy:
    """从当前激活提示词解析出的数控恢复与安全策略参数。"""

    prompt_id: str = "orchestrator.gcode_repair.system"
    prompt_version: int = 1
    stepdown_recovery: bool = True
    stepdown_margin: float = 0.95
    max_recovery_layers: int = 6
    strict_m30_guard: bool = True
    source: str = "default"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _parse_bool(raw: str, default: bool) -> bool:
    val = raw.strip().lower()
    if val in {"1", "true", "yes", "on"}:
        return True
    if val in {"0", "false", "no", "off"}:
        return False
    return default


def parse_repair_policy(
    template: str,
    *,
    prompt_id: str = "orchestrator.gcode_repair.system",
    prompt_version: int = 1,
) -> RepairPolicy:
    """从提示词文本解析策略参数；未声明或非法字段安全回退默认值。"""
    stepdown_recovery = True
    stepdown_margin = 0.95
    max_recovery_layers = 6
    strict_m30_guard = True
    source = "default"

    matches = _POLICY_BLOCK_RE.findall(template or "")
    if matches:
        source = "prompt_policy_block"
        for block in matches:
            for key, val in _KV_RE.findall(block):
                k = key.strip().lower()
                if k == "stepdown_recovery":
                    stepdown_recovery = _parse_bool(val, stepdown_recovery)
                elif k == "stepdown_margin":
                    try:
                        parsed = float(val)
                        # 安全钳制：恢复余量必须处于 (0.50, 0.98] 以内
                        if 0.50 <= parsed <= 0.98:
                            stepdown_margin = round(parsed, 4)
                    except ValueError:
                        pass
                elif k == "max_recovery_layers":
                    try:
                        parsed_layers = int(val)
                        if 1 <= parsed_layers <= 10:
                            max_recovery_layers = parsed_layers
                    except ValueError:
                        pass
                elif k == "strict_m30_guard":
                    strict_m30_guard = _parse_bool(val, strict_m30_guard)

    return RepairPolicy(
        prompt_id=prompt_id,
        prompt_version=prompt_version,
        stepdown_recovery=stepdown_recovery,
        stepdown_margin=stepdown_margin,
        max_recovery_layers=max_recovery_layers,
        strict_m30_guard=strict_m30_guard,
        source=source,
    )


def resolve_active_repair_policy(
    prompt_id: str = "orchestrator.gcode_repair.system",
) -> RepairPolicy:
    """从全局 PromptRegistry 读取当前最新版本并解析策略；失败时安全返回默认策略。"""
    try:
        from app.ai.prompts import get_prompt_registry

        tpl = get_prompt_registry().get(prompt_id)
        return parse_repair_policy(
            tpl.template,
            prompt_id=tpl.prompt_id,
            prompt_version=tpl.version,
        )
    except Exception as exc:  # noqa: BLE001 - 策略读取不可阻塞主流程
        logger.debug("读取激活提示词策略失败，回退默认策略: %s", exc)
        return RepairPolicy(prompt_id=prompt_id, prompt_version=1, source="fallback_default")
