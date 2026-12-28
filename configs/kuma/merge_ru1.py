"""Combine private Kuma inputs for a local pipe to the seed process only."""
import json
from pathlib import Path
import sys

if sys.stdout.isatty():
    raise SystemExit("Require a pipe to the local initializer")
folder = Path(sys.argv[1])
owner = json.loads((folder / "owner.json").read_text())
owner["ru1"] = json.loads((folder / "ru1.json").read_text())
json.dump(owner, sys.stdout)
