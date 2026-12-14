"""W2 全流程血缘质量码、DNC 合规放行审计链与 B2 否决案例闭环测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.agent.orchestrator import AgentOrchestrator
from app.audit.audit_log import AuditLog
from app.cam_validation.cam_store import CamTaskStore, CamValidationTask, FeatureValidationResult
from app.simulation.kinematics import load_profile
from app.cam_validation.rejection_case_store import (
    RejectionCaseStore,
    build_desensitized_case,
)
from app.core.provenance import (
    ProvenanceEvent,
    ProvenanceStore,
    extract_provenance_id,
    format_provenance_header_comment,
    inject_provenance_header,
    make_provenance_id,
)
from app.dnc.nc_gate import get_dispatch_block_reason

pytestmark = pytest.mark.unit


class TestProvenanceHelpers:
    def test_header_injection_respects_controller_comment_style_and_is_idempotent(self):
        pid = make_provenance_id("pipe_001")
        fanuc = inject_provenance_header("%\nO1000\nG01 X10. F200\nM30\n", pid, "fanuc_0i", material="45#钢")
        assert f"(PROVENANCE: {pid}" in fanuc
        assert extract_provenance_id(fanuc) == pid
        # 幂等：重复注入不产生第二行
        assert inject_provenance_header(fanuc, pid, "fanuc_0i") == fanuc

        siemens = format_provenance_header_comment(pid, "siemens_840d", material="6061-T6")
        assert siemens.startswith("; PROVENANCE: ")
        assert "(" not in siemens

    def test_provenance_store_traces_events_in_order(self, tmp_path: Path):
        store = ProvenanceStore(tmp_path / "prov.jsonl")
        store.record(ProvenanceEvent(provenance_id="prov_20261128_abc", stage="validate", status="passed", timestamp=20.0))
        store.record(ProvenanceEvent(provenance_id="prov_20261128_abc", stage="start", status="started", timestamp=10.0))
        store.record(ProvenanceEvent(provenance_id="prov_other", stage="start", status="started", timestamp=5.0))
        events = store.trace("prov_20261128_abc")
        assert [e["stage"] for e in events] == ["start", "validate"]


class TestValidatedDncAudit:
    def test_validated_dispatch_writes_hash_chain_audit_with_provenance(self, tmp_path: Path, monkeypatch):
        store = CamTaskStore()
        try:
            monkeypatch.setattr("app.audit.audit_log.get_audit_log", lambda: AuditLog(log_dir=str(tmp_path)))
            pid = make_provenance_id("case_audit")
            program = tmp_path / "audited_part.nc"
            content = inject_provenance_header("%\nO1001\nG01 X10. F200\nM30\n", pid, "fanuc_0i")
            program.write_text(content, encoding="utf-8")

            store.add_task(
                CamValidationTask(
                    task_id="cam_audit_1",
                    source_gcode_report_path="/tmp/r.json",
                    source_gcode_file_path=str(program),
                    source_gcode_sha256=hashlib.sha256(program.read_bytes()).hexdigest(),
                    controller_type="fanuc_0i",
                    status="succeeded",
                    target_machine_id="vmc_fanuc_01",
                    machine_profile_id="vmc_850",
                    machine_profile=load_profile("vmc_850").to_dict(),
                    feature_validation_results=[
                        FeatureValidationResult(
                            feature_id="F1", feature_type="hole", line_range=(1, 2),
                            review_status="confirmed", internal_check_passed=True, cam_check_passed=True,
                        )
                    ],
                    geometry_check={"status": "passed", "scope": "complete"},
                    voxel_tool_source="actual",
                    voxel_check_passed=True,
                    voxel_collision_count=0,
                    kinematics_check_passed=True,
                    kinematics_error_count=0,
                    completed_at=100.0,
                )
            )
            assert get_dispatch_block_reason(str(program), machine_id="vmc_fanuc_01") is None

            audit_file = next(tmp_path.glob("*/audit.log"))
            entries = [json.loads(line) for line in audit_file.read_text(encoding="utf-8").splitlines()]
            validated_events = [e for e in entries if e["ai_module"] == "dnc_validated_nc_dispatch"]
            assert len(validated_events) == 1
            ev = validated_events[0]
            assert ev["metadata"]["machine_id"] == "vmc_fanuc_01"
            assert ev["metadata"]["cam_task_id"] == "cam_audit_1"
            assert ev["metadata"]["provenance_id"] == pid
            assert ev["input_parameters"]["program_sha256"] == hashlib.sha256(program.read_bytes()).hexdigest()
        finally:
            store.clear()


class TestOrchestratorProvenanceAndRejectionLoop:
    @pytest.mark.asyncio
    async def test_rejection_captured_and_recalled_on_next_pipeline_with_provenance(self, tmp_path: Path):
        captured_contexts: list[dict] = []

        def _build_orch(gcode: str) -> AgentOrchestrator:
            orch = AgentOrchestrator(trace_log_dir=str(tmp_path / "traces"))

            async def _dxf(input_data, context):
                return {"status": "success", "features": [], "metadata": {}}

            async def _pu(input_data, context):
                return {"status": "success", "task_type": "milling"}

            async def _pr(input_data, context):
                captured_contexts.append(dict(context))
                return {
                    "status": "success",
                    "parameters": {"spindle_rpm": 5500.0, "feed_rate_mm_per_min": 600.0},
                    "operations": [],
                    "controller_type": input_data.get("controller_type", "fanuc_0i")
                    if isinstance(input_data, dict)
                    else "fanuc_0i",
                }

            async def _gen(input_data, context):
                return {"status": "success", "gcode": gcode, "metadata": {}, "warnings": [], "errors": []}

            orch.register_step("dxf_parse", _dxf)
            orch.register_step("process_understanding", _pu)
            orch.register_step("parameter_recommend", _pr)
            orch.register_step("gcode_generate", _gen)
            return orch

        # 第一次：缺 M30 触发安全校验拦截 → 自动沉淀脱敏否决案例 + 修复后成功 + 血缘追踪落盘
        orch1 = _build_orch("O1000\nG01 X10. F200.\n")
        res1 = await orch1.execute_pipeline(
            "dxf_to_gcode",
            {"dxf_path": "part.dxf", "material_name": "45#钢", "controller_type": "fanuc_0i"},
        )
        assert res1.success is True
        assert res1.provenance_id.startswith("prov_")
        assert res1.final_output["provenance_id"] == res1.provenance_id

        rej_store = RejectionCaseStore(tmp_path / "cam_validation" / "rejection_cases.jsonl")
        cases = rej_store.load()
        assert len(cases) == 1
        assert cases[0]["error_codes"] == ["NO_PROGRAM_END"]
        assert cases[0]["material_family"] == "45#钢"

        prov_store = ProvenanceStore(tmp_path / "lineage" / "provenance.jsonl")
        stages = [e["stage"] for e in prov_store.trace(res1.provenance_id)]
        assert "pipeline_start" in stages
        assert "gcode_generate" in stages
        assert "pipeline_complete" in stages

        # 第二次：同类材料/控制器再次运行 → 生成前自动召回历史否决案例
        orch2 = _build_orch("O1002\nG01 X15. F200.\nM30\n")
        res2 = await orch2.execute_pipeline(
            "dxf_to_gcode",
            {"dxf_path": "part2.dxf", "material_name": "45#钢", "controller_type": "fanuc_0i"},
        )
        assert res2.success is True
        assert res2.rejection_warnings_used == 1
        assert len(captured_contexts[-1]["rejection_warnings"]) == 1

    def test_build_desensitized_case_strips_sensitive_paths_and_unknown_params(self):
        case = build_desensitized_case(
            source_task_id="pipe_1",
            stage="gcode_gate",
            decision="blocked",
            severity="high",
            error_codes=["FEED_OUT_OF_RANGE"],
            evidence_summary=r"输出到 D:\客户\秘密\a.nc 失败，联系 ops@example.com",
            material_family="6061-T6",
            controller_type="gsk_980_25i",
            params={"spindle_speed_rpm": 4200, "secret_customer_id": 99999999},
        )
        assert "<path>" in case.evidence_summary
        assert "<email>" in case.evidence_summary
        assert case.params == {"spindle_speed_rpm": 4200.0}
