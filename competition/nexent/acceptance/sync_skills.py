"""把竞赛领域 Skill（默认全部 6 个或指定名称）同步进 Nexent，并绑定到 process_advisor。

只做三件事，全部经 Nexent 的公开接口，不直接改数据库：

1. 刷新 MCP 工具表（`/mcp/refresh-tools` + `/tool/scan_tool`），确保 33 个 MCP 工具已入库；
2. 若目标 Skill 不存在则上传 `dist/<skill>-i18.zip` 创建，存在则更新；
3. 校验 tool_ids 与 SKILL.md 的 allowed-tools 一致，再在智能体的技能实例上启用。

运行：
    py -3.14 competition/nexent/acceptance/sync_skills.py [--skill all|manufacturing-runout-diagnosis] [--agent-id 1]

退出码 0 = 全部目标 Skill 的工具、技能、绑定三者一致。
"""

from __future__ import annotations

import argparse
import json
import sys
from contextlib import closing
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
NEXENT_DEPLOY = Path("D:/nexent-deploy")
SKILLS_ROOT = REPO_ROOT / "competition" / "nexent" / "skills"
DIST_ROOT = REPO_ROOT / "competition" / "nexent" / "dist"

sys.path.insert(0, str(NEXENT_DEPLOY))
from nexent_connection import authenticated_client  # noqa: E402


def _allowed_tools(skill_md: Path) -> list[str]:
    front = skill_md.read_text(encoding="utf-8").split("---", 2)[1]
    meta = yaml.safe_load(front)
    return meta.get("allowed-tools") or meta.get("allowed_tools") or []


def _sync_one_skill(client, skill_name: str, agent_id: int, tools: dict[str, dict]) -> dict:
    zip_path = DIST_ROOT / f"{skill_name}-i18.zip"
    skill_md = SKILLS_ROOT / skill_name / "SKILL.md"
    report: dict = {"skill": skill_name, "agent_id": agent_id}
    if not zip_path.is_file() or not skill_md.is_file():
        report["error"] = f"缺少包或源码: {zip_path.name}"
        return report

    allowed = _allowed_tools(skill_md)
    missing = [n for n in allowed if n not in tools]
    if missing:
        report["error"] = f"工具未入库：{missing}"
        return report
    report["tools_ready"] = allowed

    existing = {s["name"]: s for s in client.get("/skills").json()["skills"]}
    if skill_name in existing:
        with zip_path.open("rb") as fh:
            resp = client.put(
                f"/skills/{skill_name}/upload",
                files={"file": (zip_path.name, fh, "application/zip")},
                timeout=60,
            )
        action = "updated"
    else:
        with zip_path.open("rb") as fh:
            resp = client.post(
                "/skills/upload",
                files={"file": (zip_path.name, fh, "application/zip")},
                timeout=60,
            )
        action = "created"
    resp.raise_for_status()
    report["skill_action"] = action

    skills = {s["name"]: s for s in client.get("/skills").json()["skills"]}
    if skill_name not in skills:
        report["error"] = "上传后技能仍不存在"
        return report
    skill_id = skills[skill_name]["skill_id"]
    report["skill_id"] = skill_id

    detail = client.get(f"/skills/{skill_id}").json()
    expected = {tools[n]["tool_id"] for n in allowed}
    actual = set(detail.get("tool_ids") or [])
    if actual != expected:
        client.put(f"/skills/{skill_id}", json={"tool_ids": sorted(expected)}).raise_for_status()
        detail = client.get(f"/skills/{skill_id}").json()
        actual = set(detail.get("tool_ids") or [])
    report["tool_mapping_ok"] = actual == expected
    if not report["tool_mapping_ok"]:
        report["error"] = f"工具映射不一致：expected={sorted(expected)} actual={sorted(actual)}"
        return report

    rows_resp = client.get("/skills/instance/list", params={"agent_id": agent_id, "version_no": 0})
    rows_resp.raise_for_status()
    payload = rows_resp.json()
    rows = payload if isinstance(payload, list) else payload.get("instances", payload.get("data", []))
    current = {r["skill_id"]: r.get("enabled") for r in rows}
    if skill_id in current:
        if not current[skill_id]:
            client.post(
                "/skills/instance/update",
                json={"agent_id": agent_id, "version_no": 0, "skill_id": skill_id, "enabled": True},
            ).raise_for_status()
        report["binding"] = "already_bound" if current[skill_id] else "enabled"
    else:
        client.post(
            "/skills/instance/update",
            json={"agent_id": agent_id, "version_no": 0, "skill_id": skill_id, "enabled": True},
        ).raise_for_status()
        report["binding"] = "created_and_enabled"
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent-id", type=int, default=1)
    parser.add_argument("--skill", default="all", help="目标技能名或 all（默认全部 6 个）")
    args = parser.parse_args(argv)

    targets = (
        sorted(p.name for p in SKILLS_ROOT.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())
        if args.skill == "all"
        else [args.skill]
    )
    results: list[dict] = []
    with closing(authenticated_client(NEXENT_DEPLOY, timeout=60)) as client:
        client.post("/mcp/refresh-tools", params={"mcp_id": 1}, timeout=120).raise_for_status()
        client.get("/tool/scan_tool", timeout=180).raise_for_status()
        tools = {t["name"]: t for t in client.get("/tool/list").json()}
        for name in targets:
            results.append(_sync_one_skill(client, name, args.agent_id, tools))

    ok = all("error" not in r for r in results)
    print(json.dumps({"ok": ok, "agent_id": args.agent_id, "results": results}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
