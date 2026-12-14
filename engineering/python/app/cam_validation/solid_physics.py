"""Advisory block averages based on the first removal of each stock voxel."""

import math
from typing import Annotated

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.simulation.cutting_force.kienzle import DEFAULT_MATERIAL_COEFFICIENTS, compute_specific_cutting_force

Positive = Annotated[float, Field(ge=0.0001, le=1e8)]


class Physics(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    material: str
    teeth: int = Field(ge=1, le=100)
    rpm: Positive | None = None
    available_kw: Positive
    torque_nm: Positive | None = None
    stiffness_n_um: Positive | None = None
    deflection_um: Positive | None = None
    band_low_hz: Positive | None = None
    band_high_hz: Positive | None = None
    life_m: Positive | None = None

    @model_validator(mode="after")
    def check(self):
        if self.material not in DEFAULT_MATERIAL_COEFFICIENTS:
            raise ValueError("材料无对应系数")
        if self.deflection_um and not self.stiffness_n_um:
            raise ValueError("未提供等效刚度")
        if (self.band_low_hz or self.band_high_hz) and not (
            self.band_low_hz and self.band_high_hz and self.band_low_hz <= self.band_high_hz
        ):
            raise ValueError("频带不完整或顺序错误")
        return self


def predict(config: Physics, owner, pitch, blocks):
    coeff = DEFAULT_MATERIAL_COEFFICIENTS[config.material]
    counts = np.bincount(owner.ravel(), minlength=15001)
    rows = []
    usage = {}
    missing = []
    flags = []
    for rec, diameter, length in blocks:
        n = int(counts[rec.line_no])
        if not n:
            continue
        key = f"T{rec.tool}" if rec.tool is not None else "默认"
        usage[key] = usage.get(key, 0.0) + length / 1000
        rpm = rec.spindle_rpm if rec.spindle_rpm is not None else config.rpm
        if rec.spindle_stopped or not rpm or rpm < 0.0001 or not rec.feed or rec.feed < 0.0001 or length < 1e-8:
            missing.append(rec.line_no)
            continue
        volume = n * pitch**3
        # Nominal feed time, excluding acceleration and controller pauses.
        seconds = length * 60 / rec.feed
        fz = rec.feed / (rpm * config.teeth)
        kc = compute_specific_cutting_force(coeff["kc1_1"], coeff["mc"], fz)
        kw = kc * volume / seconds / 1e6
        torque = kw * 1000 * 60 / (2 * math.pi * rpm)
        force = torque * 2000 / diameter
        shift = force / config.stiffness_n_um if config.stiffness_n_um else None
        hz = rpm * config.teeth / 60
        issues = []
        if kw > config.available_kw:
            issues.append("功率")
        if config.torque_nm and torque > config.torque_nm:
            issues.append("扭矩")
        if config.deflection_um and shift > config.deflection_um:
            issues.append("位移")
        if config.band_low_hz and config.band_low_hz <= hz <= config.band_high_hz:
            issues.append("齿通过频率")
        if issues:
            flags.append(rec.line_no)
        rows.append(
            dict(
                line=rec.line_no,
                tool=key,
                diameter=diameter,
                rpm=rpm,
                rpm_source="S" if rec.spindle_rpm is not None else "input",
                feed=rec.feed,
                fz_mm=fz,
                volume_mm3=volume,
                seconds=seconds,
                kw=kw,
                load_pct=kw / config.available_kw * 100,
                torque_nm=torque,
                force_n=force,
                deflection_um=shift,
                tooth_hz=hz,
                issues=issues,
            )
        )
    life = {k: v / config.life_m * 100 for k, v in usage.items()} if config.life_m else {}
    complete = bool(rows) and not missing
    return dict(
        model="voxel-kienzle-v1",
        coefficients=coeff,
        rows=rows,
        missing_lines=missing,
        complete=complete,
        review=not complete or bool(flags) or any(v >= 100 for v in life.values()),
        flagged_lines=flags,
        engaged_block_m=usage,
        life_pct=life,
        energy_wh=sum(r["kw"] * r["seconds"] for r in rows) / 3.6 if complete else None,
        max_kw=max((r["kw"] for r in rows), default=None),
    )
