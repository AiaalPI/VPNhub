"""Local read-only sensors for HEL1. Only aggregate values leave this service."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

STATE = Path("/var/lib/vpnhub-ops")
ZONE = ZoneInfo("Asia/Yakutsk")


def boundary(now):
    local = datetime.fromtimestamp(now, ZONE)
    at = local.replace(hour=21 if local.hour >= 21 or local.hour < 7 else 7,
                       minute=0, second=0, microsecond=0)
    if local.hour < 7:
        at -= timedelta(days=1)
    return int(at.timestamp())


def sockets(paths):
    # Nginx public :443 is shared with the website. Count only the Xray side.
    established, listeners = set(), set()
    for path in paths:
        for line in path.read_text().splitlines()[1:]:
            fields = line.split()
            address, port = fields[1].split(":")
            port = int(port, 16)
            if port != 2087 and not (port == 443 and address == "0100007F"):
                continue
            if fields[3] == "0A":
                listeners.add(port)
            if fields[3] == "01" and fields[9] != "0":
                established.add(int(fields[9]))
    return established, listeners == {443, 2087}


def traffic(path, now):
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)
    try:
        db.execute("PRAGMA query_only=ON")
        return db.execute("""
            SELECT count(DISTINCT email) FROM client_traffics
            WHERE last_online >= ? AND last_online <= ?
              AND email <> 'ru1-monitor'
        """, ((now - 300) * 1000, now * 1000 + 999)).fetchone()[0]
    finally:
        db.close()


def advance(state, now, current, active):
    # No addresses, emails or VPN identifiers. Socket inodes stay in local state.
    start = boundary(now)
    prev = state.get("at", 0)
    continuous = 0 < now - prev <= 90
    windows = {k: v for k, v in state.get("windows", {}).items()
               if start - 86400 <= int(k) <= start}
    row = windows.setdefault(str(start), dict(peak=0, new=0, samples=0,
                                             gaps=int(now - start > 90)))
    if not continuous and row["samples"]:
        row["gaps"] += 1
    if continuous:
        row["new"] += len(current.difference(state["inodes"]))
    row["samples"] += 1
    row["peak"] = max(row["peak"], len(current))
    if active is not None:
        row["peak_profiles"] = max(row.get("peak_profiles", 0), active)
    return {"at": now, "inodes": sorted(current), "windows": windows}


def publish(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def main():
    os.umask(0o077)
    now = int(time.time())
    snapshot = {"at": now}
    disk = shutil.disk_usage("/opt/vpnhub")
    mem = {p[0].rstrip(":"): int(p[1]) for line in Path("/proc/meminfo").read_text().splitlines()
           if (p := line.split())[0] in ("MemTotal:", "MemAvailable:")}
    snapshot["disk"] = round(100 * disk.used / disk.total)
    snapshot["mem"] = round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"]))
    dump = Path("/opt/vpnhub/logs/db_dumps/BotDataBase.dump")
    try:
        stat = dump.stat()
        if stat.st_size > 0:
            snapshot["dump"] = int(stat.st_mtime)
    except OSError:
        pass
    try:
        snapshot["active"] = traffic(Path("/etc/x-ui/x-ui.db"), now)
    except (sqlite3.Error, OSError):
        pass
    private = STATE / "counters.json"
    try:
        state = json.loads(private.read_text())
    except (OSError, ValueError):
        state = {}
    try:
        current, listening = sockets([Path("/proc/net/tcp"), Path("/proc/net/tcp6")])
        state = advance(state, now, current, snapshot.get("active"))
        publish(private, state)
        snapshot.update(connections=len(current), listening=listening, windows=state["windows"])
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        pass
    publish(STATE / "public" / "health.json", snapshot)


if __name__ == "__main__":
    main()
