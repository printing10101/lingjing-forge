"""Compare remaining material with a union of Z-axis removal volumes."""

from typing import Any

import numpy as np

from app.machining_target import Hole, MachiningTarget


def compare_geometry(grid: np.ndarray, target: MachiningTarget, step: float, padding: float) -> dict[str, Any]:
    """Ignore a one-cell boundary band. Accumulate depth per XY column to avoid double counting."""
    axes = [(np.arange(n) + 0.5) * step - padding for n in grid.shape]
    ix, iy, iz = [
        np.flatnonzero((a >= 0) & (a <= size))
        for a, size in zip(axes, (target.length, target.width, target.height), strict=True)
    ]
    x = axes[0][ix] + target.x_min
    y = axes[1][iy] + target.y_min
    z = axes[2][iz]
    inner = np.zeros((len(x), len(y)))
    outer = np.zeros_like(inner)
    details = []
    for f in target.features:
        # Limit the work for small holes to their local bounding box.
        rx, ry = (f.diameter / 2, f.diameter / 2) if isinstance(f, Hole) else (f.length / 2, f.width / 2)
        xs = slice(x.searchsorted(f.x - rx - step), x.searchsorted(f.x + rx + step, side="right"))
        ys = slice(y.searchsorted(f.y - ry - step), y.searchsorted(f.y + ry + step, side="right"))
        dx = np.abs(x[xs, None] - f.x)
        dy = np.abs(y[None, ys] - f.y)
        if isinstance(f, Hole):
            distance = np.hypot(dx, dy) - f.diameter / 2
        else:
            distance = np.maximum(dx - f.length / 2, dy - f.width / 2)
        core = distance <= -step
        edge = distance <= step
        bottom = target.height - f.depth
        floor = bottom + step if bottom > 0 else 0
        np.maximum(inner[xs, ys], target.height - floor, out=inner[xs, ys], where=core)
        np.maximum(outer[xs, ys], f.depth + step, out=outer[xs, ys], where=edge)
        layers = iz[z >= floor]
        expected = int(core.sum()) * len(layers)
        remaining = 0
        if expected:
            area = grid[
                ix[xs.start] : ix[xs.stop - 1] + 1, iy[ys.start] : iy[ys.stop - 1] + 1, layers[0] : layers[-1] + 1
            ]
            remaining = int(np.sum(area, where=core[:, :, None]))
        status = "unresolved" if not expected else "undercut" if remaining else "passed"
        details.append(
            {
                **f.model_dump(),
                "status": status,
                "expected_voxels": expected,
                "remaining_voxels": remaining,
                "residual_ratio": remaining / expected if expected else None,
            }
        )
    missing = excess = 0
    samples = []
    # Keep XY projection bounded. Count every voxel once, including intersecting features.
    bin_x = max(1, (len(x) + 63) // 64)
    bin_y = max(1, (len(y) + 63) // 64)
    counts = np.zeros((2, 64, 64), dtype=np.int64)

    def project(mask: np.ndarray, channel: int) -> int:
        count = int(np.count_nonzero(mask))
        if count:
            reduced = np.add.reduceat(mask, np.arange(0, len(x), bin_x), axis=0)
            reduced = np.add.reduceat(reduced, np.arange(0, len(y), bin_y), axis=1)
            counts[channel, : reduced.shape[0], : reduced.shape[1]] += reduced
        return count

    for k, level in zip(iz, z, strict=True):
        layer = grid[np.ix_(ix, iy, [k])][:, :, 0]
        depth = target.height - level
        missing += project(layer & (inner > 0) & (inner >= depth), 0)
        if target.scope == "complete":
            outside = ~layer & ((outer == 0) | (outer < depth))
            hits = project(outside, 1)
            excess += hits
            if hits and len(samples) < 20:
                i, j = np.unravel_index(outside.argmax(), outside.shape)
                samples.append([float(x[i]), float(y[j]), float(level)])
    failed = any(f["status"] == "undercut" for f in details) or missing or excess
    unresolved = any(f["status"] == "unresolved" for f in details)
    status = (
        "failed" if failed else "unresolved" if unresolved else "partial" if target.scope == "partial" else "passed"
    )
    return {
        "status": status,
        "scope": target.scope,
        "features": details,
        "voxel_size_mm": step,
        "boundary_band_mm": step,
        "remaining_mm3": round(missing * step**3, 6),
        "overcut_mm3": round(excess * step**3, 6) if target.scope == "complete" else None,
        "overcut_samples": samples,
        "projection": [
            {
                "x": target.x_min + i.item() * bin_x * step,
                "y": target.y_min + j.item() * bin_y * step,
                "width": min(bin_x * step, target.length - i.item() * bin_x * step),
                "height": min(bin_y * step, target.width - j.item() * bin_y * step),
                "remaining": int(counts[0, i, j]),
                "overcut": int(counts[1, i, j]),
            }
            for i, j in zip(*np.nonzero(counts.any(axis=0)), strict=True)
        ],
    }
