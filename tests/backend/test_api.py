import base64
import io
import importlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select

from backend.app import create_app
from backend.models import Activity, Guest, Message, Session, User

PASSWORD = "Test-only-strong-password-349!"


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("PURGE_SECRET", "test-maintenance-secret-not-live")
    monkeypatch.setenv("FRONTEND_URL", "https://example.test/vip/")
    monkeypatch.setenv("CORS_ORIGINS", "https://example.test")
    monkeypatch.setenv("ALLOW_LEGACY_TOKEN_PATHS", "true")
    moment = [datetime(2026, 12, 6, 12, tzinfo=timezone.utc)]
    app = create_app("sqlite:///" + str(tmp_path / "test.db"), clock=lambda: moment[0], admin_password=PASSWORD, demo_mode=True, start_scheduler=False)
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"username": "sales.manager", "password": PASSWORD})
        assert login.status_code == 200, login.text
        headers = {"Authorization": "Bearer " + login.json()["token"]}
        yield client, app, headers, moment


def invite(client, headers, name="Mpho Demo", phone="58000101"):
    result = client.post("/api/admin/import", headers=headers, json={"rows": [{"name": name, "phone": phone, "company": "Demo Company"}], "commit": True})
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["valid"] is True, data
    return data["guests"][0]


def confirm(client, guest, **extra):
    value = guest["inviteUrl"].split("#rsvp=")[1]
    response = client.post("/api/guest/" + value, json={"name": guest["name"], "status": "confirmed", **extra})
    assert response.status_code == 200, response.text
    return response.json()["guest"]


def create_staff(client, headers, name="Gate One", username="gate.one"):
    response = client.post("/api/admin/team", headers=headers, json={"name": name, "username": username})
    assert response.status_code == 200, response.text
    account = response.json()
    login = client.post("/api/auth/login", json={"username": username, "password": account["password"]})
    assert login.status_code == 200, login.text
    return {"Authorization": "Bearer " + login.json()["token"]}, account


def test_admin_and_staff_are_enforced_server_side(service):
    client, app, admin, moment = service
    staff, account = create_staff(client, admin)
    assert client.get("/api/admin/dashboard").status_code == 401
    for path in ["/api/admin/dashboard", "/api/admin/messages", "/api/admin/team"]:
        assert client.get(path, headers=staff).status_code == 403
    assert client.post("/api/admin/import", headers=staff, json={"rows": [{"name": "Attacker", "phone": "58000001"}], "commit": True}).status_code == 403
    assert client.post("/api/admin/team", headers=staff, json={"name": "Attacker"}).status_code == 403
    assert client.post("/api/checkin", json={"code": "x"}).status_code == 401
    assert client.get("/api/checkin/summary", headers=staff).json()["myCheckins"] == 0
    assert client.patch("/api/admin/team/" + account["user"]["id"], headers=admin, json={"active": False}).status_code == 200
    assert client.get("/api/auth/me", headers=staff).status_code == 401


def test_import_preview_normalizes_and_blocks_duplicates(service):
    client, app, admin, moment = service
    rows = [{"name": "  Mpho   Demo ", "phone": "58 000 101", "company": "Demo"}]
    preview = client.post("/api/admin/import", headers=admin, json={"rows": rows, "commit": False}).json()
    assert preview["valid"] and preview["rows"][0] == {"name": "Mpho Demo", "phone": "+26658000101", "company": "Demo"}
    assert client.get("/api/admin/dashboard", headers=admin).json()["summary"]["invited"] == 0
    duplicated = rows + [{"name": "Other Person", "phone": "+26658000101"}]
    result = client.post("/api/admin/import", headers=admin, json={"rows": duplicated, "commit": True}).json()
    assert result["valid"] is False and result["imported"] == 0
    assert result["errors"][0]["row"] == 3
    guest = invite(client, admin)
    result = client.post("/api/admin/import", headers=admin, json={"rows": rows, "commit": True}).json()
    assert result["valid"] is False
    messages = client.get("/api/admin/messages", headers=admin).json()["messages"]
    assert len(messages) == 1 and messages[0]["status"] == "copy_ready"
    assert messages[0]["link"] == guest["inviteUrl"]


def test_import_rejects_invalid_mobile_and_capacity(service):
    client, app, admin, moment = service
    client.patch("/api/admin/event", headers=admin, json={"capacity": 1})
    rows = [{"name": "One", "phone": "58000101"}, {"name": "Two", "phone": "58000102"}]
    response = client.post("/api/admin/import", headers=admin, json={"rows": rows, "commit": True}).json()
    assert not response["valid"] and "capacity" in response["errors"][0]["message"]
    response = client.post("/api/admin/import", headers=admin, json={"rows": [{"name": "Test", "phone": "123"}], "commit": True}).json()
    assert not response["valid"]


def test_guest_is_scoped_and_photo_optional(service):
    client, app, admin, moment = service
    first = invite(client, admin)
    second = invite(client, admin, "Lerato Demo", "58000102")
    token = first["inviteUrl"].split("#rsvp=")[1]
    response = client.get("/api/guest/" + token).json()
    assert response["guest"]["name"] == first["name"]
    assert "phone" not in response["guest"] and "inviteUrl" not in response["guest"]
    assert second["name"] not in str(response)
    assert client.get("/api/guest/" + first["id"]).status_code == 404
    confirmed = confirm(client, first)
    assert confirmed["photoDataUrl"] is None
    assert confirmed["status"] == "confirmed" and confirmed["qrPayload"].startswith("VAW1:")
    assert first["name"] not in confirmed["qrPayload"] and first["phone"] not in confirmed["qrPayload"]
    assert client.get("/api/pass/" + confirmed["passToken"]).status_code == 200
    assert client.get("/api/pass/" + token).status_code == 404
    # Repeated confirmations keep one valid pass and do not create duplicate messages.
    again = confirm(client, first)
    assert confirmed["passToken"] == again["passToken"]
    messages = client.get("/api/admin/messages", headers=admin).json()["messages"]
    assert len([m for m in messages if m["kind"] == "pass_ready"]) == 1


def test_photo_requires_consent_and_is_reencoded(service):
    client, app, admin, moment = service
    guest = invite(client, admin)
    token = guest["inviteUrl"].split("#rsvp=")[1]
    buffer = io.BytesIO()
    Image.new("RGB", (1200, 800), "red").save(buffer, "PNG")
    photo = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
    path = "/api/guest/" + token
    denied = client.post(path, json={"status": "confirmed", "name": guest["name"], "photoDataUrl": photo})
    assert denied.status_code == 422
    accepted = confirm(client, guest, photoDataUrl=photo, photoConsent=True)
    stored = accepted["photoDataUrl"]
    assert stored.startswith("data:image/jpeg;base64,")
    with Image.open(io.BytesIO(base64.b64decode(stored.split(",")[1]))) as picture:
        assert max(picture.size) <= 480 and not picture.getexif()
    response = client.post(path, json={"status": "confirmed", "photoDataUrl": "data:image/svg+xml;base64,PHN2Zz4=", "photoConsent": True})
    assert response.status_code == 422
    removed = client.post(path, json={"status": "confirmed", "photoDataUrl": None}).json()
    assert removed["guest"]["photoDataUrl"] is None


def test_one_time_redemption_and_original_staff_details(service):
    client, app, admin, moment = service
    one, _ = create_staff(client, admin, "Gate One", "gate.one")
    two, _ = create_staff(client, admin, "Gate Two", "gate.two")
    guest = confirm(client, invite(client, admin))
    first = client.post("/api/checkin", headers=one, json={"code": guest["qrPayload"]}).json()
    assert first["status"] == "accepted" and first["checkedInBy"] == "Gate One"
    assert "phone" not in first["guest"] and "passToken" not in first["guest"]
    moment[0] += timedelta(seconds=8)
    second = client.post("/api/checkin", headers=two, json={"code": guest["passUrl"]}).json()
    assert second["status"] == "duplicate"
    assert second["checkedInBy"] == "Gate One" and second["checkedInAt"] == first["checkedInAt"]
    assert client.get("/api/checkin/summary", headers=one).json()["myCheckins"] == 1
    assert client.get("/api/checkin/summary", headers=two).json()["myCheckins"] == 0
    invalid = client.post("/api/checkin", headers=one, json={"code": "VAW1:" + "A" * 43}).json()
    assert invalid["status"] == "invalid" and "guest" not in invalid


def test_concurrent_scanners_admit_exactly_once(service):
    client, app, admin, moment = service
    one, _ = create_staff(client, admin, "Gate One", "gate.one")
    two, _ = create_staff(client, admin, "Gate Two", "gate.two")
    guest = confirm(client, invite(client, admin))
    def scan(headers):
        response = client.post("/api/checkin", headers=headers, json={"code": guest["qrPayload"]})
        assert response.status_code == 200, response.text
        return response.json()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(scan, [one, two]))
    assert sorted(r["status"] for r in results) == ["accepted", "duplicate"]
    assert results[0]["checkedInAt"] == results[1]["checkedInAt"]
    assert results[0]["checkedInBy"] == results[1]["checkedInBy"]


def test_decline_and_admin_revocation_invalidate_passes(service):
    client, app, admin, moment = service
    original = invite(client, admin)
    guest = confirm(client, original)
    token = original["inviteUrl"].split("#rsvp=")[1]
    declined = client.post("/api/guest/" + token, json={"status": "declined"})
    assert declined.status_code == 200 and declined.json()["guest"]["passToken"] is None
    assert client.get("/api/pass/" + guest["passToken"]).status_code == 404
    guest = confirm(client, original)
    assert client.post("/api/admin/guests/" + guest["id"] + "/revoke", headers=admin).status_code == 200
    assert client.get("/api/pass/" + guest["passToken"]).status_code == 404
    assert client.get("/api/guest/" + token).status_code == 404


def test_purge_removes_all_personal_tables_and_sessions(service):
    client, app, admin, moment = service
    staff, account = create_staff(client, admin)
    guest = confirm(client, invite(client, admin))
    client.post("/api/checkin", headers=staff, json={"code": guest["qrPayload"]})
    config = client.get("/api/config").json()
    deadline = datetime.fromisoformat(config["purgeAt"])
    assert deadline - datetime.fromisoformat(config["eventEnd"]) == timedelta(days=7)
    moment[0] = deadline - timedelta(seconds=1)
    assert app.state.purge_due() is False
    moment[0] = deadline
    assert app.state.purge_due() is True
    assert app.state.purge_due() is False
    with app.state.Db() as db:
        for model in [Guest, Message, Activity, Session, User]:
            assert db.scalar(select(func.count()).select_from(model)) == 0
    assert client.get("/api/admin/dashboard", headers=admin).status_code == 410
    assert client.get("/api/pass/" + guest["passToken"]).status_code == 410
    receipt = client.get("/api/privacy/receipt").json()
    assert receipt["purged"] is True and receipt["purgedAt"] == deadline.isoformat()
    assert client.post("/api/maintenance/purge").status_code == 401
    detailed = client.post("/api/maintenance/purge", headers={"Authorization": "Bearer test-maintenance-secret-not-live"}).json()
    assert detailed["receipt"]["guestsDeleted"] == 1 and detailed["receipt"]["usersDeleted"] == 2


def test_expired_event_no_admission_and_no_cache(service):
    client, app, admin, moment = service
    guest = confirm(client, invite(client, admin))
    moment[0] = datetime.fromisoformat(client.get("/api/config").json()["eventEnd"])
    # Auth sessions expired, sign in again to exercise event-window check.
    login = client.post("/api/auth/login", json={"username": "sales.manager", "password": PASSWORD}).json()
    fresh = {"Authorization": "Bearer " + login["token"]}
    response = client.post("/api/checkin", headers=fresh, json={"code": guest["qrPayload"]})
    assert response.json()["status"] == "expired"
    assert client.get("/api/pass/" + guest["passToken"]).status_code == 410
    assert "no-store" in response.headers["cache-control"]
    assert response.headers["referrer-policy"] == "no-referrer"


def test_demo_seed_is_opt_in_and_nonduplicating(service):
    client, app, admin, moment = service
    assert client.get("/api/admin/dashboard", headers=admin).json()["summary"]["invited"] == 0
    result = client.post("/api/admin/demo/seed", headers=admin)
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["summary"]["invited"] == 12 and data["summary"]["confirmed"] == 7
    assert all("(Demo)" in g["name"] for g in data["guests"])
    assert client.post("/api/admin/demo/seed", headers=admin).status_code == 409


def test_staff_password_reset_revokes_sessions(service):
    client, app, admin, moment = service
    staff, account = create_staff(client, admin)
    result = client.patch("/api/admin/team/" + account["user"]["id"], headers=admin, json={"resetPassword": True})
    assert result.status_code == 200 and result.json()["password"] != account["password"]
    assert client.get("/api/auth/me", headers=staff).status_code == 401
    assert client.post("/api/auth/login", json={"username": account["user"]["username"], "password": account["password"]}).status_code == 401


def test_cors_is_origin_specific(service):
    client, app, admin, moment = service
    response = client.options("/api/auth/login", headers={"Origin": "https://example.test", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"})
    assert response.headers.get("access-control-allow-origin") == "https://example.test"
    response = client.options("/api/auth/login", headers={"Origin": "https://evil.test", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in response.headers


def test_event_settings_validate_and_preserve_seven_day_retention(service):
    client, app, admin, moment = service
    config = client.get("/api/config").json()
    assert config["event"]["arrivalTime"] == "From 10:00 AM"
    response = client.patch("/api/admin/event", headers=admin, json={
        "arrivalTime": "From 11:00 AM", "entranceInstructions": "Use the VIP gate beside reception.",
        "date": "2026-12-14", "venue": "Confirmed VIP venue", "endsAt": "2026-12-15T02:00:00+02:00",
        "capacity": 320, "purgeAt": "2099-01-01T00:00:00Z"})
    assert response.status_code == 200, response.text
    config = response.json()["event"]
    assert config["arrivalTime"] == "From 11:00 AM"
    assert config["entranceInstructions"] == "Use the VIP gate beside reception."
    assert datetime.fromisoformat(config["purgeAt"]) - datetime.fromisoformat(config["endsAt"]) == timedelta(days=7)
    assert client.patch("/api/admin/event", headers=admin, json={"endsAt": "2026-12-13T01:00:00Z"}).status_code == 422
    assert client.patch("/api/admin/event", headers=admin, json={"capacity": 1.5}).status_code == 422
    assert client.patch("/api/admin/event", headers=admin, json={"arrivalTime": ""}).status_code == 422
    assert client.patch("/api/admin/event", headers=admin, json={"entranceInstructions": "x" * 601}).status_code == 422
    moment[0] = datetime.fromisoformat(config["purgeAt"])
    app.state.purge_due()
    # An expired/purged event cannot be revived by editing its date.
    assert client.patch("/api/admin/event", headers=admin, json={"endsAt": "2027-01-01T01:00:00Z"}).status_code == 410


def test_admitted_revoked_guest_keeps_admission_count_and_capacity(service):
    client, app, admin, moment = service
    client.patch("/api/admin/event", headers=admin, json={"capacity": 1})
    guest = confirm(client, invite(client, admin))
    assert client.post("/api/checkin", headers=admin, json={"code": guest["qrPayload"]}).json()["status"] == "accepted"
    assert client.post("/api/admin/guests/" + guest["id"] + "/revoke", headers=admin).status_code == 409
    duplicate = client.post("/api/checkin", headers=admin, json={"code": guest["qrPayload"]}).json()
    assert duplicate["status"] == "duplicate" and duplicate["checkedInBy"] == "Sales Manager"
    # Defensive reporting also preserves issued wristbands in legacy/imported states.
    with app.state.Db() as db:
        db.get(Guest, guest["id"]).status = "revoked"
        db.commit()
    summary = client.get("/api/admin/dashboard", headers=admin).json()["summary"]
    assert summary["checkedIn"] == 1 and summary["allocated"] == 1 and summary["available"] == 0
    result = client.post("/api/admin/import", headers=admin, json={"rows": [{"name": "Replacement", "phone": "58000199"}], "commit": True}).json()
    assert not result["valid"] and "capacity" in result["errors"][0]["message"]


def test_declined_guest_cannot_take_reallocated_place(service):
    client, app, admin, moment = service
    client.patch("/api/admin/event", headers=admin, json={"capacity": 1})
    guest = invite(client, admin)
    token = guest["inviteUrl"].split("#rsvp=")[1]
    assert client.post("/api/guest/" + token, json={"status": "declined"}).status_code == 200
    invite(client, admin, "Replacement", "58000199")
    assert client.post("/api/guest/" + token, json={"status": "confirmed"}).status_code == 409


def test_login_ip_throttle_applies_across_usernames_and_preserves_scanner(service, monkeypatch):
    client, app, admin, moment = service
    guest = confirm(client, invite(client, admin))
    module = importlib.import_module("backend.app")
    original = module.verify_password
    monkeypatch.setattr(module, "verify_password", lambda *_: False)
    statuses = [client.post("/api/auth/login", json={"username": f"unknown-{i}", "password": "wrong-password"}).status_code for i in range(65)]
    assert 429 in statuses and statuses[-1] == 429
    monkeypatch.setattr(module, "verify_password", original)
    # Throttling unauthenticated login does not disable existing admission sessions.
    result = client.post("/api/checkin", headers=admin, json={"code": guest["qrPayload"]})
    assert result.status_code == 200 and result.json()["status"] == "accepted"


def test_login_rechecks_password_changed_during_verification(service, monkeypatch):
    client, app, admin, moment = service
    staff, account = create_staff(client, admin)
    module = importlib.import_module("backend.app")
    original = module.verify_password
    triggered = [False]
    def changed(password, encoded):
        result = original(password, encoded)
        if result and not triggered[0]:
            triggered[0] = True
            reset = client.patch("/api/admin/team/" + account["user"]["id"], headers=admin, json={"resetPassword": True})
            assert reset.status_code == 200
        return result
    monkeypatch.setattr(module, "verify_password", changed)
    response = client.post("/api/auth/login", json={"username": account["user"]["username"], "password": account["password"]})
    assert response.status_code == 401


def test_guest_header_routes_are_private_and_cors_allowed(service):
    client, app, admin, moment = service
    guest = invite(client, admin)
    token = guest["inviteUrl"].split("#rsvp=")[1]
    headers = {"X-Guest-Token": token}
    assert client.get("/api/guest").status_code == 404
    response = client.get("/api/guest", headers=headers)
    assert response.status_code == 200 and "phone" not in response.json()["guest"]
    response = client.post("/api/guest", headers=headers, json={"name": guest["name"], "status": "confirmed"})
    assert response.status_code == 200
    pass_token = response.json()["guest"]["passToken"]
    assert client.get("/api/pass", headers={"X-Pass-Token": pass_token}).status_code == 200
    assert client.get("/api/pass", headers={"X-Pass-Token": token}).status_code == 404
    response = client.options("/api/guest", headers={"Origin": "https://example.test", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-guest-token,content-type"})
    assert response.status_code == 200
    assert "x-guest-token" in response.headers["access-control-allow-headers"].lower()


def test_hosted_runtime_requires_postgres_and_legacy_paths_default_off(tmp_path, monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="PostgreSQL"):
        create_app(start_scheduler=False)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///should-not-exist.db")
    with pytest.raises(RuntimeError, match="Ephemeral SQLite"):
        create_app(start_scheduler=False)
    monkeypatch.setenv("RENDER", "false")
    monkeypatch.delenv("ALLOW_LEGACY_TOKEN_PATHS", raising=False)
    app = create_app("sqlite:///" + str(tmp_path / "routes.db"), start_scheduler=False)
    routes = {route.path for route in app.routes}
    assert "/api/guest" in routes and "/api/pass" in routes
    assert "/api/guest/{invite_token}" not in routes and "/api/pass/{pass_token}" not in routes
