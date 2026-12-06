"""Local preview only: serve the built UI and API together. No cloud side effects."""
import json
import os
from pathlib import Path
import secrets
import sys
import argparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
local = ROOT / ".local"
local.mkdir(exist_ok=True)
credential_file = local / "preview-credentials.json"
if credential_file.exists():
    credentials = json.loads(credential_file.read_text())
else:
    credentials = {"username": "sales.manager", "password": secrets.token_urlsafe(24)}
    credential_file.write_text(json.dumps(credentials))
    credential_file.chmod(0o600)
os.environ.setdefault("ADMIN_USERNAME", credentials["username"])
os.environ.setdefault("ADMIN_PASSWORD", credentials["password"])
os.environ.setdefault("DATABASE_URL", "sqlite:///" + str(local / "preview.db"))
os.environ.setdefault("DEMO_MODE", "true")
os.environ.setdefault("FRONTEND_URL", "http://localhost:3000/")
from backend.app import app
from fastapi.staticfiles import StaticFiles
app.mount("/", StaticFiles(directory=ROOT / "docs", html=True), name="frontend")

if __name__ == "__main__":
    import uvicorn
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "3000")))
    parser.add_argument("--strictPort", action="store_true")
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port, access_log=False)
