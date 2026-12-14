"""Advisory STEP/NC comparison. Never issues a CAM approval."""

from __future__ import annotations

import math
import re
from hashlib import sha256
from typing import Annotated

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from app.cam_validation.solid_physics import Physics, predict
from app.cam_validation.solid_reference import SolidReference, sample_points
from app.cam_validation.voxel_validator import _trapezoidal_segment_time_sec
from app.simulation.kinematics.interpreter import GCodeKinematicsInterpreter

Positive = Annotated[float, Field(gt=0, le=100000)]
Offset = Annotated[float, Field(ge=0, le=100000)]
Position = Annotated[float, Field(ge=-100000, le=100000)]


class Tool(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    number: int = Field(gt=0, le=9999, strict=True)
    diameter: Positive


class Fixture(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    corner: tuple[Position, Position, Position]
    size: tuple[Positive, Positive, Positive]


class Program(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=150)
    text: str = Field(min_length=1, max_length=400000)
    diameter: Positive
    tools: list[Tool] = Field(default_factory=list, max_length=32)

    @property
    def min_diameter(self):
        return min((t.diameter for t in self.tools), default=self.diameter)


class Comparison(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    programs: list[Program] = Field(min_length=1, max_length=4)
    start: tuple[Position, Position, Position] = (0.0, 0.0, 0.0)
    holder: tuple[Positive, Positive] | None = None
    fixtures: list[Fixture] = Field(default_factory=list, max_length=16)
    physics: Physics | None = None
    automatic: bool = False
    pitch: float = Field(ge=0.05, le=5, default=1)
    origin: tuple[Position, Position, Position] = (0, 0, 0)
    offset: tuple[Offset, Offset, Offset] = (0, 0, 0)
    stock: tuple[Positive, Positive, Positive] | None = None
    rapid_feed: Positive = 10000
    hourly_rate: Positive | None = None


def program_trace(text: str, pitch: float, table=None, start=(0.0, 0.0, 0.0)):
    """Reject unsupported modes rather than silently ignoring them."""
    lines = text.splitlines()
    if len(lines) > 15000:
        raise ValueError("程序超过 15000 行")
    tools = set()
    cancelled = False
    cycle = False
    arc = False
    ended = False
    for i, raw in enumerate(lines, 1):
        block = re.sub(r"\([^()]*\)", " ", raw.upper()).split(";")[0].strip()
        if not block or block == "%":
            continue
        words = re.findall(r"([A-Z])\s*([-+]?\d*\.?\d+)", block)
        if len(block) > 1024 or (block.startswith("O") and len(words) > 1):
            raise ValueError(f"第 {i} 行过长或程序头含其他指令")
        if ended or re.sub(r"[A-Z]\s*[-+]?\d*\.?\d+", "", block).strip():
            raise ValueError(f"第 {i} 行存在未支持的语句或程序结束后的内容")
        fields = {k for k, _ in words}
        if any(sum(k == field for k, _ in words) > 1 for field in fields - {"G", "M"}):
            raise ValueError(f"第 {i} 行存在重复参数")
        if sum(k == "G" and float(v) in (0, 1, 2, 3, 80, 81) for k, v in words) > 1:
            raise ValueError(f"第 {i} 行含相互冲突的运动方式")
        for letter, value in words:
            n = float(value)
            if letter == "G":
                if n in (0, 1, 2, 3, 80, 81):
                    cancelled = n == 80
                    cycle = n == 81
                    arc = n in (2, 3)
                if n == 81 and not ("Z" in fields and "R" in fields and ("X" in fields or "Y" in fields)):
                    raise ValueError(f"第 {i} 行 G81 缺少明确孔位、深度或退回平面")
            if letter == "T":
                if not n.is_integer() or n < 1 or n > 9999 or (table and n not in table):
                    raise ValueError(f"第 {i} 行刀号无效或未配置")
                tools.add(n)
            if letter == "M" and n in (2, 30):
                ended = True
            if (
                letter not in "NGMTOXYZIJRFS"
                or abs(n) > 1e8
                or (letter == "G" and n not in (0, 1, 2, 3, 17, 21, 40, 49, 54, 80, 81, 90, 94, 98, 99))
                or (letter == "M" and n not in (2, 3, 4, 5, 6, 7, 8, 9, 30))
            ):
                raise ValueError(f"第 {i} 行 {letter}{value} 超出三轴毫米程序的分析范围")
        if cancelled and fields.intersection("XYZ"):
            raise ValueError(f"第 {i} 行取消循环后需重新指定运动方式")
        if (not arc and fields.intersection("IJ")) or ("R" in fields and not (cycle or arc)):
            raise ValueError(f"第 {i} 行的圆弧或循环参数与运动方式不符")
        if cycle and "Z" in fields and not fields.intersection("XY"):
            raise ValueError(f"第 {i} 行循环内未指定孔位")
        if arc and "R" in fields and fields.intersection("IJ"):
            raise ValueError(f"第 {i} 行同时使用圆心与半径")
    if len(tools) > 1 and not table:
        raise ValueError("多刀程序必须配置刀具表，并使用 T 和 M6 明确换刀")
    result = GCodeKinematicsInterpreter(chord_error_mm=pitch / 8, max_trace_points=60000).run(text, start=start)
    if result.warnings:
        raise ValueError(result.warnings[0])
    if not any(r.is_cutting for r in result.records):
        raise ValueError("未找到可分析的切削段")
    return result


def fixture_hit(a, b, radius, box, lift):
    """Conservative segment vs expanded box. Assume unbounded upward reach."""
    enter, leave = 0.0, 1.0
    for axis in range(3):
        lo = box.corner[axis] - radius if axis < 2 else -math.inf
        hi = box.corner[axis] + box.size[axis] + (radius if axis < 2 else -lift)
        d = b[axis] - a[axis]
        if d == 0:
            if not lo <= a[axis] <= hi:
                return False
        else:
            t, u = (lo - a[axis]) / d, (hi - a[axis]) / d
            enter = max(enter, min(t, u))
            leave = min(leave, max(t, u))
            if enter > leave:
                return False
    return True


def sweep(axes, floor, owner, start, end, radius, line, budget, probe=None):
    """Lowest cutter tip covering each XY cell during a linear move, including ramps."""
    x, y, z = axes
    a, b = np.asarray(start), np.asarray(end)
    dx, dy, dz = b - a
    lo = np.minimum(a, b) - radius
    hi = np.maximum(a, b) + radius
    i, j = x.searchsorted(lo[0]), y.searchsorted(lo[1])
    px = x[i : x.searchsorted(hi[0], side="right"), None] - a[0]
    py = y[None, j : y.searchsorted(hi[1], side="right")] - a[1]
    budget -= px.size * py.size
    if budget < 0:
        raise ValueError("路径投影计算量超限，请增大体素尺寸或缩短程序")
    d2 = dx * dx + dy * dy
    if d2:
        t = (px * dx + py * dy) / d2
        margin = (radius * radius - (px * dy - py * dx) ** 2 / d2) / d2
        dt = np.sqrt(np.maximum(margin, 0))
        first, last = np.maximum(0, t - dt), np.minimum(1, t + dt)
        hit = (margin >= 0) & (first <= last)
        depth = a[2] + dz * (first if dz >= 0 else last)
    else:
        hit = px**2 + py**2 <= radius**2
        depth = np.full(hit.shape, min(a[2], b[2]))
    r, c = np.nonzero(hit)
    low = z.searchsorted(depth[r, c])
    r += i
    c += j
    old = floor[r, c]
    changed = low < old
    if probe is not None:
        if changed.any():
            probe.add(line)
        return budget
    if changed.any():
        r, c, old, low = r[changed], c[changed], old[changed], low[changed]
        floor[r, c] = low
        # A voxel is assigned once, to the physical NC line that first removed it.
        for k in range(int(low.min()), int(old.max())):
            mask = (low <= k) & (k < old)
            owner[r[mask], c[mask], k] = line
    return budget


def evaluate(ref: SolidReference, program: Program, options: Comparison) -> dict:
    pitch = ref.info["pitch"]
    table = {t.number: t.diameter for t in program.tools}
    if len(table) != len(program.tools):
        raise ValueError("刀具表中存在重复刀号")
    if program.min_diameter < 2 * pitch:
        raise ValueError("体素过粗，刀具直径至少应覆盖两个体素")
    trace = program_trace(program.text, pitch, table, options.start)
    risks = {key: set() for key in ("rapid_stock", "holder_stock", "tool_fixture", "holder_fixture")}
    usage = {}
    owner = np.zeros_like(ref.inside, dtype=np.uint16)
    floor = np.full(owner.shape[:2], owner.shape[2], dtype=int)
    blocks = []
    paths = []
    distance = rapid = duration = 0.0
    timed = True
    budget = 80_000_000
    for rec in trace.records:
        if table and rec.tool not in table:
            raise ValueError(f"第 {rec.line_no} 行运动前未明确执行 T 和 M6 换刀")
        diameter = table[rec.tool] if table else program.diameter
        radius = diameter / 2
        paths.append([rec.line_no, rec.kind, rec.points])
        length = 0.0
        for start, end in zip(rec.points, rec.points[1:]):
            length += math.dist(start, end)
            if any(fixture_hit(start, end, radius, f, 0) for f in options.fixtures):
                risks["tool_fixture"].add(rec.line_no)
            if options.holder:
                lift, width = options.holder
                if any(fixture_hit(start, end, width / 2, f, lift) for f in options.fixtures):
                    risks["holder_fixture"].add(rec.line_no)
                a = (*start[:2], start[2] + lift)
                b = (*end[:2], end[2] + lift)
                budget = sweep(ref.axes, floor, owner, a, b, width / 2, rec.line_no, budget, risks["holder_stock"])
            budget = sweep(
                ref.axes,
                floor,
                owner,
                start,
                end,
                radius,
                rec.line_no,
                budget,
                None if rec.is_cutting else risks["rapid_stock"],
            )
        if rec.is_cutting:
            key = f"T{rec.tool}" if rec.tool is not None else "默认"
            usage[key] = usage.get(key, 0.0) + length
            blocks.append((rec, diameter, length))
            distance += length
            feed = rec.feed
        else:
            rapid += length
            feed = options.rapid_feed
        if not feed or feed <= 0:
            timed = False
        else:
            duration += _trapezoidal_segment_time_sec(length, feed, 500)
    residual = (owner == 0) & ~ref.envelope
    gouge = (owner != 0) & ref.core
    raw_residual = (owner == 0) & ~ref.inside
    raw_gouge = (owner != 0) & ref.inside
    by_line = np.bincount(owner[gouge])

    def volume(mask):
        return round(int(mask.sum()) * pitch**3, 6)

    return dict(
        physics=predict(options.physics, owner, pitch, blocks) if options.physics else None,
        interference={k: sorted(v) for k, v in risks.items() if v},
        tool_cut_mm={k: round(v, 3) for k, v in usage.items()},
        tools=[t.model_dump() for t in program.tools],
        name=program.name,
        sha256=sha256(program.text.encode()).hexdigest(),
        diameter=program.diameter,
        remaining_mm3=volume(residual),
        overcut_mm3=volume(gouge),
        raw_remaining_mm3=volume(raw_residual),
        raw_overcut_mm3=volume(raw_gouge),
        overcut_lines=[{"line": int(k), "mm3": round(int(by_line[k]) * pitch**3, 6)} for k in np.flatnonzero(by_line)],
        remaining=sample_points(residual, 6000),
        overcut=sample_points(gouge, 6000, owner),
        path=paths,
        cut_mm=round(distance, 3),
        rapid_mm=round(rapid, 3),
        seconds=round(duration, 3) if timed else None,
        cost=round(duration * options.hourly_rate / 3600, 2) if timed and options.hourly_rate else None,
        program_ended=trace.program_ended,
    )


def compare_programs(content: bytes, options: Comparison) -> dict:
    ref = SolidReference.load(content, options)
    results = []
    for p in options.programs:
        try:
            results.append(evaluate(ref, p, options))
        except ValueError as exc:
            results.append({"name": p.name, "error": str(exc)})
    measures = ("seconds", "cut_mm", "rapid_mm")
    eligible = [
        r
        for r in results
        if "error" not in r
        and r["seconds"] is not None
        and not r["interference"]
        and not (r["physics"] and r["physics"]["review"])
        and r["program_ended"]
        and not r["remaining_mm3"]
        and not r["overcut_mm3"]
    ]
    for r in eligible:
        r["pareto"] = not any(
            all(other[k] <= r[k] for k in measures) and any(other[k] < r[k] for k in measures) for other in eligible
        )
    return {"reference": ref.info, "results": results, "advisory_only": True}
