"""体素材料去除仿真校验器（阶段 7 第三层校验，仿真强制闭环的核心）。

与 InternalValidator（AABB 包围盒预筛）不同，本模块执行**真实的体素
材料去除仿真**：把毛坯离散为体素网格，沿 G 代码刀轨逐段去除材料，
检测两类致命碰撞：

1. **过切**：切削段（G01/G02/G03）的离散点低于毛坯底面（Z < 0）；
2. **快移碰撞**：快速段（G00）在安全高度以下切入剩余材料。

设计决策：
    - 不走 ``VoxelCutter.run_simulation`` 的 STL 路径：该路径依赖可选的
      trimesh 且需要毛坯 STL 文件。本模块直接合成盒状体素网格（与
      StockModel「底面 Z=0、顶面 z_max=height」语义一致），复用
      ``VoxelCutter`` 的切削原语（``_build_tool_mask`` /
      ``_apply_tool_mask_batch`` / ``_discretize_segment`` /
      ``_check_rapid_collisions``），零文件输出、零可选依赖，
      并自动享受 Rust compute-core 加速（不可用时逐调用回退 Python）。
    - 体素网格索引约定与 ``_check_rapid_collisions`` /
      ``_apply_tool_mask_batch`` 一致：
      ``idx = round((p - bbox_min + padding) / voxel_size)``，
      ``padding = 2 * voxel_size``。

闭环语义（优化升级路线图 A 线「仿真强制闭环」）：
    - 校验结果写入任务级 ``voxel_check_passed``，随 cam_report.json 导出；
    - DNC 下发闸门（``app.dnc.nc_gate``）要求任务的 voxel_check_passed
      为 True 才允许把 NC 程序发送到机床；
    - 本校验无开关（项目记忆硬约束，与 cam_validation_required 同级），
      仅提供性能参数（体素尺寸 / 刀具直径 / 段数上限）。

已知局限（诚实告知，不掩盖）：
    - 3-axis 语义：不做刀柄/夹具干涉检测（CollisionDetector 已覆盖
      安全 Z 违规的快速预筛）；
    - 刀具参数三级来源（tool_source，与 software_check/task 口径一致）：
      任务显式提供（"actual"）> 阶段 6 report.json 携带（"report"）>
      配置默认值（"config_default"）。基于配置默认值的结论在刀具来源项
      如实标注，工程师审核界面会展示所用刀具参数，与实际装刀不符时需
      人工确认；
    - 5-axis 刀轨按 3-axis 投影校验，结论偏保守，5-axis 完整校验
      应通过 CamAdapter 调用 NX/PowerMill。
"""

from __future__ import annotations

import logging
import math
import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from app.cam_validation.cam_store import VoxelValidationError
from app.cam_validation.geometry import compare_geometry
from app.machining_target import MachiningTarget
from app.simulation.fixed_cycle_expander import expand_fixed_cycles
from app.simulation.rust_engine import VoxelCutter, is_rust_available
from app.simulation.toolpath_parser import ToolpathParser
from app.simulation.voxel_cutter import ToolModel
from app.simulation.voxel_cutter.cutter import (
    _check_rapid_collisions,
    _discretize_segment,
)
from app.simulation.voxel_cutter.mesher import Z_EXTENT_CAP_MM

if TYPE_CHECKING:
    from app.config import CamValidationConfig

logger = logging.getLogger(__name__)

# 碰撞坐标列表导出上限（与 VoxelCutter.run_simulation 的 :20 截断对齐）
_MAX_COLLISION_POSITIONS: int = 20

# 从程序刀具清单注释提取 T 号与直径，如 "; T01 | 麻花钻 Ø5.5 | Φ5.5 | 钻孔" 或 "(T01 | ... | 10.0mm)"
_TOOL_TABLE_RE = re.compile(
    r"T0*(\d+)\s*\|[^|\n]*\|\s*[ΦφØø]?\s*(\d+(?:\.\d+)?)(?:\s*mm)?(?=\s|\||$)",
    re.IGNORECASE,
)


def _parse_tool_diameters(gcode_text: str) -> dict[int, float]:
    """从 G 代码头部刀具清单注释解析 {T号: 直径mm}。"""
    result: dict[int, float] = {}
    for m in _TOOL_TABLE_RE.finditer(gcode_text):
        tid = int(m.group(1))
        dia = float(m.group(2))
        if dia > 0 and tid not in result:
            result[tid] = dia
    return result


@dataclass
class VoxelValidationReport:
    """单次体素仿真校验报告（任务级判定）。

    Attributes:
        passed: 综合判定（无过切且无快移碰撞）。
        engine: 实际执行切削内核（"rust" / "python"）。
        voxel_size_mm: 体素边长（mm）。
        total_segments: 解析出的运动段总数。
        cutting_segments: 参与材料去除的切削段数（linear/arc）。
        collision_count: 碰撞点数（过切点 + 快移碰撞点，去重前）。
        collision_blocks: 涉事 G 代码 block_number 去重升序列表，
            供按 feature line_range 归因。
        collision_positions: 碰撞坐标采样（最多 20 个）。
        severity: "none" / "warning" / "critical"
            （与 VoxelCutter 的阈值一致：>3 个碰撞点为 critical）。
        removed_voxel_count: 被切除的体素数（材料去除量指标）。
        voxel_count: 毛坯初始体素数。
        duration_seconds: 仿真耗时。
        warnings: 非致命警告（如 G 代码无运动段、未归因碰撞）。
        tool_diameter_mm: 本次仿真实际使用的刀具直径（mm）。
        tool_type: 本次仿真使用的刀具类型。
        tool_source: 刀具参数来源——"actual"（任务显式提供，来自实际装刀）/
            "report"（阶段 6 report.json 携带）/
            "config_default"（配置默认值，与实际装刀可能不符，结论需人工确认）。
    """

    passed: bool
    engine: str
    voxel_size_mm: float
    total_segments: int
    cutting_segments: int
    collision_count: int
    collision_blocks: list[int]
    collision_positions: list[list[float]]
    severity: str
    removed_voxel_count: int
    voxel_count: int
    duration_seconds: float
    warnings: list[str] = field(default_factory=list)
    tool_diameter_mm: float = 0.0
    tool_type: str = ""
    tool_source: str = "config_default"
    geometry: dict[str, Any] = field(default_factory=lambda: {"status": "not_run"})
    undercut_count: int = 0
    undercut_features: list[dict[str, Any]] = field(default_factory=list)
    estimated_cycle_time_sec: float = 0.0
    cutting_distance_mm: float = 0.0
    rapid_distance_mm: float = 0.0
    sharp_corner_count: int = 0
    kinematic_warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "engine": self.engine,
            "voxel_size_mm": self.voxel_size_mm,
            "total_segments": self.total_segments,
            "cutting_segments": self.cutting_segments,
            "collision_count": self.collision_count,
            "collision_blocks": list(self.collision_blocks),
            "collision_positions": [list(p) for p in self.collision_positions],
            "severity": self.severity,
            "removed_voxel_count": self.removed_voxel_count,
            "voxel_count": self.voxel_count,
            "duration_seconds": round(self.duration_seconds, 4),
            "warnings": list(self.warnings),
            "tool_diameter_mm": self.tool_diameter_mm,
            "tool_type": self.tool_type,
            "tool_source": self.tool_source,
            "geometry": self.geometry,
            "undercut_count": self.undercut_count,
            "undercut_features": [dict(item) for item in self.undercut_features],
            "estimated_cycle_time_sec": round(self.estimated_cycle_time_sec, 2),
            "cutting_distance_mm": round(self.cutting_distance_mm, 3),
            "rapid_distance_mm": round(self.rapid_distance_mm, 3),
            "sharp_corner_count": self.sharp_corner_count,
            "kinematic_warnings": list(self.kinematic_warnings),
        }


def _segment_path_length_mm(seg: Any) -> float:
    """估算单段运动路径长度（mm）；圆弧优先按弦长与半径还原弧长。"""
    chord = math.dist(seg.start, seg.end)
    if getattr(seg, "type", "") == "arc":
        radius = float(getattr(seg, "arc_radius", 0.0) or 0.0)
        if radius > 0 and chord > 1e-9:
            ratio = min(1.0, chord / (2.0 * radius))
            return 2.0 * radius * math.asin(ratio)
    return chord


def _trapezoidal_segment_time_sec(dist_mm: float, feed_mm_min: float, max_accel_mm_s2: float) -> float:
    """基于梯形/三角形加减速近似估算单段耗时（秒）。"""
    if dist_mm <= 1e-9 or feed_mm_min <= 0 or max_accel_mm_s2 <= 0:
        return 0.0
    v = feed_mm_min / 60.0
    accel_dist = (v * v) / max_accel_mm_s2
    if dist_mm >= accel_dist:
        return dist_mm / v + v / max_accel_mm_s2
    return 2.0 * math.sqrt(dist_mm / max_accel_mm_s2)


def _estimate_kinematics(
    segments: list[Any],
    *,
    rapid_feed_mm_min: float = 10000.0,
    default_cut_feed_mm_min: float = 500.0,
    max_accel_mm_s2: float = 500.0,
    sharp_angle_deg: float = 90.0,
    high_feed_threshold_mm_min: float = 800.0,
) -> dict[str, Any]:
    """估算加工工时（含加减速近似）并识别高进给急转弯过冲风险。"""
    total_time_sec = 0.0
    cutting_dist = 0.0
    rapid_dist = 0.0
    sharp_corner_blocks: list[int] = []
    prev_cut_seg: Any = None
    cos_threshold = math.cos(math.radians(sharp_angle_deg))

    for seg in segments:
        dist = _segment_path_length_mm(seg)
        if seg.type == "rapid":
            rapid_dist += dist
            total_time_sec += _trapezoidal_segment_time_sec(dist, rapid_feed_mm_min, max_accel_mm_s2)
            prev_cut_seg = None
        elif seg.type in ("linear", "arc"):
            cutting_dist += dist
            feed = float(getattr(seg, "feed_rate", 0.0) or default_cut_feed_mm_min)
            total_time_sec += _trapezoidal_segment_time_sec(dist, feed, max_accel_mm_s2)
            if prev_cut_seg is not None and seg.type == "linear" and prev_cut_seg.type == "linear":
                v1 = (
                    prev_cut_seg.end[0] - prev_cut_seg.start[0],
                    prev_cut_seg.end[1] - prev_cut_seg.start[1],
                    prev_cut_seg.end[2] - prev_cut_seg.start[2],
                )
                v2 = (
                    seg.end[0] - seg.start[0],
                    seg.end[1] - seg.start[1],
                    seg.end[2] - seg.start[2],
                )
                n1 = math.sqrt(v1[0] ** 2 + v1[1] ** 2 + v1[2] ** 2)
                n2 = math.sqrt(v2[0] ** 2 + v2[1] ** 2 + v2[2] ** 2)
                if n1 > 1e-6 and n2 > 1e-6:
                    dot = (v1[0] * v2[0] + v1[1] * v2[1] + v1[2] * v2[2]) / (n1 * n2)
                    # cos(theta) <= cos(90°) 表示转向角 >= 90°（急转弯/折返）
                    if dot <= cos_threshold and feed >= high_feed_threshold_mm_min:
                        sharp_corner_blocks.append(int(getattr(seg, "block_number", 0)))
            prev_cut_seg = seg

    kinematic_warnings: list[str] = []
    if sharp_corner_blocks:
        kinematic_warnings.append(
            f"动力学预演提示：检测到 {len(sharp_corner_blocks)} 处高进给（≥{high_feed_threshold_mm_min:.0f} mm/min）"
            f"急转弯（≥{sharp_angle_deg:.0f}°，blocks={sharp_corner_blocks[:10]}），建议开启拐角减速或 G05.1/G64 前瞻。"
        )
    return {
        "estimated_cycle_time_sec": total_time_sec,
        "cutting_distance_mm": cutting_dist,
        "rapid_distance_mm": rapid_dist,
        "sharp_corner_count": len(sharp_corner_blocks),
        "kinematic_warnings": kinematic_warnings,
    }


class VoxelValidator:
    """体素材料去除仿真校验器（无状态，每次 validate 独立构建网格）。

    组合（has-a）``VoxelCutter`` 的切削原语，不继承；
    ``VoxelCutter`` 内部自动选择 Rust / Python 内核。
    """

    def __init__(self, config: "CamValidationConfig") -> None:
        """初始化校验器。

        Args:
            config: CamValidationConfig（读取 voxel_size_mm /
                voxel_tool_diameter_mm / voxel_tool_type / voxel_max_segments）。
        """
        self._config = config

    def validate(
        self,
        *,
        gcode_text: str,
        controller_type: str,
        safe_z: float,
        stock_top_z: float,
        stock_length: float,
        stock_width: float,
        stock_height: float,
        tool_diameter_mm: float | None = None,
        tool_type: str = "",
        tool_source: str = "",
        breakthrough_tolerance_mm: float | None = None,
        expected_features: list[dict[str, Any]] | None = None,
        undercut_tolerance_ratio: float = 0.25,
        target: MachiningTarget | None = None,
        tool_diameters_by_id: dict[int, float] | None = None,
    ) -> VoxelValidationReport:
        """执行体素材料去除仿真校验。

        Args:
            gcode_text: G 代码文本（来自 GCodeLoader.load_from_report）。
            controller_type: 控制器类型（决定 ToolpathParser 方言）。
            safe_z: 安全 Z 平面绝对坐标（mm），来自阶段 6 GCodeReport。
            stock_top_z: 毛坯顶面 Z（mm）。本模块语义：毛坯底面 Z=0、
                顶面 Z=stock_height（与 StockModel 一致）。
            stock_length / stock_width / stock_height: 毛坯尺寸（mm）。
                调用方（pipeline）固定传 _DEFAULT_STOCK_* 常量，
                与 InternalValidator 的 StockModel 对齐。
            tool_diameter_mm: 实际装刀直径（mm）。提供时覆盖配置默认值，
                使仿真基于真实刀具执行（直径越大去除越多，碰撞判定越保守）；
                缺省回退 cfg.voxel_tool_diameter_mm，调用方应通过
                report.tool_source="config_default" 向工程师如实披露。
            tool_type: 实际刀具类型（缺省回退 cfg.voxel_tool_type）。
            tool_source: 刀具直径来源声明（"actual"=任务提供 /
                "report"=阶段 6 携带），随 report.tool_source 原样落盘；
                仅在 tool_diameter_mm 提供时生效，空串按 "actual" 处理。
                未提供直径时一律为 "config_default"。

        Returns:
            VoxelValidationReport

        Raises:
            VoxelValidationError: G 代码解析失败 / 运动段数超过
                voxel_max_segments 上限 / safe_z 不高于 stock_top_z /
                切削内核执行异常。
        """
        cfg = self._config
        start = time.perf_counter()
        warnings: list[str] = []

        # 刀具实参覆盖：任务/报告显式提供 > 配置默认；来源由调用方声明、
        # 随报告如实落盘（本模块不自行猜测来源，口径见模块头"已知局限"）
        if tool_diameter_mm:
            effective_diameter = float(tool_diameter_mm)
            effective_tool_type = tool_type or cfg.voxel_tool_type
            tool_source = tool_source or "actual"
        else:
            effective_diameter = cfg.voxel_tool_diameter_mm
            effective_tool_type = cfg.voxel_tool_type
            tool_source = "config_default"

        if safe_z <= stock_top_z:
            raise VoxelValidationError(
                f"safe_z={safe_z}mm 必须大于 stock_top_z={stock_top_z}mm"
                f"（与 InternalValidator 同一约束），无法确定安全高度余量。"
            )

        # 1. 固定循环展开（P1 修复，2026-10-21）
        # ToolpathParser 对 G73/G81–G89 只生成「定位到 (X, Y, R 平面)」的 rapid 段，
        # 循环内部的钻深轨迹完全不生成。于是一份 Z=-15 钻穿垫板的程序在体素闸里
        # 报 collision_count=0（实测 case2/case6）——钻孔段对强制校验**完全不可见**。
        # 体素闸的职责是完整校验，故在解析前展开为显式 G00/G01 序列。
        # 覆盖范围（2026-10-23）：G73/G81/G82/G83 钻孔 + G74/G84 攻丝 + G85/G86/G88/G89
        # 镗孔均已展开（后处理器的 tap 与 boring 生成器会产出这些码，此前对自产程序
        # 同样不可见）；仅 G76（让刀偏置）与 G87（反向镗）与增量模式保留原样，
        # 并把覆盖度缺口如实写进报告。
        expanded_text, cycle_stats = expand_fixed_cycles(gcode_text)
        if cycle_stats.expanded_holes:
            logger.info(
                "VoxelValidator 固定循环展开：cycles=%d holes=%d emitted=%d lines",
                cycle_stats.expanded_cycles,
                cycle_stats.expanded_holes,
                cycle_stats.emitted_lines,
            )
        if not cycle_stats.complete:
            gap: list[str] = []
            if cycle_stats.unsupported:
                gap.append("未支持循环 " + "/".join(f"G{k}×{v}" for k, v in sorted(cycle_stats.unsupported.items())))
            if cycle_stats.skipped_incremental:
                gap.append(f"增量模式循环×{cycle_stats.skipped_incremental}")
            warnings.append(
                "固定循环未完全展开（" + "，".join(gap) + "），对应孔段不在本次体素校验覆盖范围内，须由外部 CAM 复核。"
            )

        # 2. 解析 G 代码
        try:
            parser = ToolpathParser(controller_type=controller_type)
            segments = parser.parse_gcode(expanded_text)
        except Exception as e:
            raise VoxelValidationError(
                f"ToolpathParser 解析 G 代码失败（controller_type={controller_type}）: {e}"
            ) from e

        # 2. 段数上限（fail-closed：超限拒绝仿真，不允许"部分仿真"冒充通过）
        if len(segments) > cfg.voxel_max_segments:
            raise VoxelValidationError(
                f"G 代码运动段数 {len(segments)} 超过体素仿真上限 "
                f"{cfg.voxel_max_segments}（LNN_CAM_VOXEL_MAX_SEGMENTS）。"
                f"为避免部分仿真被误当完整校验，已拒绝执行；"
                f"如确需仿真本程序，请调大上限或用外部 CAM 全量校验。"
            )

        if not segments:
            warnings.append("G 代码无运动段，体素仿真未检测到碰撞（空程序视为通过）")

        # 3. 切削内核与刀具（直径/类型优先用实际装刀参数）。
        # 刀体建模长度按**实际最大吃深**取：毛坯顶面 − 最低切削 Z + 2 个体素余量。
        # 旧口径固定用 stock_height + 4·voxel（≈54mm），两重代价：D10 刀的掩码
        # 膨胀到 13×13×111≈1.9 万格/切触点（慢一个数量级），且把刀尖以上根本没进刀
        # 的区间也当成刀体。快移段不计入吃深（G00 不该切材料）。
        cut_zs = [z for seg in segments if seg.type in ("linear", "arc") for z in (seg.start[2], seg.end[2])]
        engagement = (stock_top_z - min(cut_zs)) if cut_zs else stock_height
        if engagement + 2 * cfg.voxel_size_mm > Z_EXTENT_CAP_MM:
            warnings.append(
                f"刀体建模长度按上限 {Z_EXTENT_CAP_MM}mm 截断（实际吃深 {engagement:.1f}mm）；"
                "超深程序请分层校验，否则侧刃带以上材料不会被切除、抬刀可能误报碰撞。"
            )
        tool_length = max(min(engagement + 2 * cfg.voxel_size_mm, Z_EXTENT_CAP_MM), effective_diameter)

        # 刀具类型走 ToolModel 白名单校验：任务/报告携带的类型不在白名单时
        # 回退配置默认并写警告，绝不让自由字符串炸掉强制校验层（fail-open 禁止）。
        cutter = VoxelCutter(voxel_size=cfg.voxel_size_mm)
        try:
            tool = ToolModel(
                diameter=effective_diameter,
                cutting_length=tool_length,
                tool_type=effective_tool_type,
            )
        except ValueError as e:
            warnings.append(
                f"体素仿真刀具类型 {effective_tool_type!r} 无效（{e}），已回退配置默认 {cfg.voxel_tool_type!r}；"
                f"直径仍使用实际值 {effective_diameter}mm。"
            )
            effective_tool_type = cfg.voxel_tool_type
            tool = ToolModel(
                diameter=effective_diameter,
                cutting_length=tool_length,
                tool_type=effective_tool_type,
            )

        # 4. 合成盒状毛坯体素网格（底面 Z=0，与 StockModel 语义一致）
        #
        # XY 定位：**毛坯中心对齐程序包络中心**，而不是从世界原点 (0,0) 起建。
        # 旧口径把材料块固定在 (0,0) 角点，而大量 DXF 以原点为零件中心
        # （圆/法兰/链轮/联轴节类都是），结果运动点大批落在网格外——
        # 越界点在 `_check_rapid_collisions` 里被边界检查直接放行，
        # 于是碰撞检查对这类程序等于**空转**（实测 case6 只有 17% 运动点在材料块内，
        # 也就是「通过了」并不等于「检查过了」）。
        # 毛坯尺寸语义保持为「最小材料尺寸」：程序包络超过它时按包络扩料并如实警告。
        voxel_size = cutter._voxel_size
        padding = voxel_size * 2
        prog_pts = np.array(
            [[float(p[0]), float(p[1])] for seg in segments for p in (seg.start, seg.end)],
            dtype=float,
        )
        if target is not None:
            if expected_features or target.height != stock_top_z or target.height != stock_height:
                raise VoxelValidationError("[几何校验] 目标与毛坯基准冲突。建议操作：核对目标来源及毛坯顶面。")
            grid_length, grid_width = target.length, target.width
            bbox_min = np.array([target.x_min, target.y_min, 0.0])
        elif prog_pts.size:
            span_x = float(prog_pts[:, 0].max() - prog_pts[:, 0].min())
            span_y = float(prog_pts[:, 1].max() - prog_pts[:, 1].min())
            center_x = float(prog_pts[:, 0].max() + prog_pts[:, 0].min()) / 2.0
            center_y = float(prog_pts[:, 1].max() + prog_pts[:, 1].min()) / 2.0
            grid_length = max(float(stock_length), span_x)
            grid_width = max(float(stock_width), span_y)
            if grid_length > float(stock_length) or grid_width > float(stock_width):
                warnings.append(
                    f"程序 XY 包络 {span_x:.1f}×{span_y:.1f}mm 超出请求毛坯 "
                    f"{stock_length}×{stock_width}mm，体素仿真按包络扩料为 "
                    f"{grid_length:.1f}×{grid_width:.1f}mm 后继续；"
                    "请工程师确认实际装夹材料尺寸（扩料不等于工件真的能装上）。"
                )
            bbox_min = np.array([center_x - grid_length / 2.0, center_y - grid_width / 2.0, 0.0])
        else:
            grid_length, grid_width = float(stock_length), float(stock_width)
            bbox_min = np.array([0.0, 0.0, 0.0])
        shape = [math.ceil((dim + 2 * padding) / voxel_size) for dim in (grid_length, grid_width, stock_height)]
        if math.prod(shape) > 128_000_000 or shape[0] * shape[1] > 4_000_000:
            raise VoxelValidationError("[体素校验] 网格超出计算预算。建议操作：核对单位、尺寸和分辨率。")
        voxel_grid = self._build_box_grid(grid_length, grid_width, stock_height, voxel_size, padding)
        voxel_count = int(voxel_grid.sum())

        # 5. 按**程序顺序**仿真：切削段即时刻掉材料，快移段按"当时"的材料状态判碰。
        # 顺序不能反过来。旧实现先把所有切削段一次性刻完，再统一检查所有快移段，
        # 于是一类真撞刀会被漏检：G00 直接扎进实心材料（紧随其后的 G01 下刀把该柱
        # 材料抹掉，快移检查看到的是空柱）。侧刃扫掠口径修正后这个顺序问题会直接
        # 暴露出来（抬刀不再误报，同时扎刀也不报），所以必须同时改成时序仿真。
        collision_positions: list[list[float]] = []
        collision_blocks: list[int] = []
        overcut_count = 0
        breakthrough_count = 0
        rapid_critical = False
        removed_count = 0
        # 钻穿超程容差：通孔必须钻到毛坯底面以下，容差内的 Z<0 属设计意图而非过切。
        # 默认取配置（默认 0.0 = 严格）；显式传参优先。
        tol = (
            float(breakthrough_tolerance_mm)
            if breakthrough_tolerance_mm is not None
            else float(getattr(cfg, "voxel_breakthrough_tolerance_mm", 0.0) or 0.0)
        )
        tol = max(tol, 0.0)
        cutting_segments = [s for s in segments if s.type in ("linear", "arc")]
        tool_mask = cutter._build_tool_mask(tool)
        parsed_tool_diameters = _parse_tool_diameters(gcode_text)
        if tool_diameters_by_id:
            parsed_tool_diameters.update({int(k): float(v) for k, v in tool_diameters_by_id.items() if float(v) > 0})
        tool_masks_by_id: dict[int, Any] = {}
        for tid, dia in parsed_tool_diameters.items():
            if abs(dia - effective_diameter) < 1e-6:
                tool_masks_by_id[tid] = tool_mask
            else:
                try:
                    t_model = ToolModel(
                        diameter=dia,
                        cutting_length=max(tool_length, dia),
                        tool_type=effective_tool_type,
                    )
                    tool_masks_by_id[tid] = cutter._build_tool_mask(t_model)
                except ValueError:
                    tool_masks_by_id[tid] = tool_mask

        for seg_index, seg in enumerate(segments):
            if seg.type in ("linear", "arc"):
                seg_mask = tool_masks_by_id.get(seg.tool_id, tool_mask) if seg.tool_id is not None else tool_mask
                seg_points = _discretize_segment(seg, voxel_size * 0.5, voxel_size)
                keep: list[np.ndarray] = []
                for pt in seg_points:
                    x, y, z = float(pt[0]), float(pt[1]), float(pt[2])
                    if z < bbox_min[2] - 0.01 - tol:
                        overcut_count += 1
                        collision_positions.append([x, y, z])
                        collision_blocks.append(seg.block_number)
                        continue
                    if z < bbox_min[2] - 0.01:
                        # 容差内钻穿（通孔超程）：属设计意图，不计碰撞，也不参与去材料
                        breakthrough_count += 1
                        continue
                    keep.append(np.array([x, y, z]))
                if keep:
                    removed_count += cutter._apply_tool_mask_batch(
                        voxel_grid,
                        seg_mask,
                        np.array(keep, dtype=np.float64),
                        bbox_min,
                        voxel_size,
                        padding,
                    )
            elif seg.type == "rapid" and seg_index > 0:
                # 快移碰撞：G00 在安全高度以下切入**当时还剩**的材料。
                # safe_z 语义为「相对毛坯底面（bbox_min[2]=0）的快速安全平面绝对高度」，
                # 故直接传绝对 safe_z；高于安全平面的快速点由 _check_rapid_collisions 跳过，
                # 落在网格外（毛坯上方）的点由边界检查自然放行。
                # 首段运动排除：ToolpathParser 的模态起点 (0,0,0) 是虚拟起点（毛坯角点），
                # 不代表物理刀具位置；真实程序的首段快速定位（如 G00 G43 Z80.）从该虚拟
                # 点出发，按碰撞处理会误杀所有正常程序。与商用 CAM 仿真的初始定位约定一致。
                rapid_check = _check_rapid_collisions([seg], voxel_grid, bbox_min, safe_z, voxel_size)
                if rapid_check.collided:
                    collision_positions.extend(rapid_check.collision_positions)
                    collision_blocks.extend(rapid_check.collision_segment_indices)
                    # 快移分级沿用 _check_rapid_collisions 自身的口径（>3 点为 critical），
                    # 不在这里用合并后的总数重新判级——两类碰撞的计数口径不同
                    if rapid_check.collision_severity == "critical":
                        rapid_critical = True

        if breakthrough_count:
            warnings.append(
                f"检测到 {breakthrough_count} 个钻穿超程点（在 {tol:.2f}mm 容差内，不计为过切）；"
                "请确认垫板厚度足以承受该超程。"
            )

        # 分级口径保持与修正前一致：过切 >3 点为 critical；快移按其自身判级
        severity = "none"
        if overcut_count:
            severity = "critical" if overcut_count > 3 else "warning"
        if rapid_critical:
            severity = "critical"
        elif collision_positions and severity == "none":
            severity = "warning"

        # P0 修复（2026-10-21）：空切检测。
        # 原口径 passed 只判「有无碰撞」，于是一份悬在毛坯上方空跑的程序会拿到
        # passed=True（实测 case2：cutting_segments=57、removed_voxel_count=0、
        # passed=true、severity=none），使这道强制闸对「刀路根本没切到材料」
        # 完全透明——而空切在报告上与「加工完成」不可区分。
        # 判据：有切削段却零去除 → 坐标/深度基准错位或纯空行程，按 fail-closed 处理。
        empty_cut = bool(cutting_segments) and removed_count == 0
        if empty_cut:
            warnings.append(
                f"空切检测：{len(cutting_segments)} 个切削段未去除任何材料"
                f"（removed={removed_count}/{voxel_count} voxels）。"
                "刀路可能悬在毛坯外或深度基准错误，按 fail-closed 判定不通过。"
            )
            severity = "critical"

        # D4（2026-11-20）：期望去除特征欠切/切到位检查（completion gate）。
        # 仅判碰撞/空切会放行「用 Ø10 钻头在 Ø38.2 孔中心钻一刀」或「漏孔/深度不足」的程序；
        # 当调用方传入 expected_features 时，逐特征检查毛坯目标区域内残留体素比例。
        undercut_features: list[dict[str, Any]] = []
        geometry = {"status": "not_run"}
        if target is not None:
            geometry = compare_geometry(voxel_grid, target, voxel_size, padding)
            if not cycle_stats.complete and geometry["status"] != "failed":
                geometry["status"] = "unsupported"
            undercut_features = [f for f in geometry["features"] if f["status"] == "undercut"]
            if geometry["status"] in ("failed", "unresolved", "unsupported"):
                severity = "critical"
                warnings.append(
                    f"几何校验未通过，欠切 {len(undercut_features)} 项，"
                    f"过切体积 {geometry['overcut_mm3'] if target.scope == 'complete' else '未检查'}，"
                    "请检查特征明细和体素分辨率。"
                )
        elif expected_features:
            undercut_features = self._check_expected_features(
                voxel_grid=voxel_grid,
                bbox_min=bbox_min,
                stock_top_z=stock_top_z,
                stock_height=stock_height,
                voxel_size=voxel_size,
                padding=padding,
                expected_features=expected_features,
                tolerance_ratio=undercut_tolerance_ratio,
            )
            if undercut_features:
                severity = "critical"
                summary = "、".join(
                    f"{item['feature_id']}(残留{item['residual_ratio'] * 100:.1f}%)" for item in undercut_features[:10]
                )
                warnings.append(
                    f"欠切/未切到位检测：{len(undercut_features)} 个期望特征未完整切除（{summary}），"
                    "按 fail-closed 判定不通过。"
                )

        # 7. 未归因碰撞提示（与 InternalValidator 的 unknown 归因口径一致）
        attributed_hint = f"（block 列表供特征归因：{sorted(set(collision_blocks))[:20]}）" if collision_blocks else ""
        if collision_positions:
            warnings.append(f"体素仿真检测到 {len(collision_positions)} 处碰撞（severity={severity}）{attributed_hint}")

        # 坐标去重 + 截断（与 run_simulation 的导出口径一致）
        unique_positions: list[list[float]] = []
        for pos in collision_positions:
            if pos not in unique_positions:
                unique_positions.append(pos)
        unique_positions = unique_positions[:_MAX_COLLISION_POSITIONS]

        kinematics = _estimate_kinematics(segments)
        warnings.extend(kinematics["kinematic_warnings"])

        report = VoxelValidationReport(
            passed=not collision_positions
            and not empty_cut
            and not undercut_features
            and geometry["status"] not in ("failed", "unresolved", "unsupported"),
            geometry=geometry,
            engine="rust" if is_rust_available() else "python",
            voxel_size_mm=voxel_size,
            total_segments=len(segments),
            cutting_segments=len(cutting_segments),
            collision_count=len(collision_positions),
            collision_blocks=sorted(set(collision_blocks)),
            collision_positions=unique_positions,
            severity=severity,
            removed_voxel_count=int(removed_count),
            voxel_count=voxel_count,
            duration_seconds=time.perf_counter() - start,
            warnings=warnings,
            tool_diameter_mm=effective_diameter,
            tool_type=effective_tool_type,
            tool_source=tool_source,
            undercut_count=len(undercut_features),
            undercut_features=undercut_features,
            estimated_cycle_time_sec=kinematics["estimated_cycle_time_sec"],
            cutting_distance_mm=kinematics["cutting_distance_mm"],
            rapid_distance_mm=kinematics["rapid_distance_mm"],
            sharp_corner_count=kinematics["sharp_corner_count"],
            kinematic_warnings=kinematics["kinematic_warnings"],
        )

        logger.info(
            "VoxelValidator 完成：segments=%d cutting=%d collisions=%d severity=%s "
            "removed=%d/%d voxels engine=%s elapsed=%.2fs",
            report.total_segments,
            report.cutting_segments,
            report.collision_count,
            report.severity,
            report.removed_voxel_count,
            report.voxel_count,
            report.engine,
            report.duration_seconds,
        )
        return report

    @staticmethod
    def _check_expected_features(
        *,
        voxel_grid: np.ndarray,
        bbox_min: np.ndarray,
        stock_top_z: float,
        stock_height: float,
        voxel_size: float,
        padding: float,
        expected_features: list[dict[str, Any]],
        tolerance_ratio: float,
    ) -> list[dict[str, Any]]:
        """检查期望切除的特征区域是否仍残留过多未切除体素。"""
        nx, ny, nz = voxel_grid.shape
        centers_x = bbox_min[0] - padding + (np.arange(nx) + 0.5) * voxel_size
        centers_y = bbox_min[1] - padding + (np.arange(ny) + 0.5) * voxel_size
        centers_z = bbox_min[2] - padding + (np.arange(nz) + 0.5) * voxel_size
        z_floor = bbox_min[2]

        undercuts: list[dict[str, Any]] = []
        for idx, feat in enumerate(expected_features):
            ftype = str(feat.get("type", "hole")).lower()
            if ftype != "hole":
                continue
            fid = str(feat.get("feature_id") or feat.get("id") or f"HOLE_{idx + 1:03d}")
            cx = float(feat.get("x", feat.get("center_x", 0.0)))
            cy = float(feat.get("y", feat.get("center_y", 0.0)))
            diameter = float(feat.get("diameter", 0.0))
            if diameter <= 0:
                continue
            depth = float(feat.get("depth", stock_height) or stock_height)
            # 内缩半个体素消除圆柱网格锯齿误报，同时保留最小探测半径
            r_check = max(diameter / 2.0 - 0.5 * voxel_size, 0.5 * voxel_size)
            z_bottom = max(z_floor + 0.5 * voxel_size, float(stock_top_z) - abs(depth) + 0.5 * voxel_size)
            z_top = min(float(stock_top_z) - 0.5 * voxel_size, z_floor + stock_height)
            if z_top <= z_bottom:
                z_bottom = z_floor
                z_top = z_floor + stock_height

            dx2 = (centers_x[:, None] - cx) ** 2
            dy2 = (centers_y[None, :] - cy) ** 2
            xy_mask = (dx2 + dy2) <= (r_check**2)
            z_mask = (centers_z >= z_bottom) & (centers_z <= z_top)
            if not np.any(xy_mask) or not np.any(z_mask):
                # 期望特征完全落在毛坯/程序仿真包络之外 → 未触及即 100% 漏加工
                undercuts.append(
                    {
                        "feature_id": fid,
                        "type": ftype,
                        "diameter_mm": diameter,
                        "expected_voxels": 0,
                        "remaining_voxels": 0,
                        "residual_ratio": 1.0,
                    }
                )
                continue

            sub_grid = voxel_grid[
                np.ix_(np.where(xy_mask.any(axis=1))[0], np.where(xy_mask.any(axis=0))[0], np.where(z_mask)[0])
            ]
            sub_xy = xy_mask[np.ix_(np.where(xy_mask.any(axis=1))[0], np.where(xy_mask.any(axis=0))[0])]
            # 只统计落在圆内的体素
            expected_voxels = int(sub_xy.sum()) * int(z_mask.sum())
            if expected_voxels <= 0:
                continue
            remaining_voxels = int(sub_grid[sub_xy].sum())
            residual_ratio = remaining_voxels / expected_voxels
            if residual_ratio > tolerance_ratio:
                undercuts.append(
                    {
                        "feature_id": fid,
                        "type": ftype,
                        "diameter_mm": diameter,
                        "expected_voxels": expected_voxels,
                        "remaining_voxels": remaining_voxels,
                        "residual_ratio": round(residual_ratio, 4),
                    }
                )
        return undercuts

    @staticmethod
    def _build_box_grid(
        length: float,
        width: float,
        height: float,
        voxel_size: float,
        padding: float,
    ) -> np.ndarray:
        """构建实心盒状体素网格（True=材料存在）。

        索引约定与 ``_check_rapid_collisions`` 一致：
        体素 (ix, iy, iz) 中心位于
        ``bbox_min - padding + (i + 0.5) * voxel_size``。
        """
        nx = max(1, int(np.ceil((length + padding * 2) / voxel_size)))
        ny = max(1, int(np.ceil((width + padding * 2) / voxel_size)))
        nz = max(1, int(np.ceil((height + padding * 2) / voxel_size)))

        centers_x = -padding + (np.arange(nx) + 0.5) * voxel_size
        centers_y = -padding + (np.arange(ny) + 0.5) * voxel_size
        centers_z = -padding + (np.arange(nz) + 0.5) * voxel_size

        # 体素中心落在盒内（含边界）即视为材料
        mx = (centers_x >= 0.0) & (centers_x <= length)
        my = (centers_y >= 0.0) & (centers_y <= width)
        mz = (centers_z >= 0.0) & (centers_z <= height)

        return mx[:, None, None] & my[None, :, None] & mz[None, None, :]
