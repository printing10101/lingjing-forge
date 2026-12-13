"""全流程血缘质量码（W2）：贯穿 图纸 → 工艺 → NC 代码 → 仿真校验 → DNC 下发.

职责：
    1. 为每次制造任务生成全局唯一的 ``provenance_id``（``prov_<YYYYMMDD>_<12hex>``）；
    2. 按控制器方言规则格式化/提取 NC 文件头血缘注释（不引入嵌套括号等合规缺陷）；
    3. 提供轻量线程安全的 JSONL 血缘存储（``ProvenanceStore``），支持按 ``provenance_id``
       回溯完整加工链路。
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROVENANCE_TAG = "PROVENANCE"
_PROVENANCE_ID_RE = re.compile(r"\bPROVENANCE:\s*(prov_[A-Za-z0-9_]+)", re.IGNORECASE)
_SEMICOLON_CONTROLLERS = ("siemens", "heidenhain", "xmachine")


def compute_sha256(content: str | bytes) -> str:
    """计算文本或字节流的 SHA-256 十六进制指纹。"""
    raw = content.encode("utf-8") if isinstance(content, str) else content
    return hashlib.sha256(raw).hexdigest()


def make_provenance_id(seed: str | None = None) -> str:
    """生成全流程血缘质量码（提供 seed 时确定性生成，否则基于 UUID4）。"""
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    if seed:
        suffix = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
    else:
        suffix = uuid.uuid4().hex[:12]
    return f"prov_{day}_{suffix}"


def format_provenance_header_comment(
    provenance_id: str,
    controller_type: str = "fanuc_0i",
    *,
    material: str = "",
    strategy: str = "",
) -> str:
    """按目标控制器方言格式生成安全的血缘注释行（禁止嵌套括号）。"""
    safe_pid = re.sub(r"[()\r\n;]", "", provenance_id).strip()
    parts = [f"{PROVENANCE_TAG}: {safe_pid}"]
    if controller_type:
        safe_ctrl = re.sub(r"[()\r\n;]", "", controller_type).strip()
        parts.append(f"CTRL={safe_ctrl}")
    if material:
        safe_mat = re.sub(r"[()\r\n;]", "", material).strip()
        parts.append(f"MAT={safe_mat}")
    if strategy:
        safe_strat = re.sub(r"[()\r\n;]", "", strategy).strip()
        parts.append(f"STRAT={safe_strat}")
    payload = " | ".join(parts)

    lower_ctrl = (controller_type or "").lower()
    if any(prefix in lower_ctrl for prefix in _SEMICOLON_CONTROLLERS):
        return f"; {payload}"
    return f"({payload})"


def inject_provenance_header(
    gcode_text: str,
    provenance_id: str,
    controller_type: str = "fanuc_0i",
    *,
    material: str = "",
) -> str:
    """将血缘注释安全注入 NC 程序头部（跳过开头的 % / Oxxxx 行；已存在则幂等跳过）。"""
    if not gcode_text or extract_provenance_id(gcode_text) is not None:
        return gcode_text
    comment = format_provenance_header_comment(
        provenance_id, controller_type, material=material
    )
    lines = gcode_text.splitlines()
    insert_at = 0
    for idx, line in enumerate(lines[:3]):
        stripped = line.strip()
        if stripped == "%" or re.match(r"^O\d+", stripped, re.IGNORECASE):
            insert_at = idx + 1
            continue
        break
    lines.insert(insert_at, comment)
    trailing = "\n" if gcode_text.endswith("\n") else ""
    return "\n".join(lines) + trailing


def extract_provenance_id(gcode_text: str) -> str | None:
    """从 NC 程序文本中提取血缘质量码（未标注返回 None）。"""
    match = _PROVENANCE_ID_RE.search(gcode_text or "")
    return match.group(1) if match else None


@dataclass
class ProvenanceEvent:
    """单阶段血缘追溯事件。"""

    provenance_id: str
    stage: str
    status: str
    artifact_hash: str = ""
    controller_type: str = ""
    timestamp: float = field(default_factory=time.time)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ProvenanceStore:
    """线程安全的 JSONL 全流程血缘存储。"""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self._path

    def record(self, event: ProvenanceEvent) -> None:
        if not event.provenance_id or not event.stage:
            raise ValueError("provenance_id 与 stage 不能为空")
        line = json.dumps(event.to_dict(), ensure_ascii=False, default=str) + "\n"
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as stream:
                stream.write(line)

    def trace(self, provenance_id: str) -> list[dict[str, Any]]:
        """按 provenance_id 回溯全部有序阶段事件。"""
        if not provenance_id or not self._path.exists():
            return []
        events: list[dict[str, Any]] = []
        with self._lock:
            with self._path.open(encoding="utf-8") as stream:
                for line in stream:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        item = json.loads(stripped)
                    except json.JSONDecodeError:
                        continue
                    if item.get("provenance_id") == provenance_id:
                        events.append(item)
        events.sort(key=lambda item: float(item.get("timestamp", 0.0)))
        return events
