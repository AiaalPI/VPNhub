"""Report only successful local checks. A missed series is detected off-host."""
import concurrent.futures
from datetime import datetime, timedelta, timezone
import http.client
import json
from pathlib import Path
import re
import subprocess
import sys
import time

HOST = "monitor.kynnet.space"
ROLE_KEYS = {
    "hel1": {"origin", "api", "worker", "xray", "backup", "reporter", "reports"},
    "mow2": {"bridge"},
}
# Timestamp in the outbox key is the scheduled Yakutsk time. Only count
# Telegram acknowledgments, not attempted sends or commissioning messages.
OUTBOX = """
import sqlite3,sys
db = sqlite3.connect("file:/state/reports.sqlite3?mode=ro", uri=True, timeout=2)
sent = db.execute("SELECT 1 FROM outbox WHERE id=? AND channel='telegram' AND sent=1",
                  (sys.argv[1],)).fetchone()
sys.exit(0 if sent else 1)
"""


def report_due(now):
    local = datetime.fromtimestamp(now, timezone(timedelta(hours=9))) - timedelta(minutes=15)
    slot = local.replace(hour=21 if local.hour >= 21 or local.hour < 7 else 7,
                         minute=0, second=0, microsecond=0)
    if local.hour < 7:
        slot -= timedelta(days=1)
    return "report:" + slot.isoformat()


def command(*args):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, timeout=8, check=True).stdout.strip()


def sensor(now):
    data = json.loads(Path("/var/lib/vpnhub-ops/public/health.json").read_text())
    return data["listening"] is True and "active" in data and 0 <= now-data["at"] < 120


def backup(now):
    st = Path("/opt/vpnhub/logs/db_dumps/BotDataBase.dump").stat()
    return st.st_size > 0 and 0 <= now-st.st_mtime < 26*3600


def api():
    conn = http.client.HTTPConnection("127.0.0.1",8888,timeout=4)
    try:
        conn.request("GET","/health")
        response = conn.getresponse()
        data = json.loads(response.read(4096))
        return (response.status == 200 and data["status"] == "ok"
                and data["details"]["db"] is True and data["details"]["nats"] is True)
    finally:
        conn.close()


def checks(role, now):
    if role == "mow2":
        return {"bridge": lambda: command("systemctl","is-active","vpnhub-bridge") == "active"}
    reporter = ["docker","compose","--profile","ops","exec","-T","ops-reporter","python","-c"]
    return {
        "origin": lambda: True,
        "api": api,
        "worker": lambda: command("docker","inspect","-f","{{.State.Health.Status}}",
                                  "vpnhub-nats-worker") == "healthy",
        "xray": lambda: sensor(now),
        "backup": lambda: backup(now),
        "reporter": lambda: command(*reporter,
            'import os,sys,time;sys.exit(0 if 0<=time.time()-os.stat("/state/heartbeat").st_mtime<180 else 1)') == "",
        "reports": lambda: command(*reporter, OUTBOX, report_due(now)) == "",
    }


def send(token):
    # No redirects or request data. http.client validates TLS by default.
    conn = http.client.HTTPSConnection(HOST, timeout=6)
    try:
        conn.request("POST","/api/push/" + token,body=b"")
        res = conn.getresponse()
        return res.status == 200 and json.loads(res.read(2048)).get("ok") is True
    finally:
        conn.close()


def run_one(key, test, token):
    try:
        if test() and send(token):
            return True
    except Exception:
        pass  # Never print a URL, secret or remote response.
    print("No pulse:", key, file=sys.stderr)
    return False


def main():
    path = Path("/etc/vpnhub/kuma-node.json")
    if path.stat().st_mode & 0o077:
        raise SystemExit("Node configuration must be private")
    cfg = json.loads(path.read_text())
    role = cfg["role"]
    tokens = cfg["tokens"]
    if (set(tokens) != ROLE_KEYS[role] or len(set(tokens.values())) != len(tokens)
            or not all(re.fullmatch("[0-9a-f]{32}", value) for value in tokens.values())):
        raise SystemExit("Invalid node configuration")
    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as workers:
        jobs = [workers.submit(run_one, key, test, tokens[key])
                for key, test in checks(role, time.time()).items()]
        if not all(job.result() for job in jobs):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
