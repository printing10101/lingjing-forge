"""动态本体治理、国标日期审计与无编码器力场诊断 API 集成测试。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import force_field as force_field_api
from app.api.v1 import knowledge_graph as kg_api


@pytest.fixture()
def gov_client(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("LINGJING_ONTOLOGY_DB", str(tmp_path / "ontology.sqlite"))
    app = FastAPI()
    app.include_router(kg_api.router)
    app.include_router(force_field_api.router)
    user_box = {"username": "engineer_wang", "role": "engineer"}
    app.dependency_overrides[kg_api.get_current_user] = lambda: user_box
    with TestClient(app) as client:
        yield client, user_box


class TestOntologyAndStandardsAPI:
    def test_scan_approve_and_reject_ontology_proposals(self, gov_client) -> None:
        client, user_box = gov_client

        # 1. 初始注册表包含固定本体
        reg0 = client.get("/knowledge-graph/ontology/registry")
        assert reg0.status_code == 200
        assert "Material" in reg0.json()["active"]["entity_types"]
        assert "fixture_clamp_force" not in reg0.json()["active"]["property_keys"]

        # 2. 扫描知识候选 -> 产出 pending 提案，不自动生效
        scan_resp = client.post(
            "/knowledge-graph/ontology/proposals/scan",
            json={
                "source_id": "cand-001",
                "candidate": {
                    "entity_types": ["CoolantPump"],
                    "parameters": {"fixture_clamp_force": 1200},
                    "conditions": {"hardness": 25},
                },
            },
        )
        assert scan_resp.status_code == 200
        assert scan_resp.json()["detected"] == 3

        pending_resp = client.get("/knowledge-graph/ontology/proposals?status=pending")
        assert pending_resp.status_code == 200
        proposals = pending_resp.json()["proposals"]
        assert len(proposals) == 3
        by_name = {p["name"]: p["proposal_id"] for p in proposals}

        # 3. 非工程师/管理员禁止审批（403）
        user_box.update({"username": "op1", "role": "operator"})
        forbid = client.post(f"/knowledge-graph/ontology/proposals/{by_name['CoolantPump']}/approve")
        assert forbid.status_code == 403

        # 4. 切回工程师身份批准 CoolantPump、拒绝 hardness
        user_box.update({"username": "engineer_wang", "role": "engineer"})
        appr = client.post(f"/knowledge-graph/ontology/proposals/{by_name['CoolantPump']}/approve")
        assert appr.status_code == 200
        assert appr.json()["proposal"]["status"] == "approved"
        assert appr.json()["proposal"]["reviewer"] == "engineer_wang"

        rej = client.post(
            f"/knowledge-graph/ontology/proposals/{by_name['hardness']}/reject",
            json={"reason": "与标准键 hardness_hrc 重复"},
        )
        assert rej.status_code == 200
        assert rej.json()["proposal"]["status"] == "rejected"

        # 5. 注册表仅包含已批准的新类型
        reg1 = client.get("/knowledge-graph/ontology/registry").json()
        assert "CoolantPump" in reg1["approved"]["entity_types"]
        assert "hardness" not in reg1["active"]["property_keys"]

    def test_date_aware_standards_audit(self, gov_client) -> None:
        client, _ = gov_client
        early = client.get("/knowledge-graph/standards/audit?as_of=2026-07-01")
        assert early.status_code == 200
        early_data = early.json()
        assert early_data["as_of"] == "2026-07-01"
        early_states = {r["rule_id"]: r["state"] for r in early_data["results"]}

        current = client.get("/knowledge-graph/standards/audit?as_of=2026-11-26")
        assert current.status_code == 200
        curr_data = current.json()
        assert curr_data["counts"]["total"] >= 4
        curr_states = {r["rule_id"]: r["state"] for r in curr_data["results"]}
        # 无论规则 ID 如何映射，所有输出绝不允许虚假宣称符合国标条款
        assert all(r["may_claim_compliance"] is False for r in curr_data["results"])
        assert early_states != curr_states or curr_data["counts"]["blocked"] >= 1


class TestForceFieldAPI:
    def test_diagnose_runout_demo_and_honesty_boundary(self, gov_client) -> None:
        client, _ = gov_client
        resp = client.post(
            "/api/v1/force-field/diagnose-runout",
            json={"sample_demo": True, "demo_runout_overload": 0.65, "n_teeth": 4},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["force_calibrated"] is False
        assert data["calibration_mode"] == "uncalibrated_vibration_envelope"
        assert len(data["tooth_peaks"]) == 4
        assert data["imbalance_ratio"] > 0.1

    def test_transfer_frf_demo_calibrated_mode(self, gov_client) -> None:
        client, _ = gov_client
        resp = client.post(
            "/api/v1/force-field/transfer-frf",
            json={
                "sample_demo": True,
                "source_rpm": 2250,
                "target_rpm": 3600,
                "demo_runout_overload": 0.5,
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["source_rpm"] == 2250.0
        assert data["target_rpm"] == 3600.0
        diag = data["target_diagnosis"]
        assert diag["force_calibrated"] is True
        assert diag["calibration_mode"] == "calibrated_frf"
        assert len(diag["tooth_peaks"]) == 4
