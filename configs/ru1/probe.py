"""One isolated RU1 measurement. Secrets are supplied only via systemd credentials."""
from contextlib import contextmanager
import http.client
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time

CHECKS = ("https://api.ipify.org/", "https://ipv4.icanhazip.com/")
XRAY = "/usr/local/bin/xray"


def pulse(token):
    conn = http.client.HTTPSConnection("monitor.kynnet.space", timeout=8)
    try:
        conn.request("POST", "/api/push/" + token, body=b"")
        reply = conn.getresponse()
        return reply.status == 200 and json.loads(reply.read(2048)).get("ok") is True
    finally:
        conn.close()


def validate(role, cfg):
    if role not in ("host", "vpn") or cfg["role"] != role:
        raise ValueError("role")
    if not re.fullmatch("[0-9a-f]{32}", cfg["token"]):
        raise ValueError("token")
    if role == "host":
        if set(cfg) != {"role", "token"}:
            raise ValueError("unexpected host credential")
        return
    if not IPv4Address(cfg["exit_ipv4"]).is_global:
        raise ValueError("exit")
    outbound = cfg["outbound"]
    if outbound["protocol"] != "vless":
        raise ValueError("expected private client outbound")
    nodes = outbound["settings"]["vnext"]
    if len(nodes) != 1 or len(nodes[0]["users"]) != 1:
        raise ValueError("one dedicated profile required")


@contextmanager
def local_client(outbound):
    # No system route changes or alternative direct outbound. Keep the listener
    # on loopback and terminate it after the request, even on a timeout.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        address = sock.getsockname()
    config = {"log": {"loglevel": "none"}, "outbounds": [outbound],
              "inbounds": [{"listen": address[0], "port": address[1],
                            "protocol": "socks", "settings": {"udp": False}}]}
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "client.json"
        path.write_text(json.dumps(config))
        proc = subprocess.Popen([XRAY, "run", "-config", str(path)],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 6
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    with socket.create_connection(address, timeout=0.3):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("client startup")
            yield address[1]
            if proc.poll() is not None:
                raise RuntimeError("client exited")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def measure(port, expected):
    for url in CHECKS:
        started = time.monotonic()
        try:
            # Disable curlrc, proxy exclusions and inherited proxy settings.
            data = subprocess.run(
                ["/usr/bin/curl", "-q", "--silent", "--fail", "--proto", "=https",
                 "--noproxy", "", "--proxy", f"socks5h://127.0.0.1:{port}",
                 "--max-time", "12", "--max-filesize", "128", "-w", "\\n%{http_code}", url],
                env={}, capture_output=True, timeout=15, check=True).stdout
            body, status = data.rsplit(b"\n", 1)
            if status != b"200":
                continue
            actual = IPv4Address(body.strip().decode("ascii"))
        except (ValueError, subprocess.SubprocessError):
            continue
        # A valid but unexpected exit is a failure even if a retry might pass.
        if actual != IPv4Address(expected):
            raise RuntimeError("unexpected exit")
        return round((time.monotonic() - started) * 1000)
    raise RuntimeError("HTTPS failed")


def run(role, cfg):
    validate(role, cfg)
    if role == "vpn":
        with local_client(cfg["outbound"]) as port:
            elapsed = measure(port, cfg["exit_ipv4"])
        print(f"RU1 VPN HTTPS ms={elapsed}", flush=True)
    if not pulse(cfg["token"]):
        raise RuntimeError("pulse")


def main():
    stage = "credentials"
    try:
        role, = sys.argv[1:]
        path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "check.json"
        cfg = json.loads(path.read_text())
        stage = role if role in ("host", "vpn") else "credentials"
        run(role, cfg)
    except Exception:
        # Never log credentials, connection strings or remote response bodies.
        print("RU1 check failed:", stage, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
