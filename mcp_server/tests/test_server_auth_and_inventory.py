"""MCP 网关鉴权中间件、fail-closed 暴露守卫与 33 工具清单自测。"""

from __future__ import annotations

import asyncio
import os
import unittest
from unittest.mock import patch


class MCPServerAuthAndInventoryTest(unittest.TestCase):
    def test_ingress_auth_middleware_accepts_bearer_and_bare_token(self) -> None:
        from mcp_server.server import _IngressAuthMiddleware

        captured: list[tuple[int, bytes]] = []

        async def _downstream(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        mw = _IngressAuthMiddleware(_downstream, "super-secret-ingress-token-32bytes")

        async def _call(auth_header: bytes | None) -> tuple[int, bytes]:
            status_box = [0]
            body_chunks: list[bytes] = []
            headers = [] if auth_header is None else [(b"authorization", auth_header)]

            async def _recv():
                return {"type": "http.request", "body": b"", "more_body": False}

            async def _send(msg):
                if msg["type"] == "http.response.start":
                    status_box[0] = msg["status"]
                elif msg["type"] == "http.response.body":
                    body_chunks.append(msg.get("body", b""))

            await mw({"type": "http", "headers": headers}, _recv, _send)
            return status_box[0], b"".join(body_chunks)

        # 缺失与错误 token 一律 401 fail-closed
        s_missing, _ = asyncio.run(_call(None))
        s_wrong, _ = asyncio.run(_call(b"Bearer wrong-token"))
        self.assertEqual(s_missing, 401)
        self.assertEqual(s_wrong, 401)

        # 标准 Bearer 与 Nexent 裸 token 均放行
        s_bearer, b_bearer = asyncio.run(_call(b"Bearer super-secret-ingress-token-32bytes"))
        s_bare, b_bare = asyncio.run(_call(b"super-secret-ingress-token-32bytes"))
        self.assertEqual((s_bearer, b_bearer), (200, b"ok"))
        self.assertEqual((s_bare, b_bare), (200, b"ok"))
        _ = captured

    def test_run_http_remote_exposure_fails_closed(self) -> None:
        from mcp_server.server import run_http

        with patch.dict(os.environ, {"LNN_MCP_ALLOW_REMOTE": "", "LINGJING_MCP_INGRESS_TOKEN": ""}, clear=False):
            with self.assertRaises(RuntimeError):
                asyncio.run(run_http(host="0.0.0.0", port=8080))

        with patch.dict(
            os.environ,
            {"LNN_MCP_ALLOW_REMOTE": "1", "LINGJING_MCP_INGRESS_TOKEN": "", "LINGJING_MCP_DEV": ""},
            clear=False,
        ):
            with self.assertRaises(RuntimeError):
                asyncio.run(run_http(host="0.0.0.0", port=8080))

    def test_fastmcp_registers_exact_33_tools(self) -> None:
        from mcp.server.fastmcp import FastMCP
        from mcp_server.tools import register_tools

        with patch.dict(
            os.environ,
            {
                "LINGJING_MCP_FACTORY_TOOLS": "1",
                "LINGJING_MCP_KNOWLEDGE_TOOLS": "1",
                "LINGJING_MCP_ONTOLOGY_TOOLS": "1",
                "LINGJING_MCP_FORCE_FIELD_TOOLS": "1",
            },
            clear=False,
        ):
            srv = FastMCP("test-inventory")
            register_tools(srv)
            tools = asyncio.run(srv.list_tools())
            names = {t.name for t in tools}
            self.assertEqual(len(names), 33)
            self.assertIn("force_field_diagnose_runout", names)
            self.assertIn("force_field_transfer_frf", names)
            self.assertIn("cam_propose_ontology_extension", names)
            self.assertIn("factory_run_cycle", names)
            self.assertIn("cnc_mill_01_read_status", names)
            self.assertIn("vib_sensor_01_read_status", names)
