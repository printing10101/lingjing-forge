"""领域服务层：CRUD 业务逻辑，位于 API 层和数据访问层之间。

服务执行数据库操作并返回纯数据结构（dict/list），不返回 HTTP 响应对象。

迁移自 ``app.service/``（单数），统一纳入 ``app.services.domain/``。
原 ``app.service.xxx`` 导入路径通过 ``app.service.__init__.py`` 的兼容 shim 保持可用。
"""

from __future__ import annotations

import importlib
from typing import Any

_LAZY_DOMAIN_SERVICES = frozenset(
    {
        "materials_service",
        "equipment_service",
        "process_routes_service",
        "tools_service",
        "quality_service",
        "documents_service",
        "production_service",
    }
)


def __getattr__(name: str) -> Any:
    if name in _LAZY_DOMAIN_SERVICES:
        mod = importlib.import_module(f"app.services.domain.{name}")
        globals()[name] = mod
        return mod
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
