"""力场重构与逐齿跳动诊断 MCP 工具模块自测。"""

from __future__ import annotations

import asyncio
import json
import math
import os
import unittest

import numpy as np


class _FakeServer:
    def __init__(self) -> None:
        self.tools: dict[str, object] = {}

    def tool(self, *, name: str, description: str = ""):
        def decorator(fn):
            self.tools[name] = fn
            return fn

        return decorator


class ForceFieldToolsTest(unittest.TestCase):
    def setUp(self) -> None:
        from mcp_server.force_field_tools import register_force_field_tools

        self.server = _FakeServer()
        register_force_field_tools(self.server)

    def _call(self, name: str, **kwargs) -> dict:
        res = asyncio.run(self.server.tools[name](**kwargs))
        return json.loads(res[0]["text"])

    def test_tools_registered_and_read_only(self) -> None:
        self.assertEqual(set(self.server.tools), {"force_field_diagnose_runout", "force_field_transfer_frf"})
        names = " ".join(self.server.tools).lower()
        for forbidden in ("approve", "reject", "dnc_send", "deploy"):
            self.assertNotIn(forbidden, names)

    def test_diagnose_runout_end_to_end(self) -> None:
        theta = np.linspace(0, 2 * math.pi, 120, endpoint=False)
        mod = 1.0 + 0.35 * np.cos(theta)
        vib = np.stack([
            mod * 10.0 * np.cos(4 * theta) + 0.5 * np.cos(theta),
            mod * 8.0 * np.sin(4 * theta) + 0.3 * np.sin(theta),
            mod * 5.0 * np.cos(4 * theta),
        ])
        out = self._call("force_field_diagnose_runout", vibration_3ch=vib.tolist())
        self.assertFalse(out.get("error", False))
        self.assertEqual(out["risk_level"], "critical")
        self.assertFalse(out["force_calibrated"])
        self.assertEqual(len(out["tooth_peaks"]), 4)

    def test_transfer_frf_end_to_end(self) -> None:
        rng = np.random.default_rng(5)
        theta = np.linspace(0, 2 * math.pi, 120, endpoint=False)
        tr_v, tr_f = [], []
        for _ in range(5):
            ph = float(rng.uniform(0, 2 * math.pi))
            fx = 60.0 + 12.0 * np.cos(4 * theta + ph) + 4.0 * np.cos(12 * theta + ph)
            fy = 40.0 + 10.0 * np.sin(4 * theta + ph) + 3.0 * np.sin(12 * theta + ph)
            fz = 20.0 + 5.0 * np.cos(4 * theta + ph)
            tr_v.append(np.stack([0.01 * (fx - fx.mean()), 0.01 * (fy - fy.mean()), 0.01 * (fz - fz.mean())]).tolist())
            tr_f.append(np.stack([fx, fy, fz]).tolist())
        out = self._call(
            "force_field_transfer_frf",
            vib_train=tr_v,
            force_train=tr_f,
            source_rpm=5000.0,
            target_rpm=9000.0,
            vib_test=tr_v[0],
            dc_norms_hat=[72.0],
            ac_rms_hat=[11.0],
        )
        self.assertFalse(out.get("error", False))
        self.assertEqual(out["target_rpm"], 9000.0)
        self.assertTrue(out["target_diagnosis"]["force_calibrated"])

    def test_invalid_payload_fails_closed(self) -> None:
        out = self._call("force_field_diagnose_runout", vibration_3ch=[])
        self.assertTrue(out["error"])

    def test_toggle_off_disables_registration(self) -> None:
        os.environ["LINGJING_MCP_FORCE_FIELD_TOOLS"] = "0"
        os.environ["LINGJING_MCP_FACTORY_TOOLS"] = "0"
        os.environ["LINGJING_MCP_CAM_TOOLS"] = "0"
        os.environ["LINGJING_MCP_GCODE_TOOLS"] = "0"
        os.environ["LINGJING_MCP_DXF_TOOLS"] = "0"
        os.environ["LINGJING_MCP_PROCESS_TOOLS"] = "0"
        os.environ["LINGJING_MCP_KNOWLEDGE_TOOLS"] = "0"
        os.environ["LINGJING_MCP_ONTOLOGY_TOOLS"] = "0"
        os.environ["LINGJING_AGENT_TOKEN"] = "x" * 32
        try:
            from mcp_server.tools import register_tools

            srv = _FakeServer()
            register_tools(srv)
            self.assertNotIn("force_field_diagnose_runout", srv.tools)
        finally:
            for k in (
                "LINGJING_MCP_FORCE_FIELD_TOOLS",
                "LINGJING_MCP_FACTORY_TOOLS",
                "LINGJING_MCP_CAM_TOOLS",
                "LINGJING_MCP_GCODE_TOOLS",
                "LINGJING_MCP_DXF_TOOLS",
                "LINGJING_MCP_PROCESS_TOOLS",
                "LINGJING_MCP_KNOWLEDGE_TOOLS",
                "LINGJING_MCP_ONTOLOGY_TOOLS",
                "LINGJING_AGENT_TOKEN",
            ):
                os.environ.pop(k, None)
