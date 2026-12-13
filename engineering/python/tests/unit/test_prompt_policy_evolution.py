"""Prompt Policy Bridge 与离线自进化因果重放测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

import app.evolution.loop as loop_mod
from app.ai.prompts import (
    ORCHESTRATOR_GCODE_REPAIR_SYSTEM_ID,
    get_prompt_registry,
    parse_repair_policy,
    reset_prompt_registry,
    resolve_active_repair_policy,
)
from app.config.gcode_generation import GCodeGenerationConfig
from app.evolution.loop import EvolutionEngine
from app.gcode_generation.failure_case_store import (
    FailureCase,
    FailureCaseStore,
    reset_failure_case_store,
)
from app.gcode_generation.gcode_store import GCodeGenerationTaskStatus, get_task_store
from app.gcode_generation.pipeline import GCodeGenerationPipeline
from app.gcode_generation.replay_harness import gate_replay_for_evolution


class _BrokenLLM:
    async def chat_completion(self, *args, **kwargs):
        raise RuntimeError("offline")


@pytest.fixture(autouse=True)
def _iso(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("PROMPT_VERSIONS_STORE", str(tmp_path / "pv.json"))
    monkeypatch.setenv("FAILURE_CASES_DB", str(tmp_path / "fc.db"))
    monkeypatch.setattr(loop_mod, "_report_dir", lambda: tmp_path / "reports")
    reset_prompt_registry()
    reset_failure_case_store()
    get_task_store().clear()
    yield
    reset_prompt_registry()
    reset_failure_case_store()
    get_task_store().clear()


def test_parse_repair_policy_and_clamping() -> None:
    p_default = parse_repair_policy("plain text without policy block")
    assert p_default.stepdown_recovery is True
    assert p_default.stepdown_margin == 0.95
    assert p_default.max_recovery_layers == 6
    assert p_default.source == "default"

    p_custom = parse_repair_policy(
        "rule body [POLICY: stepdown_recovery=false; stepdown_margin=0.88; max_recovery_layers=4]"
    )
    assert p_custom.stepdown_recovery is False
    assert p_custom.stepdown_margin == 0.88
    assert p_custom.max_recovery_layers == 4
    assert p_custom.source == "prompt_policy_block"

    # 越界数值应保持安全默认值
    p_oob = parse_repair_policy("[POLICY: stepdown_margin=5.0; max_recovery_layers=99]")
    assert p_oob.stepdown_margin == 0.95
    assert p_oob.max_recovery_layers == 6


@pytest.mark.asyncio
async def test_prompt_policy_causally_controls_stepdown_recovery(tmp_path: Path) -> None:
    """激活的 Prompt 策略直接决定超限铣削特征的 Z 分层恢复开关与安全余量系数。"""
    from types import SimpleNamespace
    from unittest.mock import MagicMock, patch
    from app.chatter_prediction._types import FeatureChatterResult
    from app.gcode_generation.gcode_store import FeatureGCodeResult, GCodeGenerationTask
    from app.gcode_generation.generator_adapter import OperationPlan
    from app.process_planning.gcode_generator import GCodeResult

    seen_stepdowns: list[float | None] = []

    class _PolicyAwareAdapter:
        def adapt(self, **kwargs):
            ms = kwargs.get("max_stepdown")
            seen_stepdowns.append(ms)
            if ms is None:
                br = GCodeResult(program_text="O1001\nM30\n", controller_type="fanuc_0i", total_lines=2, errors=[
                    "特征 f1(plane) 颤振预测结果为不稳定（axial_depth=5.1mm, limit_depth=5.0mm, method=analytical），禁止生成 G 代码。"
                ])
                fg = FeatureGCodeResult(
                    feature_id="f1", feature_type="plane", material_id="steel_45",
                    spindle_rpm=1800.0, axial_depth_mm=5.1, limit_depth_mm=5.0, stable=False, safety_margin_ratio=1.02,
                )
                return br, [fg]
            br = GCodeResult(program_text="O1001\nM30\n", controller_type="fanuc_0i", total_lines=2)
            fg = FeatureGCodeResult(
                feature_id="f1", feature_type="plane", material_id="steel_45",
                spindle_rpm=1800.0, axial_depth_mm=5.1, limit_depth_mm=5.0, stable=True, safety_margin_ratio=0.9,
            )
            return br, [fg]

    def _run_with_task_id(tid: str):
        task = GCodeGenerationTask(
            task_id=tid,
            source_chatter_report_path=str(tmp_path / "chatter.json"),
            source_operation_plan_path=str(tmp_path / "plan.json"),
            controller_type="fanuc_0i",
            material_name="45#钢",
            workspace_dir=str(tmp_path / tid),
        )
        (tmp_path / tid).mkdir(parents=True, exist_ok=True)
        get_task_store().add_task(task)
        loader = MagicMock()
        loader.load.return_value = SimpleNamespace(
            task_id="ch-1", task_status="succeeded", material_id="steel_45",
            prediction_method="analytical", total_features=1, stable_features=0, unstable_features=1,
            pending_calibration=False,
            feature_results=[FeatureChatterResult(
                feature_id="f1", feature_type="plane", material_id="steel_45",
                spindle_rpm=1800.0, axial_depth_mm=5.1, limit_depth_mm=5.0, stable=False,
                stability_margin=-0.02, method="analytical", ltc_active=False, confidence=0.9,
            )],
        )
        p = GCodeGenerationPipeline(
            cfg=GCodeGenerationConfig(output_dir=str(tmp_path / "out")),
            adapter=_PolicyAwareAdapter(),
        )
        p._loader = loader
        return p

    with patch("app.gcode_generation.pipeline.load_operation_plan", return_value=OperationPlan()):
        # v1 默认开启 stepdown_recovery=True, margin=0.95 -> max_stepdown=4.75
        r1 = await _run_with_task_id("gc-v1").run_pipeline("gc-v1")
        assert r1.status == GCodeGenerationTaskStatus.GENERATED.value
        assert seen_stepdowns[-1] == pytest.approx(4.75)

        # v2 策略收紧安全余量到 0.90 -> max_stepdown=4.50
        get_prompt_registry().register(
            ORCHESTRATOR_GCODE_REPAIR_SYSTEM_ID,
            2,
            "保守分层 [POLICY: stepdown_recovery=true; stepdown_margin=0.90]",
            "tighter safety margin",
        )
        r2 = await _run_with_task_id("gc-v2").run_pipeline("gc-v2")
        assert r2.status == GCodeGenerationTaskStatus.GENERATED.value
        assert seen_stepdowns[-1] == pytest.approx(4.50)

        # v3 关闭恢复 -> 跳过降参重试直接 FAILED
        get_prompt_registry().register(
            ORCHESTRATOR_GCODE_REPAIR_SYSTEM_ID,
            3,
            "禁用恢复 [POLICY: stepdown_recovery=false]",
            "degraded policy",
        )
        assert resolve_active_repair_policy().stepdown_recovery is False
        calls_before = len(seen_stepdowns)
        r3 = await _run_with_task_id("gc-v3").run_pipeline("gc-v3")
        assert r3.status == GCodeGenerationTaskStatus.FAILED.value
        assert len(seen_stepdowns) == calls_before + 1


@pytest.mark.asyncio
async def test_rule_fallback_proposal_when_llm_offline() -> None:
    store = FailureCaseStore()
    store.record(FailureCase(task_id="f-1", outcome="failure", source="gcode_repair", error_codes=["UNSTABLE_FEATURES"]))
    engine = EvolutionEngine(llm_client=_BrokenLLM())

    # 默认行为保持 fail-closed，与旧契约一致
    strict_res = await engine.propose(allow_rule_fallback=False)
    assert strict_res.ok is False and "LLM 不可用" in strict_res.error

    # 启用规则策略兜底后可离线生成带 [POLICY:] 指令的候选版本
    res = await engine.run_loop(allow_rule_fallback=True)
    assert res.ok is True
    assert res.proposal is not None
    assert res.proposal["version"] == 2
    assert "rule_fallback" in res.proposal["rationale"]


def test_gate_replay_includes_eval_summary_and_policy(tmp_path: Path) -> None:
    gate = gate_replay_for_evolution(work_root=tmp_path / "gate_work")
    assert gate["passed"] is True
    assert gate["prompt_version"] == 1
    assert gate["policy"]["stepdown_recovery"] is True
    assert gate["eval_summary"]["scored_programs"] >= 1
    assert len(gate["per_case"]) == 10
