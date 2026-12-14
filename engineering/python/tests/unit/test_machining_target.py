"""Design geometry, stock registration and volume accounting."""

import json
import numpy as np
import pytest

from app.machining_target import MachiningTarget, target_from_part
from app.cam_validation.geometry import compare_geometry
from app.gcode_generation.generator_adapter import load_operation_plan, OperationPlanLoadError

POCKET = dict(feature_id="P", type="rect_pocket", x=0, y=0, length=6, width=6, depth=4)
TARGET = dict(scope="complete", length=10, width=10, height=6, x_min=-5, y_min=-5, features=[POCKET])


def test_overlap_is_not_counted_twice():
    target = MachiningTarget.model_validate({**TARGET, "features": [POCKET, {**POCKET, "feature_id": "B"}]})
    grid = np.ones((14, 14, 10), dtype=bool)
    result = compare_geometry(grid, target, 1, 2)
    assert result["status"] == "failed"
    assert result["remaining_mm3"] == 48
    assert sum(c["remaining"] for c in result["projection"]) == 48
    assert result["features"][0]["residual_ratio"] == 1
    grid[4:10, 4:10, 4:8] = False
    assert compare_geometry(grid, target, 1, 2)["status"] == "passed"
    grid[2, 2, 2] = False
    result = compare_geometry(grid, target, 1, 2)
    assert result["overcut_mm3"] == 1
    assert result["projection"] == [dict(x=-5, y=-5, width=1, height=1, remaining=0, overcut=1)]
    assert result["overcut_samples"] == [[-4.5, -4.5, 0.5]]


@pytest.mark.parametrize(
    "bad",
    [
        dict(x=9),
        dict(width=0),
        dict(depth=True),
        dict(depth=float("inf")),
        dict(type="slot"),
        dict(extra=1),
        dict(feature_id=" "),
    ],
)
def test_bad_target(bad):
    with pytest.raises(ValueError):
        MachiningTarget.model_validate({**TARGET, "features": [{**POCKET, **bad}]})


def test_duplicate_ids():
    with pytest.raises(ValueError):
        MachiningTarget.model_validate({**TARGET, "features": [POCKET, POCKET]})


def test_partial_can_only_be_extended():
    part = dict(
        overall_dimensions=dict(length=10, width=10, min_x=-5, min_y=-5),
        holes=[dict(id="H", type="blind_hole", position=[1, 1], diameter=3, depth=4)],
    )
    partial = target_from_part(part, 6)
    assert partial and partial.scope == "partial"
    full = MachiningTarget.model_validate({**TARGET, "features": [POCKET, *partial.features]})
    assert full.includes(partial)
    assert not partial.includes(full)
    assert not full.includes(partial.model_copy(update={"length": 12}))
    assert target_from_part({}, 6) is None
    assert target_from_part({**part, "holes": [{}, {"type": "through"}]}, 6) is None


def test_operation_plan_roundtrip(tmp_path):
    op = dict(seq=1, name="p", feature_name="P", machining_method="mill", surface="A", tolerance_grade="H8")
    path = tmp_path / "op.json"
    for target in (TARGET, {}):
        path.write_text(json.dumps(dict(operations=[op], machining_target=target)), encoding="utf8")
        if target:
            assert load_operation_plan(str(path)).to_dict()["machining_target"] == TARGET
        else:
            with pytest.raises(OperationPlanLoadError):
                load_operation_plan(str(path))
