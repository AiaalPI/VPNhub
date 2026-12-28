"""No network or real client credentials."""
import importlib.util
import json
from pathlib import Path
import subprocess
from unittest.mock import patch, Mock

import pytest

MODULE = Path(__file__).resolve().parents[1] / "configs" / "ru1" / "probe.py"
spec = importlib.util.spec_from_file_location("probe", MODULE)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
HOST = {"role": "host", "token": "b" * 32}
VPN = {"role": "vpn", "token": "a" * 32, "exit_ipv4": "1.1.1.1",
       "outbound": {"protocol": "vless", "settings": {"vnext": [{"users": [{}]}]}}}


def test_host_has_no_dependency_on_vpn():
    with patch.object(probe, "pulse", return_value=True) as send, patch.object(probe, "local_client") as start:
        probe.run("host", HOST)
        send.assert_called_once_with(HOST["token"])
        start.assert_not_called()


@pytest.mark.parametrize("role,cfg", [
    ("host", VPN), ("vpn", HOST), ("host", {**HOST, "outbound": {}}),
    ("vpn", {**VPN, "token": "/wrong"}), ("vpn", {**VPN, "exit_ipv4": "127.0.0.1"}),
    ("vpn", {**VPN, "outbound": {"protocol": "freedom"}})
])
def test_mixed_or_invalid_input_never_signals(role, cfg):
    with patch.object(probe, "pulse") as send, pytest.raises(ValueError):
        probe.run(role, cfg)
    send.assert_not_called()


@pytest.mark.parametrize("data", [b"1.1.1.1\n302", b"error\n200", b"", b"8.8.8.8\n200",
                                  subprocess.TimeoutExpired("curl", 15)])
def test_wrong_ip_bad_status_or_timeout(data):
    with patch.object(probe, "local_client") as client, patch.object(probe, "pulse") as send, \
            patch.object(probe.subprocess, "run") as curl, pytest.raises(RuntimeError):
        client.return_value.__enter__.return_value = 10801
        if isinstance(data, bytes):
            curl.return_value.stdout = data
        else:
            curl.side_effect = data
        probe.run("vpn", VPN)
    send.assert_not_called()
    if data == b"8.8.8.8\n200":
        assert curl.call_count == 1


def test_fallback_verified_https_and_local_proxy(capsys):
    with patch.object(probe, "local_client") as client, patch.object(probe, "pulse") as send, \
            patch.object(probe.subprocess, "run") as curl:
        client.return_value.__enter__.return_value = 10801
        curl.side_effect = [subprocess.CalledProcessError(6, "curl"), Mock(stdout=b"1.1.1.1\n\n200")]
        probe.run("vpn", VPN)
        send.assert_called_once_with(VPN["token"])
        assert curl.call_count == 2
        for call, url in zip(curl.call_args_list, probe.CHECKS):
            args = call.args[0]
            assert args[-1] == url and url.startswith("https://")
            assert "socks5h://127.0.0.1:10801" in args
            assert "-k" not in args and "-L" not in args and call.kwargs["env"] == {}
    out = capsys.readouterr().out
    assert "HTTPS ms=" in out and VPN["token"] not in out


def test_client_cleanup_on_failure():
    with patch.object(probe.subprocess, "Popen") as start, patch.object(probe.socket, "socket") as sock, \
            patch.object(probe.socket, "create_connection"), pytest.raises(RuntimeError, match="timeout"):
        sock.return_value.__enter__.return_value.getsockname.return_value = ("127.0.0.1", 10801)
        start.return_value.poll.return_value = None
        with probe.local_client(VPN["outbound"]):
            path = Path(start.call_args.args[0][-1])
            config = json.loads(path.read_text())
            assert config["outbounds"] == [VPN["outbound"]]
            assert config["inbounds"][0]["listen"] == "127.0.0.1"
            raise RuntimeError("timeout")
    start.return_value.terminate.assert_called_once()
    assert not path.exists()


def test_no_credentials_in_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    (tmp_path / "check.json").write_text(json.dumps(HOST))
    monkeypatch.setattr(probe.sys, "argv", ["probe", "host"])
    with patch.object(probe, "pulse", side_effect=ValueError(HOST["token"])):
        assert probe.main() == 1
    assert HOST["token"] not in str(capsys.readouterr())


def test_heartbeat_needs_positive_response():
    with patch.object(probe.http.client, "HTTPSConnection") as conn:
        reply = conn.return_value.getresponse.return_value
        for status, body, expected in [(200, b'{"ok":true}', True), (302, b"", False),
                                       (200, b'{"ok":false}', False)]:
            reply.status = status
            reply.read.return_value = body
            assert probe.pulse(HOST["token"]) is expected
        conn.return_value.close.assert_called()
