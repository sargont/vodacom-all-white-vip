#!/usr/bin/env python3
"""Run an authorized hosted DEMO smoke test without printing credentials or tokens.

Read one JSON line from stdin after the ready message:
  {"baseUrl":"https://...", "adminUsername":"...", "adminPassword":"...",
   "outputPath":"/absolute/private/credentials.json"}

Terminal echo is disabled while reading. The credential file is atomically saved
with mode 0600 after each provisioning step. Reuse the same outputPath to resume.
No live requests are made until this script is explicitly executed with config.
"""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request


SEEDED_NAMES = {
    name + " (Demo)" for name in (
        "Mpho Mokoena", "Lerato Molefe", "Thabo Nthunya", "Lineo Ramathe",
        "Kabelo Lebesa", "Palesa Motseki", "Tsepo Makara", "Nthabiseng Rakuoane",
        "Neo Mofokeng", "Refiloe Letsie", "Tumelo Makhaba", "Masego Ralebitso",
    )
}
SEEDED_PHONES = {f"+26650{number:06d}" for number in range(1, 13)}


class SmokeFailure(Exception):
    """Message must be safe to print: no server bodies or submitted values."""


def require(condition, message):
    if not condition:
        raise SmokeFailure(message)


def read_private_config():
    previous = None
    terminal = None
    try:
        if sys.stdin.isatty():
            import termios
            terminal = termios
            previous = terminal.tcgetattr(sys.stdin.fileno())
            hidden = previous.copy()
            hidden[3] &= ~(terminal.ECHO | terminal.ECHONL)
            terminal.tcsetattr(sys.stdin.fileno(), terminal.TCSANOW, hidden)
        print("Ready for private smoke-test configuration on stdin (input is hidden).", flush=True)
        line = sys.stdin.readline(100_001)
        require(0 < len(line) <= 100_000, "Provide one JSON configuration line, under 100 KB.")
        try:
            config = json.loads(line)
        except json.JSONDecodeError:
            raise SmokeFailure("The private configuration was not valid JSON.") from None
        require(isinstance(config, dict), "The private configuration must be a JSON object.")
        for key in ("baseUrl", "adminUsername", "adminPassword", "outputPath"):
            require(isinstance(config.get(key), str) and bool(config[key]), "A required private configuration field is missing.")
        parts = urllib.parse.urlparse(config["baseUrl"])
        require(parts.scheme == "https" and bool(parts.netloc) and not parts.username and not parts.password and not parts.query and not parts.fragment,
                "baseUrl must be a plain HTTPS deployment URL without credentials, query or fragment.")
        output = Path(config["outputPath"])
        require(output.is_absolute(), "outputPath must be an absolute private file path.")
        config["baseUrl"] = config["baseUrl"].rstrip("/")
        config["outputPath"] = output
        return config
    finally:
        if previous is not None and terminal is not None:
            terminal.tcsetattr(sys.stdin.fileno(), terminal.TCSANOW, previous)


def save_private(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=".vip-smoke-", suffix=".tmp", delete=False) as file:
            temporary = Path(file.name)
            os.fchmod(file.fileno(), 0o600)
            json.dump(data, file, indent=2, sort_keys=True)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat()


class Api:
    def __init__(self, base_url):
        self.base_url = base_url

    def call(self, method, path, *, data=None, headers=None, timeout=30):
        request_headers = {"Accept": "application/json", "User-Agent": "Vodacom-VIP-Authorized-Demo-Smoke/1.0"}
        request_headers.update(headers or {})
        body = None
        if data is not None:
            request_headers["Content-Type"] = "application/json"
            body = json.dumps(data).encode()
        request = urllib.request.Request(self.base_url + path, data=body, headers=request_headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                status = response.status
                raw = response.read(20_000_001)
        except urllib.error.HTTPError as error:
            status = error.code
            raw = error.read(20_000_001)
        except (TimeoutError, socket.timeout):
            raise SmokeFailure(f"{method} request timed out after {timeout} seconds. A mutation's outcome may be unknown; resume using the same private file.") from None
        except urllib.error.URLError:
            raise SmokeFailure("The deployment could not be reached. No request credentials were printed; resume with the same private file.") from None
        require(len(raw) <= 20_000_000, "The API response exceeded the smoke-test size limit.")
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise SmokeFailure(f"The API returned a non-JSON response (HTTP {status}).") from None
        require(isinstance(parsed, dict), "The API returned an unexpected response shape.")
        return status, parsed

    def ok(self, method, path, *, data=None, headers=None, timeout=30, expected=200):
        status, result = self.call(method, path, data=data, headers=headers, timeout=timeout)
        require(status == expected, f"An API step returned HTTP {status}; expected HTTP {expected}. No response content was printed.")
        return result


def auth(token):
    return {"Authorization": "Bearer " + token}


def login(api, username, password, expected_role):
    result = api.ok("POST", "/api/auth/login", data={"username": username, "password": password})
    require(result.get("user", {}).get("role") == expected_role and isinstance(result.get("token"), str), "The authenticated account did not have the expected role.")
    return result["token"], result["user"]


def fragment_token(url, field):
    require(isinstance(url, str), "A personal demo link was missing.")
    values = urllib.parse.parse_qs(urllib.parse.urlparse(url).fragment)
    token = values.get(field, [""])[0]
    require(bool(token), "A personal demo link had no expected fragment token.")
    return token


def load_state(config):
    path = config["outputPath"]
    if path.exists():
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            raise SmokeFailure("The existing private output file could not be read. It was not overwritten.") from None
        require(isinstance(state, dict) and state.get("baseUrl") == config["baseUrl"], "The existing private file belongs to a different deployment. It was not changed.")
        require(state.get("admin", {}).get("username") == config["adminUsername"], "The existing private file belongs to a different manager account. It was not changed.")
        os.chmod(path, 0o600)
    else:
        state = {"version": 1, "baseUrl": config["baseUrl"], "createdAt": stamp(), "staff": [], "plannedStaff": []}
    # The caller deliberately supplies the bootstrap credential through private stdin.
    state["admin"] = {"username": config["adminUsername"], "password": config["adminPassword"]}
    return state


def run(config):
    api = Api(config["baseUrl"])
    tests = []
    report = {"status": "running", "startedAt": stamp(), "baseUrl": config["baseUrl"], "checks": tests}
    report_path = config["outputPath"].with_name(config["outputPath"].stem + "_report.json")
    state = load_state(config)

    def passed(name):
        tests.append({"check": name, "status": "passed"})

    # At most two initial warm-up calls, each bounded to 60 seconds; no mutation retries.
    warmed = False
    for _ in range(2):
        try:
            status, result = api.call("GET", "/health", timeout=60)
            if status == 200 and result.get("status") == "ok":
                warmed = True
                break
        except SmokeFailure:
            continue
    require(warmed, "The deployment did not become healthy within two bounded warm-up requests (up to 120 seconds).")
    passed("Hosted health endpoint")
    public = api.ok("GET", "/api/config")
    require(public.get("demoMode") is True and public.get("purged") is False, "This script only operates on an active demo-mode event. No live event was modified.")
    passed("Active demo environment verified")
    manager_token, manager = login(api, config["adminUsername"], config["adminPassword"], "admin")
    manager_headers = auth(manager_token)
    passed("Manager authentication and role")
    save_private(config["outputPath"], state)

    dashboard = api.ok("GET", "/api/admin/dashboard", headers=manager_headers)
    if not dashboard.get("guests"):
        dashboard = api.ok("POST", "/api/admin/demo/seed", headers=manager_headers)
        require(len(dashboard.get("guests", [])) == 12, "The opt-in demo seed did not create the expected twelve fictional invitees.")
        report["seededThisRun"] = True
    else:
        report["seededThisRun"] = False
    passed("Fictional demo guest list available without duplicate seeding")

    team = api.ok("GET", "/api/admin/team", headers=manager_headers).get("team", [])
    require(isinstance(team, list), "The team response was malformed.")
    team_by_username = {member["username"]: member for member in team}
    if not state.get("plannedStaff"):
        desired = [f"welcome.{number}" for number in range(1, 6)]
        # Never take over unknown existing account passwords. If desired usernames
        # are occupied, create one isolated set, then persist/reuse that same set.
        if any(username in team_by_username for username in desired):
            prefix = "smoke." + secrets.token_hex(4)
            desired = [f"{prefix}.{number}" for number in range(1, 6)]
        state["plannedStaff"] = [{"username": username, "name": f"Welcome team {number}", "absentAtPlanning": username not in team_by_username} for number, username in enumerate(desired, 1)]
        save_private(config["outputPath"], state)
    require(len(state["plannedStaff"]) == 5, "The private resume file did not contain exactly five planned demo staff.")
    saved_by_username = {member["username"]: member for member in state.get("staff", [])}
    accounts_created = 0
    for planned in state["plannedStaff"]:
        existing = team_by_username.get(planned["username"])
        saved = saved_by_username.get(planned["username"])
        if existing:
            require(existing.get("role") == "staff" and existing.get("active") is True, "A planned demo staff account is disabled or has changed role. It was not reactivated or altered.")
            require(existing.get("name") == planned["name"], "A planned demo staff account was renamed. Its password was not changed.")
            if saved and saved.get("password"):
                require(saved.get("id") == existing.get("id"), "A saved staff identity no longer matches the server. No password was changed.")
                continue
            # Recover only a script-owned account whose create response was lost:
            # its absent-before-create plan was saved before the original mutation.
            require(planned.get("absentAtPlanning") is True, "An existing staff account has no known test password. It was not changed.")
            result = api.ok("PATCH", "/api/admin/team/" + existing["id"], headers=manager_headers, data={"resetPassword": True})
        else:
            result = api.ok("POST", "/api/admin/team", headers=manager_headers, data={"name": planned["name"], "username": planned["username"]})
            accounts_created += 1
        require(isinstance(result.get("password"), str) and len(result["password"]) >= 12, "A generated demo staff password was missing from the one-time response.")
        member = result["user"]
        credential = {"id": member["id"], "name": member["name"], "username": member["username"], "password": result["password"]}
        saved_by_username[credential["username"]] = credential
        state["staff"] = list(saved_by_username.values())
        save_private(config["outputPath"], state)
    credentials = [saved_by_username[planned["username"]] for planned in state["plannedStaff"]]
    require(len(credentials) == 5, "Five test staff credentials were not available.")
    report["staffAccountsCreatedThisRun"] = accounts_created
    report["staffAccountsVerified"] = 5
    passed("Five dedicated staff accounts provisioned or safely resumed")

    staff_sessions = []
    for account in credentials:
        staff_token, user = login(api, account["username"], account["password"], "staff")
        staff_sessions.append((staff_token, user))
        for path in ("/api/admin/dashboard", "/api/admin/messages", "/api/admin/team"):
            status, response = api.call("GET", path, headers=auth(staff_token))
            require(status == 403, "A check-in staff account could access a manager-only endpoint.")
            require("guests" not in response and "messages" not in response and "team" not in response, "A forbidden response exposed private lists.")
    passed("Every staff login remains check-in only; guest lists, messages and team administration denied")

    dashboard = api.ok("GET", "/api/admin/dashboard", headers=manager_headers)
    guests = dashboard.get("guests", [])
    seeded = [guest for guest in guests if guest.get("name") in SEEDED_NAMES and guest.get("phone") in SEEDED_PHONES and guest.get("status") == "confirmed"]
    require(bool(seeded), "No confirmed guest from the known fictional seed was available. Real invitees were not scanned.")
    previous = state.get("verifiedAdmission")
    replay = False
    selected = None
    if previous:
        selected = next((guest for guest in seeded if guest.get("id") == previous.get("guestId")), None)
        if selected and selected.get("checkedInAt") == previous.get("checkedInAt") and selected.get("checkedInBy") == previous.get("checkedInBy"):
            replay = True
        else:
            selected = None
    if selected is None:
        selected = next((guest for guest in seeded if not guest.get("checkedInAt")), None)
        require(selected is not None, "Every known confirmed fictional pass is already redeemed. No admissions were reset and no real guest was scanned.")
    invite_token = fragment_token(selected.get("inviteUrl"), "rsvp")
    pass_token = fragment_token(selected.get("passUrl"), "pass")
    state["selectedDemoGuest"] = {"id": selected["id"], "inviteUrl": selected["inviteUrl"], "passUrl": selected["passUrl"]}
    save_private(config["outputPath"], state)

    guest_view = api.ok("GET", "/api/guest", headers={"X-Guest-Token": invite_token})
    require(guest_view.get("guest", {}).get("id") == selected["id"] and "phone" not in guest_view["guest"], "Guest header authorization did not return only the intended safe record.")
    status, _ = api.call("GET", "/api/guest")
    require(status in (401, 404), "Guest information was available without its bearer header.")
    pass_view = api.ok("GET", "/api/pass", headers={"X-Pass-Token": pass_token})
    qr = pass_view.get("guest", {}).get("qrPayload")
    require(qr == "VAW1:" + pass_token and pass_view["guest"].get("name") == selected["name"], "The named-pass data did not contain the expected unique QR payload.")
    status, _ = api.call("GET", "/api/pass", headers={"X-Pass-Token": invite_token})
    require(status == 404, "An invitation token was incorrectly accepted as a pass token.")
    passed("Guest/header privacy and distinct named-pass QR data retrieval")
    report["cardDownloadScope"] = "Pass-data endpoint verified. The frontend-generated branded PNG requires browser verification."

    barrier = threading.Barrier(2)
    def scan(index):
        barrier.wait(timeout=10)
        return api.ok("POST", "/api/checkin", headers=auth(staff_sessions[index][0]), data={"code": qr})

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(scan, index) for index in (0, 1)]
        results = [future.result(timeout=45) for future in futures]
    outcomes = sorted(result.get("status", "") for result in results)
    if replay:
        require(outcomes == ["duplicate", "duplicate"], "A previously verified admission was unexpectedly accepted again.")
        accepted = previous
        report["concurrencyVerification"] = "Previously verified one-winner concurrency; this rerun confirmed two duplicate rejections."
    else:
        require(outcomes == ["accepted", "duplicate"], "Concurrent scans did not produce exactly one acceptance and one duplicate rejection.")
        accepted = next(result for result in results if result["status"] == "accepted")
        require(accepted.get("checkedInBy") in {staff_sessions[0][1]["name"], staff_sessions[1][1]["name"]}, "Admission did not identify the staff member who scanned it.")
        require(bool(accepted.get("checkedInAt")), "Admission did not retain a timestamp.")
        report["concurrencyVerification"] = "Exactly one acceptance and one duplicate rejection across two staff sessions."
    for result in results:
        require(result.get("checkedInAt") == accepted["checkedInAt"] and result.get("checkedInBy") == accepted["checkedInBy"], "Duplicate scanning lost the original operator or time.")
        require("phone" not in result.get("guest", {}) and "passToken" not in result.get("guest", {}), "The scanner exposed unnecessary private guest fields.")
    state["verifiedAdmission"] = {"guestId": selected["id"], "checkedInAt": accepted["checkedInAt"], "checkedInBy": accepted["checkedInBy"], "verifiedAt": stamp()}
    save_private(config["outputPath"], state)
    passed("Concurrent admission is single-use and duplicate shows original operator/time")

    # New session for a third staff member proves the record is shared on the server.
    third = credentials[2]
    fresh_staff_token, _ = login(api, third["username"], third["password"], "staff")
    duplicate = api.ok("POST", "/api/checkin", headers=auth(fresh_staff_token), data={"code": qr})
    require(duplicate.get("status") == "duplicate" and duplicate.get("checkedInAt") == accepted["checkedInAt"] and duplicate.get("checkedInBy") == accepted["checkedInBy"], "A fresh third-staff login did not see the persistent original admission.")
    passed("Fresh third-staff login rejects reuse with identical attribution")
    fresh_manager_token, _ = login(api, config["adminUsername"], config["adminPassword"], "admin")
    persisted = api.ok("GET", "/api/admin/dashboard", headers=auth(fresh_manager_token))
    saved_guest = next((guest for guest in persisted.get("guests", []) if guest.get("id") == selected["id"]), None)
    require(saved_guest is not None and saved_guest.get("checkedInAt") == accepted["checkedInAt"] and saved_guest.get("checkedInBy") == accepted["checkedInBy"], "A fresh manager login did not see the same saved admission.")
    viewed = api.ok("GET", "/api/pass", headers={"X-Pass-Token": pass_token})
    require(viewed.get("guest", {}).get("checkedInAt") == accepted["checkedInAt"], "The guest pass view did not reflect the redeemed server record.")
    passed("Fresh manager and guest views confirm persistent redemption")

    report.update(status="passed", completedAt=stamp(), checksPassed=len(tests), fictionalPassesRedeemedThisRun=0 if replay else 1,
                  confirmedGuests=persisted.get("summary", {}).get("confirmed"), checkedInGuests=persisted.get("summary", {}).get("checkedIn"),
                  credentialsFileMode="0600", outboundSmsSent=0, purgeExecuted=False)
    state["lastVerifiedAt"] = report["completedAt"]
    state["reportPath"] = str(report_path)
    save_private(config["outputPath"], state)
    save_private(report_path, report)
    return report


def main():
    try:
        config = read_private_config()
        report = run(config)
        # This report contains only check descriptions/counts, never private values.
        print(json.dumps(report, indent=2), flush=True)
        return 0
    except SmokeFailure as error:
        print(json.dumps({"status": "failed", "message": str(error), "credentialsPrinted": False}), flush=True)
        return 1
    except KeyboardInterrupt:
        print(json.dumps({"status": "cancelled", "message": "Resume with the same private output file to avoid duplicate test accounts."}), flush=True)
        return 130
    except Exception as error:
        # Do not print tracebacks: urllib/request exceptions can contain headers/URLs.
        print(json.dumps({"status": "failed", "message": "Unexpected smoke-test failure; no private response content was printed.", "errorType": type(error).__name__}), flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
