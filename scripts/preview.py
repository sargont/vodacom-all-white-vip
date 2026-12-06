"""Isolated local preview: local database/credentials and a same-origin API.

Never use this launcher for a hosted deployment. Hosted frontend configuration
files are served with a local runtime override, not edited on disk.
"""
import json
import os
from pathlib import Path
import secrets
import sys
import argparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

def create_preview_app(port=3000):
    if not 1 <= port <= 65535:
        raise ValueError("Choose a local preview port between 1 and 65535.")
    local = ROOT / ".local"
    local.mkdir(mode=0o700, exist_ok=True)
    local.chmod(0o700)
    credential_file = local / "preview-credentials.json"
    if not credential_file.exists():
        credentials = {"username": "sales.manager", "password": secrets.token_urlsafe(24)}
        try:
            descriptor = os.open(credential_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass  # Another local launcher created the same private file first.
        else:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(credentials, output)
    credential_file.chmod(0o600)
    credentials = json.loads(credential_file.read_text(encoding="utf-8"))
    if not isinstance(credentials.get("username"), str) or not credentials["username"] or not isinstance(credentials.get("password"), str) or len(credentials["password"]) < 12:
        raise RuntimeError("The private local preview credential file is invalid; it was not overwritten.")
    database_url = "sqlite:///" + str(local / "preview.db")
    # Explicit overrides prevent an inherited Render/Neon or shell environment
    # from redirecting a local rehearsal to hosted records or credentials.
    os.environ.update({
        "DATABASE_URL": database_url,
        "ADMIN_USERNAME": credentials["username"],
        "ADMIN_PASSWORD": credentials["password"],
        "ADMIN_NAME": "Local Sales Manager",
        "DEMO_MODE": "true",
        "RENDER": "false",
        "FRONTEND_URL": f"http://localhost:{port}/",
        "CORS_ORIGINS": f"http://localhost:{port},http://127.0.0.1:{port}",
        "EVENT_END": "2026-12-13T03:00:00+02:00",
        "ALLOW_LEGACY_TOKEN_PATHS": "false",
        "PURGE_SECRET": secrets.token_urlsafe(32),
    })
    from backend.app import create_app
    from fastapi.responses import Response
    from fastapi.staticfiles import StaticFiles

    # Call the factory explicitly, even if backend.app was imported previously.
    # Its cached module-level app must never decide which database preview uses.
    preview = create_app(database_url=database_url, admin_password=credentials["password"], demo_mode=True)

    @preview.get("/config.js", include_in_schema=False)
    def local_browser_config():
        return Response('window.VAW_CONFIG = { apiBase: "" };\n', media_type="application/javascript",
                        headers={"Cache-Control": "no-store"})

    preview.mount("/", StaticFiles(directory=ROOT / "docs", html=True), name="frontend")
    return preview

if __name__ == "__main__":
    import uvicorn
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--strictPort", action="store_true")
    args = parser.parse_args()
    app = create_preview_app(args.port)
    uvicorn.run(app, host=args.host, port=args.port, access_log=False)
else:
    app = create_preview_app()
