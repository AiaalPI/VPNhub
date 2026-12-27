"""Only local fixtures. Never contact a real recipient or heartbeat URL."""
import importlib.util
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
import types
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1] / "configs" / "kuma"
spec = importlib.util.spec_from_file_location("pulse", BASE / "pulse.py")
pulse = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pulse)


def test_reports_grace():
    for hhmm, expected in (("06:59","26T21"),("07:14","26T21"),("07:15","27T07"),
                           ("21:14","27T07"),("21:15","27T21"),("00:02","26T21")):
        now = datetime.fromisoformat("2026-12-27T" + hhmm + ":00+09:00")
        assert pulse.report_due(now.timestamp()) == "report:2026-12-" + expected + ":00:00+09:00"


def test_failed_checks_never_signal_or_log_credentials(capsys):
    def broken():
        raise ValueError("private")
    with patch.object(pulse, "send") as send:
        for probe in (broken, lambda: False):
            assert not pulse.run_one("test", probe, "private")
        send.assert_not_called()
        send.return_value = True
        assert pulse.run_one("test", lambda: True, "private")
        send.assert_called_once_with("private")
    assert "private" not in capsys.readouterr().err


def test_scoped_tokens(tmp_path):
    folder = tmp_path / "secret"
    for _ in range(2):
        subprocess.run([sys.executable,str(BASE/"settings.py"),"--smoke-dir",str(folder)],check=True)
    distinct = set()
    for role, checks in pulse.ROLE_KEYS.items():
        path = folder / (role + ".json")
        data = json.loads(path.read_text())
        assert not path.stat().st_mode & 0o077
        assert set(data) == {"role","tokens"} and data["role"] == role
        assert set(data["tokens"]) == checks == set(pulse.checks(role, 123))
        distinct.update(data["tokens"].values())
    assert len(distinct) == 8


def test_tls_no_redirect_or_false_success():
    with patch.object(pulse.http.client, "HTTPSConnection") as conn:
        result = conn.return_value.getresponse.return_value
        for code, body, expected in [(200,b'{"ok":true}',True),(302,b'{"ok":true}',False),
                                     (200,b'{"ok":false}',False),(500,b'{}',False)]:
            result.status, result.read.return_value = code, body
            assert pulse.send("dummy") == expected
        conn.return_value.request.assert_called_with("POST","/api/push/dummy",body=b"")


def test_stale_host_readings():
    for checked, expected in ((1000, True), (880,False),(1001,False)):
        with patch.object(Path, "read_text", return_value=json.dumps(
                dict(listening=True, active=0, at=checked))):
            assert pulse.sensor(1000) == expected
    for size,mtime,expected in [(1,1000,True),(0,1000,False),(1,1001,False),(1,1000-26*3600,False)]:
        with patch.object(Path, "stat", return_value=types.SimpleNamespace(st_size=size, st_mtime=mtime)):
            assert pulse.backup(1000) == expected
