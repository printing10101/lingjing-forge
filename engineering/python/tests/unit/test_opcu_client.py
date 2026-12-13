"""OPC UA 客户端 IEC 62443 安全信道与重连单元测试。"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.dnc import opcu_client as opcu_mod
from app.dnc.opcu_client import OPCUAClient

pytestmark = pytest.mark.unit


class TestOPCUAClientSecurity:
    """IEC 62443 传输安全策略校验与信道配置。"""

    def test_security_policy_requires_cert_and_key_fail_closed(self, tmp_path, monkeypatch):
        monkeypatch.setattr(opcu_mod, "OPCUA_AVAILABLE", True)
        with pytest.raises(ValueError, match="client_cert_path"):
            OPCUAClient("opc.tcp://127.0.0.1:4840", security_policy="Basic256Sha256")

        cert = tmp_path / "client.der"
        cert.write_bytes(b"cert")
        with pytest.raises(FileNotFoundError, match="私钥"):
            OPCUAClient(
                "opc.tcp://127.0.0.1:4840",
                security_policy="Basic256Sha256",
                client_cert_path=str(cert),
                client_key_path=str(tmp_path / "missing.pem"),
            )

    def test_invalid_security_policy_or_mode_rejected(self, monkeypatch):
        monkeypatch.setattr(opcu_mod, "OPCUA_AVAILABLE", True)
        with pytest.raises(ValueError, match="security_policy"):
            OPCUAClient("opc.tcp://127.0.0.1:4840", security_policy="WeakPolicy")
        with pytest.raises(ValueError, match="security_mode"):
            OPCUAClient("opc.tcp://127.0.0.1:4840", security_mode="Plaintext")

    @pytest.mark.asyncio
    async def test_connect_and_reconnect_apply_tls_security_string(self, tmp_path, monkeypatch):
        monkeypatch.setattr(opcu_mod, "OPCUA_AVAILABLE", True)
        cert = tmp_path / "client.der"
        key = tmp_path / "client.pem"
        server_cert = tmp_path / "server.der"
        cert.write_bytes(b"cert")
        key.write_bytes(b"key")
        server_cert.write_bytes(b"srv")

        mock_raw_client = MagicMock()
        mock_raw_client.set_security_string = AsyncMock()
        mock_raw_client.connect = AsyncMock()
        mock_raw_client.disconnect = AsyncMock()
        mock_cls = MagicMock(return_value=mock_raw_client)

        with patch.object(opcu_mod, "_get_opcua_client_cls", return_value=mock_cls):
            client = OPCUAClient(
                "opc.tcp://127.0.0.1:4840",
                username="operator",
                password="secret",
                security_policy="Basic256Sha256",
                security_mode="SignAndEncrypt",
                client_cert_path=str(cert),
                client_key_path=str(key),
                server_cert_path=str(server_cert),
            )
            assert await client.connect(timeout=3.0) is True
            expected = f"Basic256Sha256,SignAndEncrypt,{cert},{key},{server_cert}"
            mock_raw_client.set_security_string.assert_awaited_with(expected)
            mock_raw_client.set_user.assert_called_with("operator")
            mock_raw_client.set_password.assert_called_with("secret")

            # 模拟断线触发重连，应再次应用同样的安全信道
            client.connected = False
            assert await client._reconnect_if_needed() is True
            assert mock_raw_client.set_security_string.await_count == 2

    def test_sanitize_program_name_blocks_traversal(self, monkeypatch):
        monkeypatch.setattr(opcu_mod, "OPCUA_AVAILABLE", True)
        client = OPCUAClient("opc.tcp://127.0.0.1:4840")
        assert client._sanitize_program_name("../ns=0;O1001.nc") == "ns=0O1001.nc"
        with pytest.raises(ValueError):
            client._sanitize_program_name("../..")
