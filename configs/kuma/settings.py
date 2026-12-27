"""Create local monitoring credentials. Secrets go to disk only, never stdout."""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import secrets


def save(path, values):
    with path.open("x", encoding="utf-8") as out:
        json.dump(values, out)
        out.write("\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke-dir", type=Path)
    args = parser.parse_args()
    directory = args.smoke_dir or Path("/etc/vpnhub/kuma")
    os.umask(0o077)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.stat().st_mode & 0o077:
        raise SystemExit("Private settings directory required")
    target = directory / "owner.json"
    if not target.exists():
        if args.smoke_dir:
            token, chat = "123456:unused-local-only", "123456"
        else:
            token = getpass.getpass("Independent Telegram bot token: ").strip()
            chat = getpass.getpass("Private Telegram chat ID: ").strip()
            if not re.fullmatch(r"[0-9]+:[a-zA-Z0-9_-]{30,}", token) or not re.fullmatch(r"[1-9][0-9]+", chat):
                raise SystemExit("Invalid Telegram settings")
        keys = "origin api worker xray backup reporter reports bridge".split()
        save(target, dict(password=secrets.token_urlsafe(34) + "Aa4!",
                          tokens={key: secrets.token_hex(16) for key in keys},
                          telegramToken=token, chatId=chat))
    values = json.loads(target.read_text())
    for role in ("hel1", "mow2"):
        tokens = {k: v for k, v in values["tokens"].items() if (k == "bridge") == (role == "mow2")}
        path = directory / (role + ".json")
        if not path.exists():
            save(path, dict(role=role, tokens=tokens))
        elif json.loads(path.read_text()) != dict(role=role, tokens=tokens):
            raise SystemExit("Token mismatch, check node credentials")


if __name__ == "__main__":
    main()
