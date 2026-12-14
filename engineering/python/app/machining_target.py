"""Independent design inputs in NC coordinates. Dimensions in millimetres, stock bottom Z=0."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Coordinate = Annotated[float, Field(strict=True, allow_inf_nan=False)]
Dimension = Annotated[Coordinate, Field(gt=0)]


class TargetFeature(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    feature_id: str = Field(min_length=1, max_length=128)
    x: Coordinate
    y: Coordinate
    depth: Dimension


class Hole(TargetFeature):
    type: Literal["hole"]
    diameter: Dimension


class Pocket(TargetFeature):
    type: Literal["rect_pocket"]
    length: Dimension
    width: Dimension


class MachiningTarget(BaseModel):
    """Complete means that all intended removals, including facing, must be represented."""

    model_config = ConfigDict(extra="forbid")
    x_min: Coordinate
    y_min: Coordinate
    length: Dimension
    width: Dimension
    height: Dimension
    scope: Literal["partial", "complete"]
    features: list[Annotated[Hole | Pocket, Field(discriminator="type")]] = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def check_geometry(self) -> "MachiningTarget":
        ids = set()
        for f in self.features:
            if f.feature_id in ids:
                raise ValueError("目标特征编号重复")
            ids.add(f.feature_id)
            dx, dy = (f.diameter, f.diameter) if isinstance(f, Hole) else (f.length, f.width)
            if (
                f.depth > self.height
                or f.x - dx / 2 < self.x_min
                or f.y - dy / 2 < self.y_min
                or f.x + dx / 2 > self.x_min + self.length
                or f.y + dy / 2 > self.y_min + self.width
            ):
                raise ValueError("目标特征超出毛坯范围，请检查坐标系和尺寸")
        return self

    def includes(self, original: "MachiningTarget") -> bool:
        """A supplement can add design details, but cannot remove an existing check."""
        if self.model_dump(exclude={"scope", "features"}) != original.model_dump(exclude={"scope", "features"}):
            return False
        current = {f.feature_id: f for f in self.features}
        if original.scope == "complete" and (self.scope != "complete" or len(current) != len(original.features)):
            return False
        return all(current.get(f.feature_id) == f for f in original.features)


def target_from_part(part: dict, top: float) -> MachiningTarget | None:
    """Only import holes with a known XY datum. A drawing never implies full removal coverage."""
    dims = part.get("overall_dimensions")
    if not isinstance(dims, dict) or not {"min_x", "min_y", "length", "width"} <= dims.keys():
        return None
    features = []
    for h in part.get("holes") or []:
        if not isinstance(h, dict) or h.get("type") not in {"through_hole", "blind_hole", "through", "blind"}:
            continue
        pos = h.get("position")
        if not isinstance(pos, (list, tuple)) or len(pos) < 2:
            continue
        features.append(
            dict(
                type="hole",
                feature_id=h.get("id"),
                x=pos[0],
                y=pos[1],
                diameter=h.get("diameter"),
                depth=top if h["type"].startswith("through") else h.get("depth"),
            )
        )
    if not features:
        return None
    return MachiningTarget.model_validate(
        dict(
            x_min=dims["min_x"],
            y_min=dims["min_y"],
            length=dims["length"],
            width=dims["width"],
            height=top,
            scope="partial",
            features=features,
        )
    )
