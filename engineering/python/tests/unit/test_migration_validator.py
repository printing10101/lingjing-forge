"""B3 工艺迁移验证器测试。"""

from __future__ import annotations

import pytest

from app.postprocessor.migration_validator import (
    DEFAULT_TOL_MM,
    compare_programs,
    render_checklist,
)

pytestmark = pytest.mark.unit

PROGRAM = """%
O1000
G21 G90 G17
G00 X10. Y10. Z80.
M03 S1800
G01 Z5. F200
G01 X40. F200
G00 Z80.
G00 X60. Y20.
G83 X60. Y20. Z-3. R5. Q3. F120
G80
G00 Z80.
M30
%
"""


def test_identical_programs_pass():
    report = compare_programs(PROGRAM, PROGRAM)
    assert report["passed"] is True
    assert report["tol_mm"] == DEFAULT_TOL_MM
    assert report["summary"]["failed"] == []


def test_feed_change_is_functional_failure():
    changed = PROGRAM.replace("F200", "F250")
    report = compare_programs(PROGRAM, changed)
    assert report["passed"] is False
    assert "feed_rates" in report["summary"]["failed"]


def test_endpoint_shift_is_functional_failure():
    changed = PROGRAM.replace("G01 X40. F200", "G01 X42. F200")
    report = compare_programs(PROGRAM, changed)
    assert report["passed"] is False
    assert "cutting_endpoint_deviation" in report["summary"]["failed"]


def test_missing_drill_cycle_fails():
    changed = PROGRAM.replace("G83 X60. Y20. Z-3. R5. Q3. F120\n", "")
    report = compare_programs(PROGRAM, changed)
    assert report["passed"] is False
    assert "drill_cycles" in report["summary"]["failed"]


def test_dialect_difference_only_warns():
    changed = PROGRAM.replace("M30", "G30\nM30")
    report = compare_programs(PROGRAM, changed)
    assert report["passed"] is True
    assert "dialect_codes" in report["summary"]["warned"]


def test_rapid_topology_difference_is_warning_not_failure():
    changed = PROGRAM.replace("G00 X10. Y10. Z80.", "G00 X0. Y0. Z80.\nG00 X10. Y10. Z80.")
    report = compare_programs(PROGRAM, changed)
    assert report["passed"] is True
    assert "total_segments" in report["summary"]["warned"]


def test_render_checklist_contains_verdict_and_caveat():
    report = compare_programs(PROGRAM, PROGRAM)
    markdown = render_checklist(report, source="fanuc_0i", target="gsk_980_25i")
    assert "# 工艺迁移验证清单：fanuc_0i → gsk_980_25i" in markdown
    assert "结论：PASS" in markdown
    assert "不替代空运行与首件试切" in markdown


def test_invalid_tolerance_rejected():
    with pytest.raises(ValueError):
        compare_programs(PROGRAM, PROGRAM, tol_mm=0)


COMPENSATION_PROGRAM = """%
O2000
G21 G17 G40 G49 G80 G90
T01 M06
G54 G00 X0. Y0. S2000 M03
G43 Z50. H01 M08
G41 D01 G01 X10. Y10. F300
G01 X40. F300
G40 G01 X0. Y0. F300
G98 G76 X20. Y20. Z-10. R2. Q0.5 F120
G80
G49
M30
%
"""


def test_layered_state_events_pass_when_equivalent():
    report = compare_programs(COMPENSATION_PROGRAM, COMPENSATION_PROGRAM)
    assert report["passed"] is True
    assert report["state_events"]["source"]["tool_changes"] == [1]
    assert report["state_events"]["source"]["wcs_codes"] == ["G54"]
    assert report["state_events"]["source"]["relief_cycles"] == 1


def test_length_comp_timing_shift_fails():
    # 将 G43 H01 推迟到首次切削之后，模拟刀补时机错位
    shifted = COMPENSATION_PROGRAM.replace("G43 Z50. H01 M08\n", "").replace(
        "G01 X40. F300\n", "G43 Z50. H01 M08\nG01 X40. F300\n"
    )
    report = compare_programs(COMPENSATION_PROGRAM, shifted)
    assert report["passed"] is False
    assert "length_comp_sequence" in report["summary"]["failed"]


def test_radius_comp_side_or_cancel_mismatch_fails():
    swapped = COMPENSATION_PROGRAM.replace("G41 D01", "G42 D01")
    report = compare_programs(COMPENSATION_PROGRAM, swapped)
    assert report["passed"] is False
    assert "radius_comp_sequence" in report["summary"]["failed"]

    uncancelled = COMPENSATION_PROGRAM.replace("G40 G01 X0. Y0. F300", "G01 X0. Y0. F300")
    report_uncancelled = compare_programs(COMPENSATION_PROGRAM, uncancelled)
    assert report_uncancelled["passed"] is False
    assert "radius_comp_sequence" in report_uncancelled["summary"]["failed"]


def test_tool_change_and_relief_mismatch_fail():
    wrong_tool = COMPENSATION_PROGRAM.replace("T01 M06", "T02 M06")
    report_tool = compare_programs(COMPENSATION_PROGRAM, wrong_tool)
    assert report_tool["passed"] is False
    assert "tool_change_sequence" in report_tool["summary"]["failed"]

    wrong_retract = COMPENSATION_PROGRAM.replace("G98 G76", "G99 G76")
    report_retract = compare_programs(COMPENSATION_PROGRAM, wrong_retract)
    assert report_retract["passed"] is False
    assert "retract_and_relief_modes" in report_retract["summary"]["failed"]
