"""Scheduled retention verification. No credentials or guest data in Actions logs.

Every request enforces the server-owned deadline, so the public config/receipt
reads wake the API and trigger only deletion that is already due. They cannot
move the deadline or cause an early purge.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import urllib.request

root = Path(__file__).resolve().parents[1]
deployment = json.loads((root / "deployment.json").read_text())
base = deployment.get("apiUrl", "").rstrip("/")
if not base:
    raise SystemExit("API deployment URL is not configured; retention scheduling is not ready.")
if not base.startswith("https://"):
    raise SystemExit("The hosted API requires HTTPS.")

def read(path):
    request = urllib.request.Request(base + path, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)

config = read("/api/config")
receipt = read("/api/privacy/receipt")
deadline = datetime.fromisoformat(receipt["purgeAt"].replace("Z", "+00:00"))
now = datetime.now(timezone.utc)
if now >= deadline and not receipt["purged"]:
    raise SystemExit("RETENTION FAILURE: deadline passed but deletion receipt is absent.")
print(json.dumps({"checkedAt": now.isoformat(), "purgeAt": receipt["purgeAt"],
                  "purged": receipt["purged"], "purgedAt": receipt.get("purgedAt"),
                  "result": "deleted" if receipt["purged"] else "not_due"}))
if os.getenv("GITHUB_OUTPUT"):
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write("purged=" + str(bool(receipt["purged"])).lower() + "\n")
