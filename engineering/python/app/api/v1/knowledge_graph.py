"""知识图谱查询 REST API。

前缀：``/api/v1/knowledge-graph``

端点：
    - GET  /stats                       图规模统计
    - GET  /nodes/{node_id}             按 ID 取节点
    - GET  /nodes                       列出/搜索节点
    - GET  /edges                       列出/过滤关系
    - GET  /neighbors/{node_id}         N 跳邻居
    - POST /query                       统一查询入口
    - GET  /tools-for-material          业务快捷查询
    - GET  /materials-for-tool          业务快捷查询
    - GET  /process-chain/{feature_id}  业务快捷查询

设计要点：
    - **进程内单例 GraphStore**：避免每个请求都新建实例、重新加载数据库。
    - **懒加载 + 后台预热**：
        * 第一次访问时立即返回（空图也合法，stats 返回 0）。
        * 后台线程异步调用 ``load_from_repository()``，完成后自动替换图。
        * 这保证任何 API 请求都不会被数据库 I/O 阻塞。
    - **线程安全**：用 ``threading.Lock`` 保护单例创建与替换。
    - **统一异常包装**：所有端点用 try-except 把内部异常转为 503，
      避免堆栈信息泄露，与项目其他 API 风格一致。
"""

from datetime import date
import importlib.util
import logging
import os
from pathlib import Path
import re
import threading
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth.dependencies import get_current_user
from app.auth.permissions import require_permission
from app.knowledge_graph.graph_store import GraphStore
from app.knowledge_graph.query_api import KnowledgeGraphQueryAPI

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/knowledge-graph", tags=["knowledge-graph"])


# 进程内单例（懒加载 + 后台预热）


_query_api_singleton: KnowledgeGraphQueryAPI | None = None
_query_api_lock = threading.Lock()
_warmup_started = False
_warmup_lock = threading.Lock()


def _build_query_api() -> KnowledgeGraphQueryAPI:
    """构造一个 ``auto_load=False`` 的查询门面（绝不阻塞）。"""
    store = GraphStore(auto_load=False)
    return KnowledgeGraphQueryAPI(store)


def _warmup_graph_async() -> None:
    """后台线程：从持久化层加载已有节点/边，替换到单例中。

    关键不变量：即使预热失败或阻塞，请求路径也不会被影响——
    始终有 ``auto_load=False`` 的内存图可用，只是数据可能暂时为空。

    失败后会重置 ``_warmup_started``，下次请求可再次尝试预热，
    避免一次性失败导致图谱永久为空。
    """

    def _runner() -> None:
        global _warmup_started
        try:
            from app.knowledge_graph.repository import (
                get_sync_sessionmaker,
            )
            from app.knowledge_graph.persistence import GraphPersistence

            if get_sync_sessionmaker() is None:
                logger.info("KG warmup: no DB configured, skip")
                # 无 DB 也算正常完成，不需要重置标志
                return
            new_store = GraphStore(auto_load=False)
            persistence = GraphPersistence()
            persistence.load_from_repository(new_store, replace=False)
            # 替换单例：线程安全
            global _query_api_singleton
            with _query_api_lock:
                _query_api_singleton = KnowledgeGraphQueryAPI(new_store)
            n_nodes = new_store.graph().number_of_nodes()
            n_edges = new_store.graph().number_of_edges()
            logger.info("KG warmup done: nodes=%d edges=%d", n_nodes, n_edges)
        except (
            ImportError,
            OSError,
            RuntimeError,
            ValueError,
            AttributeError,
        ) as exc:  # pragma: no cover - 后台线程兜底
            logger.warning("KG warmup failed (non-fatal): %s", exc, exc_info=True)
            # 失败时重置标志，允许下次请求再次尝试预热
            with _warmup_lock:
                _warmup_started = False

    global _warmup_started
    with _warmup_lock:
        if _warmup_started:
            return
        _warmup_started = True
    t = threading.Thread(target=_runner, name="kg-warmup", daemon=True)
    t.start()


def _get_query_api() -> KnowledgeGraphQueryAPI:
    """延迟实例化，每次请求拿新门面（GraphStore 是单例进程内）。

    第一次访问会立即创建一个空图（不阻塞），并触发后台预热线程
    从数据库加载真实数据；后续请求直接复用已预热的单例。

    使用双检锁模式：先无锁读，命中则直接返回；未命中再加锁二次检查，
    避免每次请求都争抢锁。预热完成后单例会被替换，无锁读也能拿到最新值。
    """
    global _query_api_singleton
    # 第一次无锁读（命中即返回，性能优先）
    if _query_api_singleton is not None:
        return _query_api_singleton
    # 未命中，加锁二次检查
    with _query_api_lock:
        if _query_api_singleton is None:
            _query_api_singleton = _build_query_api()
            _warmup_graph_async()
        return _query_api_singleton


# Pydantic 请求模型


class GraphQueryRequest(BaseModel):
    """``POST /query`` 请求体模型。

    用 Pydantic 验证替代原始 dict，避免 ``**params`` 解包触发 TypeError。
    """

    query_type: str = Field(..., description="查询类型，如 search_nodes")
    params: dict[str, Any] = Field(default_factory=dict, description="查询参数键值对")


# P2-批次2 修复：query_type 白名单 + params 键名格式校验。
# query_api.query() 内部通过 getattr(self, method_name) 分发，method_name 由
# 固定 dict 映射决定，但 query_type 本身若不在白名单内会返回 count=0 的误导性
# 响应。这里在入口层提前拒绝，返回 400 明确告知合法值。
# params 键名限制为合法 Python 标识符（字母/数字/下划线，不以数字开头），
# 防止注入特殊字符键名绕过下游方法签名校验。
_VALID_QUERY_TYPES: frozenset[str] = frozenset(
    {
        "node",
        "nodes_by_type",
        "search_nodes",
        "edges",
        "neighbors",
        "tools_for_material",
        "materials_for_tool",
        "process_chain",
        "stats",
    }
)
_PARAM_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


# 端点


@router.get("/stats", dependencies=[Depends(require_permission("kg:read"))])
def get_stats() -> dict[str, Any]:
    """图规模统计。"""
    try:
        return _get_query_api().stats()
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, AttributeError) as exc:
        logger.exception("KG /stats failed")
        raise HTTPException(
            status_code=503,
            detail="knowledge graph temporarily unavailable",
        ) from exc


@router.get("/nodes/{node_id}", dependencies=[Depends(require_permission("kg:read"))])
def get_node(node_id: str) -> dict[str, Any]:
    """按 ID 取节点。"""
    try:
        node = _get_query_api().node(node_id)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, AttributeError) as exc:
        logger.exception("KG /nodes/{node_id} failed: %s", node_id)
        raise HTTPException(
            status_code=503,
            detail="knowledge graph temporarily unavailable",
        ) from exc
    if node is None:
        logger.info("node not found: %s", node_id)
        raise HTTPException(status_code=404, detail="Node not found")
    return node


@router.get("/nodes", dependencies=[Depends(require_permission("kg:read"))])
def list_nodes(
    type: str | None = Query(None, description="节点类型，如 material / tool"),
    pattern: str | None = Query(None, description="ID 通配符（%/_)"),
    limit: int = Query(200, ge=1, le=2000),
) -> dict[str, Any]:
    """列出/搜索节点。"""
    try:
        api = _get_query_api()
        if pattern is not None:
            nodes = api.search_nodes(id_pattern=pattern, node_type=type, limit=limit)
        else:
            nodes = api.nodes_by_type(type or "", limit=limit)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, AttributeError) as exc:
        logger.exception("KG /nodes failed")
        raise HTTPException(
            status_code=503,
            detail="knowledge graph temporarily unavailable",
        ) from exc
    return {"count": len(nodes), "nodes": nodes}


@router.get("/edges", dependencies=[Depends(require_permission("kg:read"))])
def list_edges(
    edge_type: str | None = Query(None, description="关系类型，如 SUITABLE_FOR"),
    source_id: str | None = Query(None, description="源节点 ID"),
    target_id: str | None = Query(None, description="目标节点 ID"),
    min_confidence: float = Query(0.0, ge=0.0, le=1.0),
    max_confidence: float = Query(1.0, ge=0.0, le=1.0),
    limit: int = Query(200, ge=1, le=5000),
) -> dict[str, Any]:
    """列出/过滤关系。"""
    try:
        edges = _get_query_api().edges(
            edge_type=edge_type,
            source_id=source_id,
            target_id=target_id,
            min_confidence=min_confidence,
            max_confidence=max_confidence,
            limit=limit,
        )
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, AttributeError) as exc:
        logger.exception("KG /edges failed")
        raise HTTPException(
            status_code=503,
            detail="knowledge graph temporarily unavailable",
        ) from exc
    return {"count": len(edges), "edges": edges}


@router.get("/neighbors/{node_id}", dependencies=[Depends(require_permission("kg:read"))])
def get_neighbors(
    node_id: str,
    max_hops: int = Query(1, ge=1, le=5),
    limit: int = Query(200, ge=1, le=2000),
) -> dict[str, Any]:
    """N 跳邻居。"""
    try:
        api = _get_query_api()
        if not api.node(node_id):
            logger.info("node not found: %s", node_id)
            raise HTTPException(status_code=404, detail="Node not found")
        neighbors = api.neighbors(node_id, max_hops=max_hops, limit=limit)
    except HTTPException:
        raise
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, AttributeError) as exc:
        logger.exception("KG /neighbors/{node_id} failed: %s", node_id)
        raise HTTPException(
            status_code=503,
            detail="knowledge graph temporarily unavailable",
        ) from exc
    return {"count": len(neighbors), "neighbors": neighbors}


@router.post("/query", dependencies=[Depends(require_permission("kg:read"))])
def post_query(payload: GraphQueryRequest) -> dict[str, Any]:
    """统一查询入口。

    Body::

        {
          "query_type": "search_nodes",
          "params": {"id_pattern": "tool-%", "node_type": "tool"}
        }
    """
    qt = payload.query_type
    if not qt:
        raise HTTPException(status_code=400, detail="query_type is required")
    # P2-批次2 修复：query_type 白名单校验，拒绝未知值。
    if qt not in _VALID_QUERY_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid query_type. Must be one of: {sorted(_VALID_QUERY_TYPES)}",
        )
    params = payload.params or {}
    # P2-批次2 修复：params 键名格式校验，防止注入特殊字符键名。
    for key in params.keys():
        if not isinstance(key, str) or not _PARAM_KEY_RE.match(key):
            raise HTTPException(
                status_code=400,
                detail="Invalid param key: must be a valid Python identifier",
            )
    try:
        return _get_query_api().query(qt, **params)
    except TypeError as exc:
        # 参数不匹配：返回 400 而非 500
        # 修复：避免向客户端回显内部异常详情（query_type / 原始异常），改为通用提示，完整异常仅记日志
        logger.exception("KG /query invalid params: query_type=%s", qt)
        raise HTTPException(
            status_code=400,
            detail="查询参数无效",
        ) from exc
    except (ValueError, KeyError, OSError, RuntimeError, AttributeError) as exc:
        logger.exception("KG /query failed: %s", qt)
        raise HTTPException(
            status_code=503,
            detail="knowledge graph temporarily unavailable",
        ) from exc


@router.get("/tools-for-material", dependencies=[Depends(require_permission("kg:read"))])
def get_tools_for_material(
    material_id: str = Query(..., description="材料节点 ID"),
    min_confidence: float = Query(0.0, ge=0.0, le=1.0),
    limit: int = Query(50, ge=1, le=100),
) -> dict[str, Any]:
    """某材料适配的所有刀具。"""
    try:
        items = _get_query_api().tools_for_material(material_id, min_confidence=min_confidence, limit=limit)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, AttributeError) as exc:
        logger.exception("KG /tools-for-material failed: %s", material_id)
        raise HTTPException(
            status_code=503,
            detail="knowledge graph temporarily unavailable",
        ) from exc
    return {"count": len(items), "items": items}


@router.get("/materials-for-tool", dependencies=[Depends(require_permission("kg:read"))])
def get_materials_for_tool(
    tool_id: str = Query(..., description="刀具节点 ID"),
    min_confidence: float = Query(0.0, ge=0.0, le=1.0),
    limit: int = Query(50, ge=1, le=100),
) -> dict[str, Any]:
    """某刀具能加工的所有材料。"""
    try:
        items = _get_query_api().materials_for_tool(tool_id, min_confidence=min_confidence, limit=limit)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, AttributeError) as exc:
        logger.exception("KG /materials-for-tool failed: %s", tool_id)
        raise HTTPException(
            status_code=503,
            detail="knowledge graph temporarily unavailable",
        ) from exc
    return {"count": len(items), "items": items}


@router.get("/process-chain/{feature_id}", dependencies=[Depends(require_permission("kg:read"))])
def get_process_chain(
    feature_id: str,
    max_hops: int = Query(3, ge=1, le=5),
) -> dict[str, Any]:
    """某 feature 的工艺链。"""
    try:
        api = _get_query_api()
        if not api.node(feature_id):
            logger.info("node not found: %s", feature_id)
            raise HTTPException(status_code=404, detail="Node not found")
        chain = api.process_chain(feature_id, max_hops=max_hops)
    except HTTPException:
        raise
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, AttributeError) as exc:
        logger.exception("KG /process-chain/{feature_id} failed: %s", feature_id)
        raise HTTPException(
            status_code=503,
            detail="knowledge graph temporarily unavailable",
        ) from exc
    return {"count": len(chain), "chain": chain}


# ----------------------------------------------------------------------
# 动态本体扩展治理 & 日期感知国标对齐审计（赛题3核心治理界面入口）
# ----------------------------------------------------------------------


def _repo_root() -> Path:
    here = Path(__file__).resolve()
    return next((p for p in here.parents if (p / "competition").is_dir()), here.parents[5])


def _ontology_db_path() -> Path:
    override = os.environ.get("LINGJING_ONTOLOGY_DB", "").strip()
    return Path(override) if override else _repo_root() / "data" / "ontology" / "ontology.sqlite"


def _ontology_registry():
    from app.knowledge_graph.ontology_proposal import OntologyRegistry

    return OntologyRegistry.fixed_default(db_path=_ontology_db_path())


def _require_ontology_reviewer(user: dict = Depends(get_current_user)) -> str:
    username = user.get("username")
    if (
        not username
        or username == "_anonymous_"
        or user.get("is_guest")
        or user.get("role") not in {"admin", "engineer"}
    ):
        raise HTTPException(status_code=403, detail="本体审批需要已登录的工程师或管理员身份")
    return str(username)


class OntologyScanRequest(BaseModel):
    candidate: dict[str, Any] = Field(
        ..., description="知识候选结构（支持 entity_types/relation_types/parameters/conditions）"
    )
    source_id: str = Field(..., min_length=1, description="候选来源标识")
    doc_sha256: str = Field("", description="来源文档 SHA-256 校验值")


class OntologyRejectRequest(BaseModel):
    reason: str = Field("", max_length=500, description="拒绝原因（例如：与现有标准键重复）")


class OntologyRegistryResponse(BaseModel):
    ok: bool
    fixed: dict[str, list[str]]
    approved: dict[str, list[str]]
    active: dict[str, list[str]]


class ProposalListResponse(BaseModel):
    ok: bool
    counts: dict[str, int]
    proposals: list[dict[str, Any]]


class ProposalScanResponse(BaseModel):
    ok: bool
    detected: int
    proposals: list[dict[str, Any]]


class ProposalDecisionResponse(BaseModel):
    ok: bool
    changed: bool
    proposal: dict[str, Any]


class StandardsAuditResponse(BaseModel):
    ok: bool
    as_of: str
    verified_at: str | None
    verification_source: Any
    counts: dict[str, int]
    results: list[dict[str, Any]]


@router.get(
    "/ontology/registry", response_model=OntologyRegistryResponse, dependencies=[Depends(require_permission("kg:read"))]
)
def get_ontology_registry() -> dict[str, Any]:
    """返回当前生效的制造本体词典（固定核心 + 人工批准扩展）。"""
    from app.knowledge_graph.ontology_proposal import (
        FIXED_ENTITY_TYPES,
        FIXED_PROPERTY_KEYS,
        FIXED_RELATION_TYPES,
    )

    reg = _ontology_registry()
    snap = {
        "entity_types": reg.registered("entity_type"),
        "relation_types": reg.registered("relation_type"),
        "property_keys": reg.registered("property_key"),
    }
    return {
        "ok": True,
        "fixed": {
            "entity_types": sorted(FIXED_ENTITY_TYPES),
            "relation_types": sorted(FIXED_RELATION_TYPES),
            "property_keys": sorted(FIXED_PROPERTY_KEYS),
        },
        "approved": {
            "entity_types": [x for x in snap["entity_types"] if x not in FIXED_ENTITY_TYPES],
            "relation_types": [x for x in snap["relation_types"] if x not in FIXED_RELATION_TYPES],
            "property_keys": [x for x in snap["property_keys"] if x not in FIXED_PROPERTY_KEYS],
        },
        "active": snap,
    }


@router.get(
    "/ontology/proposals", response_model=ProposalListResponse, dependencies=[Depends(require_permission("kg:read"))]
)
def list_ontology_proposals(
    status: str = Query("all", pattern="^(all|pending|approved|rejected)$"),
    kind: str = Query("", pattern="^(|entity_type|relation_type|property_key)$"),
) -> dict[str, Any]:
    """列出本体扩展提案与状态分布统计。"""
    reg = _ontology_registry()
    all_items = reg.all_proposals()
    counts = {
        "total": len(all_items),
        "pending": sum(1 for p in all_items if p.status == "pending"),
        "approved": sum(1 for p in all_items if p.status == "approved"),
        "rejected": sum(1 for p in all_items if p.status == "rejected"),
    }
    filtered = all_items
    if status != "all":
        filtered = [p for p in filtered if p.status == status]
    if kind:
        filtered = [p for p in filtered if p.kind == kind]
    return {"ok": True, "counts": counts, "proposals": [p.to_dict() for p in filtered]}


@router.post("/ontology/proposals/scan", response_model=ProposalScanResponse)
def scan_ontology_candidate(
    req: OntologyScanRequest,
    actor: str = Depends(_require_ontology_reviewer),
) -> dict[str, Any]:
    """扫描候选条目并将固定本体外的新概念/关系/属性记为待审提案（不自动批准）。"""
    _ = actor
    reg = _ontology_registry()
    produced = reg.scan_candidate(req.candidate, source_id=req.source_id, doc_sha256=req.doc_sha256)
    return {
        "ok": True,
        "detected": len(produced),
        "proposals": [p.to_dict() for p in produced],
    }


@router.post("/ontology/proposals/{proposal_id}/approve", response_model=ProposalDecisionResponse)
def approve_ontology_proposal(
    proposal_id: str,
    actor: str = Depends(_require_ontology_reviewer),
) -> dict[str, Any]:
    """人工批准本体扩展提案（审批身份强制取自已认证会话）。"""
    reg = _ontology_registry()
    try:
        changed = reg.approve(proposal_id, reviewer=actor)
        proposal = reg.get(proposal_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"提案不存在: {proposal_id}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "changed": changed, "proposal": proposal.to_dict()}


@router.post("/ontology/proposals/{proposal_id}/reject", response_model=ProposalDecisionResponse)
def reject_ontology_proposal(
    proposal_id: str,
    req: OntologyRejectRequest | None = None,
    actor: str = Depends(_require_ontology_reviewer),
) -> dict[str, Any]:
    """人工拒绝本体扩展提案。"""
    reg = _ontology_registry()
    reason = req.reason if req else ""
    try:
        changed = reg.reject(proposal_id, reviewer=actor, reason=reason)
        proposal = reg.get(proposal_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"提案不存在: {proposal_id}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "changed": changed, "proposal": proposal.to_dict()}


@router.get(
    "/standards/audit", response_model=StandardsAuditResponse, dependencies=[Depends(require_permission("kg:read"))]
)
def audit_national_standards(
    as_of: str | None = Query(None, description="查询日期 YYYY-MM-DD（默认当天）"),
) -> dict[str, Any]:
    """执行日期感知的国家/行业标准对齐审计（阻断废止标准与条款幻觉）。"""
    std_dir = _repo_root() / "competition" / "nexent" / "standards"
    mod_path = std_dir / "standard_alignment.py"
    if not mod_path.is_file():
        raise HTTPException(status_code=404, detail="标准对齐模块不存在")
    spec = importlib.util.spec_from_file_location("lingjing_standard_alignment", mod_path)
    if spec is None or spec.loader is None:
        raise HTTPException(status_code=500, detail="无法加载标准对齐模块")
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    registry = module.StandardRegistry.load(std_dir)
    target_day = as_of or date.today().isoformat()
    try:
        report = registry.audit(as_of=target_day)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, **report}


__all__ = ["router"]
