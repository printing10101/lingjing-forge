"""Sample a single STEP solid at the same cell centres as the simulated stock."""

from __future__ import annotations

import math
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np


class SolidInputError(ValueError):
    """An input or grid constraint that can be shown to the operator."""


def select_pitch(size: np.ndarray, min_diameter: float) -> float:
    """Choose one shared grid, subject to all comparison memory limits."""
    desired = min(min_diameter / 8, float(size.min()) / 40)
    minimum = max(
        0.05,
        float(size.max()) / 4095,
        float(np.prod(size) / 10_000_000) ** (1 / 3),
        float(size[0] * size[1] / 1_400_000) ** 0.5,
    )
    pitch = math.ceil(max(desired, minimum) * 100) / 100
    if pitch > 5 and minimum <= 5:
        pitch = 5
    if pitch > 5 or pitch * 2 > min_diameter:
        raise SolidInputError("当前毛坯与刀具无法在网格预算内同时分辨")
    return pitch


def scan_solid(triangles: np.ndarray, axes: list[np.ndarray], pitch: float) -> np.ndarray:
    """Cast vertical rays, with a tiny deterministic XY jitter to avoid seams.

    Crossings toggle inside/outside, including internal voids and multiple Z intervals.
    A nonempty terminal slice indicates an unmatched crossing; reject the reference.
    """
    x, y, z = axes
    x = x + pitch * 1.271e-7
    y = y + pitch * 3.147e-7
    events = np.zeros((len(x), len(y), len(z) + 1), dtype=np.uint8)
    budget = 60_000_000
    for tri in triangles:
        a, b, c = tri
        u, v = b - a, c - a
        det = u[0] * v[1] - u[1] * v[0]
        if abs(det) < 1e-14:
            continue
        lo, hi = tri.min(axis=0), tri.max(axis=0)
        i, j = x.searchsorted(lo[0]), y.searchsorted(lo[1])
        dx = x[i : x.searchsorted(hi[0], side="right"), None] - a[0]
        dy = y[None, j : y.searchsorted(hi[1], side="right")] - a[1]
        budget -= dx.size * dy.size
        if budget < 0:
            raise SolidInputError("曲面投影过于密集，请增大体素尺寸")
        if not dx.size or not dy.size:
            continue
        s = (dx * v[1] - dy * v[0]) / det
        t = (dy * u[0] - dx * u[1]) / det
        rows, cols = np.nonzero((s >= 0) & (t >= 0) & (s + t <= 1))
        heights = a[2] + s[rows, cols] * u[2] + t[rows, cols] * v[2]
        events[i + rows, j + cols, z.searchsorted(heights)] ^= 1
    np.bitwise_xor.accumulate(events, axis=2, out=events)
    if events[:, :, -1].any():
        raise SolidInputError("实体交点未配对，请检查模型封闭性或调整体素尺寸")
    return events[:, :, :-1].astype(bool)


def sample_points(mask: np.ndarray, limit: int, owner: np.ndarray | None = None) -> list:
    """Bound preview memory. Keep exact counts separate from sampled geometry."""
    count = int(mask.sum())
    if not count:
        return []
    take = np.linspace(0, count - 1, min(limit, count), dtype=int)
    indices = []
    offset = 0
    for i, layer in enumerate(mask):
        end = offset + int(layer.sum())
        requested = take[(take >= offset) & (take < end)] - offset
        if requested.size:
            j, k = np.unravel_index(np.flatnonzero(layer)[requested], layer.shape)
            columns = [np.full_like(j, i), j, k]
            if owner is not None:
                columns.append(owner[i, j, k])
            indices.extend(np.column_stack(columns).tolist())
        offset = end
    return indices


@dataclass
class SolidReference:
    axes: list[np.ndarray]
    inside: np.ndarray
    core: np.ndarray
    envelope: np.ndarray
    info: dict

    @classmethod
    def load(cls, content: bytes, options) -> SolidReference:
        import cadquery as cq
        import trimesh

        with TemporaryDirectory(prefix="cam-ref-") as directory:
            path = Path(directory) / "part.step"
            path.write_bytes(content)
            solids = cq.importers.importStep(str(path)).solids().vals()
            if len(solids) != 1 or not solids[0].isValid():
                raise SolidInputError("请选择一个有效的 STEP 单实体，装配件请先拆分")
            part = solids[0]
            box = part.BoundingBox()
            pitch = options.pitch
            dims = np.array([box.xlen, box.ylen, box.zlen])
            shift = np.array(options.offset)
            size = np.array(options.stock) if options.stock else dims + shift
            if (size + 1e-5 < dims + shift).any():
                raise SolidInputError("目标超出毛坯，请核对偏移和毛坯尺寸")
            if options.automatic:
                pitch = select_pitch(size, min(p.min_diameter for p in options.programs))
            shape = np.floor(size / pitch + 0.5)
            if shape.min() < 3 or shape.max() > 4096 or shape.prod() > 12_000_000 or shape[0] * shape[1] > 1_500_000:
                raise SolidInputError("网格超出范围，请调整毛坯尺寸或体素分辨率（上限 1200 万格）")
            vertices, faces = part.tessellate(min(pitch / 8, 0.05), 0.08)
            if len(faces) > 150_000:
                raise SolidInputError("模型超过 15 万个三角面，请先简化模型")
            mesh = trimesh.Trimesh(vertices=[p.toTuple() for p in vertices], faces=faces, process=True)
            if not mesh.is_volume:
                raise SolidInputError("模型三角网格不封闭，请修复 STEP 实体")
            origin = np.array(options.origin)
            translation = origin + shift - [box.xmin, box.ymin, box.zmin]
            axes = [origin[i] + (np.arange(int(n)) + 0.5) * pitch for i, n in enumerate(shape)]
            inside = scan_solid(mesh.triangles + translation, axes, pitch)
            # Six-face neighbourhood. Cells outside the stock are air.
            core = inside.copy()
            envelope = inside.copy()
            padded = np.pad(inside, 1)
            for axis in range(3):
                for start in (0, 2):
                    indices = [slice(1, -1)] * 3
                    indices[axis] = slice(start, start + inside.shape[axis])
                    neighbour = padded[tuple(indices)]
                    core &= neighbour
                    envelope |= neighbour
            if not core.any():
                raise SolidInputError("体素过粗，未获得可比较的内部区域，请降低体素尺寸")

            info = {
                "sha256": sha256(content).hexdigest(),
                "stock": size.tolist(),
                "origin": origin.tolist(),
                "translation": translation.tolist(),
                "pitch": pitch,
                "shape": shape.astype(int).tolist(),
                "cad_mm3": float(part.Volume()),
                "sampled_mm3": round(int(inside.sum()) * pitch**3, 5),
                "surface": sample_points(inside & ~core, 12000),
            }
            return cls(axes, inside, core, envelope, info)
