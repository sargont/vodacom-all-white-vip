"""Role-scoped event operations. No SMS provider is configured or contacted."""
import json
import os
import re
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

from fastapi import Body, Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, delete, event as sql_event, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from .models import Activity, Base, Guest, Message, PurgeReceipt, Session, Setting, User
from .security import clean_photo, digest, hash_password, normalize_name, normalize_phone, token, verify_password

UTC = timezone.utc
DEFAULT_END = "2026-12-13T03:00:00+02:00"


def uid():
    return str(uuid.uuid4())


def utc(value):
    return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value


def iso(value):
    return utc(value).isoformat() if value else None


def parse_time(value):
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if result.tzinfo is None:
            raise ValueError()
        return result.astimezone(UTC)
    except (TypeError, ValueError):
        raise HTTPException(422, "Use a complete date and time including a timezone offset.")


def create_app(database_url=None, *, clock=None, admin_password=None, demo_mode=None, start_scheduler=True):
    now = clock or (lambda: datetime.now(UTC))
    database_url = database_url or os.getenv("DATABASE_URL")
    if os.getenv("RENDER", "false").lower() in {"true", "1"}:
        if not database_url or not database_url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
            raise RuntimeError("Hosted Render runtime requires a PostgreSQL DATABASE_URL. Ephemeral SQLite is not permitted.")
    database_url = database_url or "sqlite:///./event-demo.db"
    if database_url.startswith("postgres://"):
        database_url = database_url.replace("postgres://", "postgresql+psycopg://", 1)
    elif database_url.startswith("postgresql://"):
        database_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    is_sqlite = database_url.startswith("sqlite")
    engine = create_engine(database_url, pool_pre_ping=True, hide_parameters=True, connect_args={"check_same_thread": False, "timeout": 20} if is_sqlite else {})
    if is_sqlite:
        @sql_event.listens_for(engine, "connect")
        def configure_sqlite(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA secure_delete=ON")
            connection.execute("PRAGMA busy_timeout=20000")
            connection.execute("PRAGMA journal_mode=WAL")
    Base.metadata.create_all(engine)
    Db = sessionmaker(engine, expire_on_commit=False)
    frontend_url = os.getenv("FRONTEND_URL", "http://localhost:5173/").rstrip("/") + "/"
    demo = demo_mode if demo_mode is not None else os.getenv("DEMO_MODE", "false").lower() == "true"
    purge_lock = threading.RLock()
    stop_scheduler = threading.Event()
    login_attempts = defaultdict(deque)
    rate_lock = threading.Lock()
    dummy_password = hash_password(secrets.token_urlsafe(32))

    def event_config(db):
        row = db.get(Setting, "event")
        return json.loads(row.value)

    def is_purged(db):
        row = db.get(Setting, "purged")
        return row is not None and row.value == "true"

    with Db() as db:
        if not db.get(Setting, "event"):
            ends = parse_time(os.getenv("EVENT_END", DEFAULT_END))
            config = {
                "name": "Vodacom All White Fashion Festival",
                "date": "2026-12-12", "venue": "Thaba Bosiu Cultural Village",
                "arrivalTime": "From 10:00 AM", "endsAt": ends.isoformat(),
                "entranceInstructions": "Present your personal QR pass at the Vodacom VIP entrance. After your pass is scanned, collect your wristband for VIP tent access.",
                "purgeAt": (ends + timedelta(days=7)).isoformat(), "capacity": 300,
                "timezone": "Africa/Maseru", "detailsConfirmed": False,
            }
            db.add(Setting(key="event", value=json.dumps(config)))
            db.add(Setting(key="purged", value="false"))
            db.commit()
        # Upgrade only untouched defaults from the first demo build; preserve manager edits.
        event_row = db.get(Setting, "event")
        persisted = json.loads(event_row.value)
        if "entranceInstructions" not in persisted:
            persisted["entranceInstructions"] = "Present your personal QR pass at the Vodacom VIP entrance. After your pass is scanned, collect your wristband for VIP tent access."
            if persisted.get("arrivalTime") == "VIP arrival time to be confirmed":
                persisted["arrivalTime"] = "From 10:00 AM"
            event_row.value = json.dumps(persisted)
            db.commit()
        password = admin_password if admin_password is not None else os.getenv("ADMIN_PASSWORD")
        username = os.getenv("ADMIN_USERNAME", "sales.manager").strip().lower()
        if password and not is_purged(db) and not db.scalar(select(User).where(User.username == username)):
            if len(password) < 12:
                raise RuntimeError("ADMIN_PASSWORD must contain at least 12 characters.")
            db.add(User(id=uid(), username=username, name=os.getenv("ADMIN_NAME", "Sales Manager"), role="admin", password_hash=hash_password(password), active=True, created_at=now()))
            db.commit()

    def purge_due():
        """Independent timer and every API request enforce the same deadline."""
        with purge_lock, Db() as db:
            if is_purged(db) or now() < parse_time(event_config(db)["purgeAt"]):
                return False
            # All write endpoints lock this row first. Purging cannot race an in-flight mutation.
            db.execute(select(Setting).where(Setting.key == "event").with_for_update())
            db.expire_all()
            if is_purged(db):
                return False
            if now() < parse_time(event_config(db)["purgeAt"]):
                return False
            receipt = PurgeReceipt(id=uid(), purged_at=now(),
                guests_deleted=db.scalar(select(func.count()).select_from(Guest)) or 0,
                photos_deleted=db.scalar(select(func.count()).select_from(Guest).where(Guest.photo_data.is_not(None))) or 0,
                messages_deleted=db.scalar(select(func.count()).select_from(Message)) or 0,
                sessions_deleted=db.scalar(select(func.count()).select_from(Session)) or 0,
                users_deleted=db.scalar(select(func.count()).select_from(User)) or 0,
                activities_deleted=db.scalar(select(func.count()).select_from(Activity)) or 0)
            for model in (Message, Activity, Session, Guest, User):
                db.execute(delete(model))
            db.get(Setting, "purged").value = "true"
            db.add(receipt)
            db.commit()
            with rate_lock:
                login_attempts.clear()
            return True

    def maintenance_loop():
        while not stop_scheduler.wait(60):
            try:
                purge_due()
                with Db() as db:
                    db.execute(delete(Session).where(Session.expires_at <= now()))
                    db.commit()
            except Exception:
                # Do not log exception bodies that could contain SQL parameter values.
                import logging
                logging.getLogger("event_api").error("Event retention maintenance failed; inspect database availability.")

    @asynccontextmanager
    async def lifespan(_):
        purge_due()
        thread = None
        if start_scheduler:
            thread = threading.Thread(target=maintenance_loop, daemon=True, name="event-retention")
            thread.start()
        yield
        stop_scheduler.set()
        if thread:
            thread.join(timeout=2)

    app = FastAPI(title="All White VIP API", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    origins = [o.strip().rstrip("/") for o in os.getenv("CORS_ORIGINS", frontend_url.rstrip("/")).split(",") if o.strip()]
    # CORS origins contain only scheme + host, never a GitHub Pages repository path.
    origins = list({f"{urlparse(o).scheme}://{urlparse(o).netloc}" for o in origins})
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "PATCH", "OPTIONS"], allow_headers=["Authorization", "Content-Type", "X-Guest-Token", "X-Pass-Token"], allow_credentials=False)
    app.state.Db = Db
    app.state.engine = engine
    app.state.purge_due = purge_due

    @app.middleware("http")
    async def privacy_headers(request, call_next):
        if request.method in {"POST", "PATCH", "PUT"}:
            size = 0
            chunks = []
            async for chunk in request.stream():
                size += len(chunk)
                if size > 3_000_000:
                    return JSONResponse({"detail": "Request is too large. Photos must be smaller than 2 MB."}, 413)
                chunks.append(chunk)
            request._body = b"".join(chunks)
        # Health checks also run expiry enforcement, so an external scheduler can wake a sleeping service.
        purge_due()
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store, private"
        response.headers["Pragma"] = "no-cache"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    def get_db():
        with Db() as db:
            yield db

    def ensure_active(db):
        if is_purged(db):
            raise HTTPException(410, "This event has closed and its personal data has been deleted.")
        if now() >= parse_time(event_config(db)["purgeAt"]):
            raise HTTPException(410, "This event has closed. Personal data is no longer accessible.")

    def lock_event(db):
        db.execute(select(Setting).where(Setting.key == "event").with_for_update())
        ensure_active(db)

    def auth_user(request: Request, db=Depends(get_db)):
        if request.method in {"POST", "PATCH", "DELETE"}:
            lock_event(db)
        ensure_active(db)
        header = request.headers.get("authorization", "")
        if not header.startswith("Bearer ") or len(header) > 160:
            raise HTTPException(401, "Sign in to continue.")
        session = db.get(Session, digest(header[7:]))
        if not session or utc(session.expires_at) <= now():
            raise HTTPException(401, "Your session has expired. Please sign in again.")
        user = db.get(User, session.user_id)
        if not user or not user.active:
            raise HTTPException(401, "This staff account is no longer active.")
        return user

    def admin(user=Depends(auth_user)):
        if user.role != "admin":
            raise HTTPException(403, "Only the sales manager can access this area.")
        return user

    def scanner(user=Depends(auth_user)):
        if user.role not in {"admin", "staff"}:
            raise HTTPException(403, "Check-in access is required.")
        return user

    def user_json(user):
        return {"id": user.id, "name": user.name, "username": user.username, "role": user.role, "active": user.active}

    def add_activity(db, kind, *, guest=None, staff=None, detail=""):
        db.add(Activity(id=uid(), type=kind, guest_id=guest.id if guest else None, name=guest.name if guest else "", staff_id=staff.id if staff else None, staff_name=staff.name if staff else "", detail=detail, created_at=now()))

    def guest_json(guest, *, privileged=False):
        result = {"id": guest.id, "name": guest.name, "company": guest.company, "status": guest.status,
            "photoDataUrl": guest.photo_data, "checkedInAt": iso(guest.checked_in_at), "checkedInBy": guest.checked_in_name,
            "passToken": guest.pass_token, "passUrl": frontend_url + "#pass=" + guest.pass_token if guest.pass_token else None,
            "qrPayload": "VAW1:" + guest.pass_token if guest.pass_token else None, "rsvpAt": iso(guest.rsvp_at)}
        if privileged:
            result.update(phone=guest.phone, inviteUrl=frontend_url + "#rsvp=" + guest.invite_token, createdAt=iso(guest.created_at))
        return result

    def message_json(item):
        return {"id": item.id, "kind": item.kind, "recipient": item.recipient, "name": item.name,
                "text": item.text, "link": item.link, "status": item.status, "createdAt": iso(item.created_at)}

    def add_message(db, guest, kind, config):
        if kind == "invitation":
            link = frontend_url + "#rsvp=" + guest.invite_token
            display_date = datetime.strptime(config["date"], "%Y-%m-%d").strftime("%d %B %Y")
            text = f"Hello {guest.name}, Vodacom Lesotho invites you to the VIP tent at {config['name']} on {display_date}. Please RSVP here: {link} Your invitation is personal."
        else:
            link = frontend_url + "#pass=" + guest.pass_token
            text = f"Thank you, {guest.name}. Your Vodacom All White VIP RSVP is confirmed. View and download your named QR pass: {link} Show it at VIP check-in to collect your wristband. One admission only."
        item = Message(id=uid(), guest_id=guest.id, kind=kind, recipient=guest.phone, name=guest.name, text=text, link=link, status="copy_ready", created_at=now())
        db.add(item)
        return item

    def allocated_count(db, excluding=None):
        # A wristband already issued still occupies a place even if its QR is later revoked.
        query = select(func.count()).select_from(Guest).where(or_(Guest.status.in_(["invited", "confirmed"]), Guest.checked_in_at.is_not(None)))
        if excluding:
            query = query.where(Guest.id != excluding)
        return db.scalar(query) or 0

    def dashboard(db):
        guests = list(db.scalars(select(Guest).order_by(Guest.created_at, Guest.name)))
        config = event_config(db)
        active = [g for g in guests if g.status != "revoked"]
        summary = {"invited": len(active), "confirmed": sum(g.status == "confirmed" for g in active),
            "declined": sum(g.status == "declined" for g in active), "pending": sum(g.status == "invited" for g in active),
            "checkedIn": sum(g.checked_in_at is not None for g in guests), "capacity": config["capacity"],
            "revoked": sum(g.status == "revoked" for g in guests), "allocated": allocated_count(db)}
        summary["available"] = max(0, config["capacity"] - summary["allocated"])
        activity = [{"id": a.id, "type": a.type, "name": a.name, "staffName": a.staff_name, "createdAt": iso(a.created_at), "detail": a.detail} for a in db.scalars(select(Activity).order_by(Activity.created_at.desc()).limit(100))]
        return {"event": config, "summary": summary, "guests": [guest_json(g, privileged=True) for g in guests], "activity": activity}

    @app.get("/health")
    @app.get("/api/health")
    def health():
        return {"status": "ok", "service": "all-white-vip"}

    @app.get("/api/config")
    def config(db=Depends(get_db)):
        data = event_config(db)
        return {"event": data, "demoMode": demo, "smsMode": "copy_only", "purged": is_purged(db),
                "eventName": data["name"], "eventDate": data["date"], "eventEnd": data["endsAt"],
                "venue": data["venue"], "arrivalTime": data["arrivalTime"], "entranceInstructions": data.get("entranceInstructions", ""), "capacity": data["capacity"], "purgeAt": data["purgeAt"]}

    @app.post("/api/auth/login")
    def login(request: Request, payload: dict = Body(...), db=Depends(get_db)):
        username = str(payload.get("username", "")).strip().lower()[:80]
        password = str(payload.get("password", ""))
        # Check aggregate IP limits before any expensive password operation or event-row lock.
        # Neither key contains a raw username or client address.
        ip_key = "ip:" + digest(request.client.host if request.client else "unknown")
        user_key = "user:" + digest(username)
        with rate_lock:
            cutoff = time.monotonic() - 600
            for key, limit in ((ip_key, 60), (user_key, 12)):
                attempts = login_attempts[key]
                while attempts and attempts[0] < cutoff:
                    attempts.popleft()
                if len(attempts) >= limit:
                    raise HTTPException(429, "Too many sign-in attempts. Try again in 10 minutes.")
            for key in (ip_key, user_key):
                login_attempts[key].append(time.monotonic())
            if len(login_attempts) > 10000:
                # Prefer pruning stale keys; retain the current IP aggregate so changing
                # usernames cannot evict the limiter used by that same client.
                stale = [key for key, attempts in login_attempts.items() if not attempts or attempts[-1] < cutoff]
                for key in stale:
                    login_attempts.pop(key, None)
                if len(login_attempts) > 10000:
                    for key in list(login_attempts):
                        if key not in (ip_key, user_key):
                            login_attempts.pop(key, None)
                            break
        ensure_active(db)
        user = db.scalar(select(User).where(User.username == username))
        verified_hash = user.password_hash if user else dummy_password
        good_password = verify_password(password, verified_hash)
        if not good_password or not user or not user.active:
            raise HTTPException(401, "The username or password is incorrect.")
        # Only authenticated logins briefly serialize with event mutations. Recheck the
        # account under the lock in case it was disabled/reset during password hashing.
        lock_event(db)
        db.refresh(user)
        if not user.active or not secrets.compare_digest(user.password_hash, verified_hash):
            raise HTTPException(401, "This account changed while you were signing in. Please try again.")
        value = token()
        expires = now() + timedelta(hours=12)
        db.add(Session(token_hash=digest(value), user_id=user.id, expires_at=expires))
        db.commit()
        with rate_lock:
            login_attempts.pop(user_key, None)
        return {"token": value, "user": user_json(user), "expiresAt": iso(expires)}

    @app.get("/api/auth/me")
    def me(user=Depends(auth_user)):
        return {"user": user_json(user)}

    @app.post("/api/auth/logout")
    def logout(request: Request, user=Depends(auth_user), db=Depends(get_db)):
        db.execute(delete(Session).where(Session.token_hash == digest(request.headers["authorization"][7:])))
        db.commit()
        return {"ok": True}

    @app.get("/api/admin/dashboard")
    def get_dashboard(user=Depends(admin), db=Depends(get_db)):
        return dashboard(db)

    @app.patch("/api/admin/event")
    def update_event(payload: dict = Body(...), user=Depends(admin), db=Depends(get_db)):
        config = event_config(db)
        try:
            for key in ("name", "venue", "arrivalTime"):
                if key in payload:
                    config[key] = normalize_name(payload[key], 150)
            if "entranceInstructions" in payload:
                config["entranceInstructions"] = normalize_name(payload["entranceInstructions"], 600, True)
            if "date" in payload:
                datetime.strptime(payload["date"], "%Y-%m-%d")
                config["date"] = payload["date"]
            if "capacity" in payload:
                if isinstance(payload["capacity"], bool) or not isinstance(payload["capacity"], (str, int)) or not re.fullmatch(r"\d+", str(payload["capacity"])):
                    raise ValueError("Capacity must be a whole number.")
                capacity = int(payload["capacity"])
                if not 1 <= capacity <= 2000:
                    raise ValueError("Capacity must be between 1 and 2,000.")
                active_count = allocated_count(db)
                if capacity < active_count:
                    raise ValueError("Capacity cannot be lower than the current invited and confirmed guest count.")
                config["capacity"] = capacity
            if "endsAt" in payload:
                end = parse_time(payload["endsAt"])
                if end <= now():
                    raise ValueError("Choose an event end time in the future.")
                config["endsAt"] = end.isoformat()
                config["purgeAt"] = (end + timedelta(days=7)).isoformat()
            if "detailsConfirmed" in payload:
                if not isinstance(payload["detailsConfirmed"], bool):
                    raise ValueError("detailsConfirmed must be true or false.")
                config["detailsConfirmed"] = payload["detailsConfirmed"]
            event_start = datetime.fromisoformat(config["date"] + "T00:00:00+02:00")
            if parse_time(config["endsAt"]) <= event_start:
                raise ValueError("The event end must be after the beginning of the event date.")
        except (ValueError, TypeError) as error:
            raise HTTPException(422, str(error))
        db.get(Setting, "event").value = json.dumps(config)
        add_activity(db, "event_updated", staff=user, detail="Event details updated.")
        db.commit()
        return {"event": config}

    def import_rows(db, rows, commit, user):
        if not isinstance(rows, list) or not 1 <= len(rows) <= 2000:
            raise HTTPException(422, "Upload between 1 and 2,000 rows.")
        config = event_config(db)
        if now() >= parse_time(config["endsAt"]):
            raise HTTPException(410, "Invitations have closed for this event.")
        existing = set(db.scalars(select(Guest.phone)))
        seen = set()
        cleaned, errors = [], []
        for index, row in enumerate(rows, start=2):
            try:
                if not isinstance(row, dict):
                    raise ValueError("Each spreadsheet row must have name and phone columns.")
                name = normalize_name(row.get("name"))
                phone = normalize_phone(row.get("phone"))
                company = normalize_name(row.get("company") or "", 120, True)
                if phone in seen:
                    raise ValueError("This number appears more than once in the spreadsheet.")
                if phone in existing:
                    raise ValueError("This number is already on the event guest list.")
                seen.add(phone)
                cleaned.append({"name": name, "phone": phone, "company": company})
            except ValueError as error:
                errors.append({"row": index, "message": str(error)})
        active_count = allocated_count(db)
        if active_count + len(cleaned) > config["capacity"]:
            errors.append({"row": 0, "message": f"This upload would exceed the {config['capacity']}-guest capacity. {max(0,config['capacity']-active_count)} places are available."})
        result = {"valid": not errors, "errors": errors, "rows": cleaned, "imported": 0}
        if not commit or errors:
            return result
        # Serialize imports/capacity decisions across concurrent manager requests.
        db.execute(select(Setting).where(Setting.key == "event").with_for_update())
        active_count = allocated_count(db)
        if active_count + len(cleaned) > config["capacity"]:
            raise HTTPException(409, "Another upload used the remaining places. Refresh and preview this upload again.")
        guests, messages = [], []
        for row in cleaned:
            invite = token()
            guest = Guest(id=uid(), **row, status="invited", invite_token=invite, invite_hash=digest(invite), created_at=now())
            db.add(guest)
            try:
                db.flush()
            except IntegrityError:
                db.rollback()
                raise HTTPException(409, "One of these numbers was just added by another upload. Refresh and preview again.")
            messages.append(add_message(db, guest, "invitation", config))
            guests.append(guest)
        add_activity(db, "import", staff=user, detail=f"{len(guests)} invitations prepared. SMS not sent.")
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "One of these numbers was just added by another upload. Refresh and preview again.")
        result.update(imported=len(guests), guests=[guest_json(g, privileged=True) for g in guests], messages=[message_json(m) for m in messages])
        return result

    @app.post("/api/admin/import")
    def guest_import(payload: dict = Body(...), user=Depends(admin), db=Depends(get_db)):
        if not isinstance(payload.get("commit", False), bool):
            raise HTTPException(422, "commit must be true or false.")
        return import_rows(db, payload.get("rows"), payload.get("commit", False), user)

    @app.get("/api/admin/messages")
    def get_messages(user=Depends(admin), db=Depends(get_db)):
        return {"messages": [message_json(m) for m in db.scalars(select(Message).order_by(Message.created_at.desc()))]}

    @app.post("/api/admin/messages/{message_id}/copied")
    def copied(message_id: str, user=Depends(admin), db=Depends(get_db)):
        message = db.get(Message, message_id)
        if not message:
            raise HTTPException(404, "Message not found.")
        message.status = "copied"
        db.commit()
        return {"message": message_json(message)}

    @app.get("/api/admin/team")
    def get_team(user=Depends(admin), db=Depends(get_db)):
        team = []
        for member in db.scalars(select(User).where(User.role == "staff").order_by(User.created_at)):
            row = user_json(member)
            row["checkins"] = db.scalar(select(func.count()).select_from(Guest).where(Guest.checked_in_by == member.id))
            team.append(row)
        return {"team": team}

    @app.post("/api/admin/team")
    def create_team(payload: dict = Body(...), user=Depends(admin), db=Depends(get_db)):
        try:
            name = normalize_name(payload.get("name"))
        except ValueError as error:
            raise HTTPException(422, str(error))
        username = str(payload.get("username") or re.sub(r"[^a-z0-9]+", ".", name.lower()).strip(".")).lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,39}", username):
            raise HTTPException(422, "Use a username of 3–40 letters, digits, dots, hyphens or underscores.")
        password = payload.get("password") or secrets.token_urlsafe(15)
        if not isinstance(password, str) or not 12 <= len(password) <= 256:
            raise HTTPException(422, "Use a password of at least 12 characters.")
        if db.scalar(select(User).where(User.username == username)):
            raise HTTPException(409, "That username is already in use.")
        member = User(id=uid(), name=name, username=username, role="staff", password_hash=hash_password(password), active=True, created_at=now())
        db.add(member)
        add_activity(db, "team_created", staff=user, detail=f"Check-in account created for {name}.")
        db.commit()
        return {"user": user_json(member), "password": password}

    @app.patch("/api/admin/team/{member_id}")
    def update_team(member_id: str, payload: dict = Body(...), user=Depends(admin), db=Depends(get_db)):
        member = db.get(User, member_id)
        if not member or member.role != "staff":
            raise HTTPException(404, "Check-in team member not found.")
        password = None
        if "active" in payload:
            if not isinstance(payload["active"], bool):
                raise HTTPException(422, "active must be true or false.")
            member.active = payload["active"]
        if payload.get("resetPassword"):
            password = secrets.token_urlsafe(15)
            member.password_hash = hash_password(password)
        # Revocation and password resets immediately invalidate every existing session.
        if not member.active or password:
            db.execute(delete(Session).where(Session.user_id == member.id))
        add_activity(db, "team_updated", staff=user, detail=f"Check-in account updated for {member.name}.")
        db.commit()
        result = {"user": user_json(member)}
        if password:
            result["password"] = password
        return result

    def find_guest(db, value, pass_link=False):
        ensure_active(db)
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", value):
            raise HTTPException(404, "This invitation or pass is not valid.")
        field = Guest.pass_hash if pass_link else Guest.invite_hash
        guest = db.scalar(select(Guest).where(field == digest(value)))
        if not guest or guest.status == "revoked":
            raise HTTPException(404, "This invitation or pass is not valid.")
        return guest

    def get_guest(invite_token: str, db=Depends(get_db)):
        guest = find_guest(db, invite_token)
        return {"event": event_config(db), "guest": guest_json(guest)}

    def rsvp(invite_token: str, payload: dict = Body(...), db=Depends(get_db)):
        lock_event(db)
        guest = find_guest(db, invite_token)
        config = event_config(db)
        if now() >= parse_time(config["endsAt"]):
            raise HTTPException(410, "RSVP has closed for this event.")
        if guest.checked_in_at:
            raise HTTPException(409, "This pass has already been admitted. Ask the VIP team if you need help.")
        status = payload.get("status")
        if status not in {"confirmed", "declined"}:
            raise HTTPException(422, "Choose confirmed or declined.")
        try:
            name = normalize_name(payload.get("name", guest.name))
        except ValueError as error:
            raise HTTPException(422, str(error))
        photo = guest.photo_data
        consent_at = guest.photo_consent_at
        if payload.get("photoDataUrl"):
            if payload.get("photoConsent") is not True:
                raise HTTPException(422, "Please explicitly consent before sharing a photo. A photo is optional.")
            try:
                photo = clean_photo(payload["photoDataUrl"])
            except ValueError as error:
                raise HTTPException(422, str(error))
            consent_at = now()
        elif "photoDataUrl" in payload or payload.get("removePhoto"):
            photo, consent_at = None, None
        if status == "confirmed":
            # Lock the event row so simultaneous responses cannot exceed capacity.
            db.execute(select(Setting).where(Setting.key == "event").with_for_update())
            if allocated_count(db, excluding=guest.id) >= config["capacity"]:
                raise HTTPException(409, "The VIP guest list is full. Please contact your Vodacom host.")
            if not guest.pass_token:
                guest.pass_token = token()
                guest.pass_hash = digest(guest.pass_token)
            new_confirmation = guest.status != "confirmed"
            guest.name, guest.status = name, status
            guest.photo_data, guest.photo_consent_at = photo, consent_at
            guest.rsvp_at = now()
            if new_confirmation:
                add_message(db, guest, "pass_ready", config)
                add_activity(db, "rsvp_confirmed", guest=guest, detail="RSVP confirmed; named pass prepared.")
        else:
            guest.name, guest.status, guest.rsvp_at = name, status, now()
            guest.pass_token = guest.pass_hash = guest.photo_data = guest.photo_consent_at = None
            # Previously copied links remain outside the system, but their tokens cease to work.
            db.execute(delete(Message).where(Message.guest_id == guest.id, Message.kind == "pass_ready"))
            add_activity(db, "rsvp_declined", guest=guest, detail="Invitation declined.")
        db.commit()
        return {"event": config, "guest": guest_json(guest)}

    def get_pass(pass_token: str, db=Depends(get_db)):
        guest = find_guest(db, pass_token, True)
        config = event_config(db)
        if now() >= parse_time(config["endsAt"]):
            raise HTTPException(410, "This event has ended. Your VIP pass has expired.")
        if guest.status != "confirmed":
            raise HTTPException(404, "This pass is no longer active.")
        return {"event": config, "guest": guest_json(guest)}

    @app.get("/api/guest")
    def get_guest_by_header(request: Request, db=Depends(get_db)):
        return get_guest(request.headers.get("x-guest-token", ""), db)

    @app.post("/api/guest")
    def rsvp_by_header(request: Request, payload: dict = Body(...), db=Depends(get_db)):
        return rsvp(request.headers.get("x-guest-token", ""), payload, db)

    @app.get("/api/pass")
    def get_pass_by_header(request: Request, db=Depends(get_db)):
        return get_pass(request.headers.get("x-pass-token", ""), db)

    # Deprecated compatibility routes are opt-in only. New clients keep bearer
    # secrets in URL fragments and request headers, never in server request paths.
    if os.getenv("ALLOW_LEGACY_TOKEN_PATHS", "false").lower() == "true":
        app.add_api_route("/api/guest/{invite_token}", get_guest, methods=["GET"], include_in_schema=False)
        app.add_api_route("/api/guest/{invite_token}", rsvp, methods=["POST"], include_in_schema=False)
        app.add_api_route("/api/pass/{pass_token}", get_pass, methods=["GET"], include_in_schema=False)

    @app.post("/api/admin/guests/{guest_id}/revoke")
    def revoke(guest_id: str, user=Depends(admin), db=Depends(get_db)):
        guest = db.get(Guest, guest_id)
        if not guest:
            raise HTTPException(404, "Guest not found.")
        if guest.checked_in_at:
            raise HTTPException(409, "This guest has already received a wristband. Their admission cannot be revoked or reset.")
        guest.status, guest.pass_token, guest.pass_hash, guest.photo_data = "revoked", None, None, None
        guest.photo_consent_at = None
        db.execute(delete(Message).where(Message.guest_id == guest.id))
        add_activity(db, "invitation_revoked", guest=guest, staff=user, detail="Invitation and pass revoked.")
        db.commit()
        return {"guest": guest_json(guest, privileged=True)}

    def scan_token(code):
        if not isinstance(code, str) or len(code) > 1000:
            return None
        code = code.strip()
        if code.startswith("VAW1:"):
            code = code[5:]
        elif "://" in code:
            values = parse_qs(urlparse(code).fragment)
            code = values.get("pass", [""])[0]
        return code if re.fullmatch(r"[A-Za-z0-9_-]{43}", code) else None

    @app.post("/api/checkin")
    def checkin(payload: dict = Body(...), user=Depends(scanner), db=Depends(get_db)):
        config = event_config(db)
        if now() >= parse_time(config["endsAt"]):
            return {"status": "expired", "message": "This event has ended. Do not issue a wristband."}
        code = scan_token(payload.get("code"))
        guest = db.scalar(select(Guest).where(Guest.pass_hash == digest(code))) if code else None
        if not guest:
            add_activity(db, "scan_invalid", staff=user, detail="An unrecognised pass was rejected.")
            db.commit()
            return {"status": "invalid", "message": "Pass not recognised. Do not issue a wristband."}
        if guest.status != "confirmed":
            return {"status": "not_confirmed", "message": "This pass is not active. Do not issue a wristband."}
        moment = now()
        # One conditional database write wins across all phones and concurrent requests.
        changed = db.execute(update(Guest).where(Guest.id == guest.id, Guest.status == "confirmed", Guest.checked_in_at.is_(None)).values(checked_in_at=moment, checked_in_by=user.id, checked_in_name=user.name), execution_options={"synchronize_session": False})
        accepted = changed.rowcount == 1
        db.expire(guest)
        db.refresh(guest)
        add_activity(db, "checkin_accepted" if accepted else "checkin_duplicate", guest=guest, staff=user, detail="Pass redeemed; issue one wristband." if accepted else "Duplicate scan rejected; do not issue another wristband.")
        db.commit()
        return {"status": "accepted" if accepted else "duplicate", "message": "Welcome. Pass redeemed — issue one VIP wristband." if accepted else "Already admitted. Do not issue another wristband.",
            "guest": {"name": guest.name, "company": guest.company, "photoDataUrl": guest.photo_data},
            "checkedInAt": iso(guest.checked_in_at), "checkedInBy": guest.checked_in_name}

    @app.get("/api/checkin/summary")
    def checkin_summary(user=Depends(scanner), db=Depends(get_db)):
        # Staff get their own aggregate only; never a guest list or phone numbers.
        return {"user": user_json(user), "myCheckins": db.scalar(select(func.count()).select_from(Guest).where(Guest.checked_in_by == user.id)) or 0}

    @app.post("/api/admin/demo/seed")
    def seed_demo(user=Depends(admin), db=Depends(get_db)):
        if not demo:
            raise HTTPException(404, "Not found.")
        if db.scalar(select(func.count()).select_from(Guest)):
            raise HTTPException(409, "The guest list already contains data. Demo guests were not added again.")
        names = ["Mpho Mokoena", "Lerato Molefe", "Thabo Nthunya", "Lineo Ramathe", "Kabelo Lebesa", "Palesa Motseki", "Tsepo Makara", "Nthabiseng Rakuoane", "Neo Mofokeng", "Refiloe Letsie", "Tumelo Makhaba", "Masego Ralebitso"]
        rows = [{"name": name + " (Demo)", "phone": "+26650" + f"{i+1:06d}", "company": ["Maseru Studio", "Maluti Partners", "Mountain View Group"][i % 3]} for i, name in enumerate(names)]
        imported = import_rows(db, rows, True, user)
        if not imported["valid"]:
            raise HTTPException(409, imported["errors"])
        lock_event(db)
        config = event_config(db)
        guests = list(db.scalars(select(Guest).order_by(Guest.created_at, Guest.name)))
        for i, guest in enumerate(guests):
            if i < 7:
                guest.status, guest.rsvp_at = "confirmed", now()
                guest.pass_token = token()
                guest.pass_hash = digest(guest.pass_token)
                add_message(db, guest, "pass_ready", config)
                add_activity(db, "rsvp_confirmed", guest=guest, detail="Fictional demo RSVP.")
            elif i == 7:
                guest.status, guest.rsvp_at = "declined", now()
        db.commit()
        return dashboard(db)

    @app.post("/api/maintenance/purge")
    def purge(request: Request, db=Depends(get_db)):
        secret = os.getenv("PURGE_SECRET", "")
        provided = request.headers.get("authorization", "").removeprefix("Bearer ")
        if not secret or not secrets.compare_digest(provided, secret):
            raise HTTPException(401, "Maintenance authorization required.")
        purge_due()
        receipt = db.scalar(select(PurgeReceipt).order_by(PurgeReceipt.purged_at.desc()).limit(1))
        return {"purged": is_purged(db), "purgeAt": event_config(db)["purgeAt"], "receipt": {"purgedAt": iso(receipt.purged_at), "guestsDeleted": receipt.guests_deleted, "photosDeleted": receipt.photos_deleted, "messagesDeleted": receipt.messages_deleted, "sessionsDeleted": receipt.sessions_deleted, "usersDeleted": receipt.users_deleted, "activitiesDeleted": receipt.activities_deleted} if receipt else None}

    @app.get("/api/privacy/receipt")
    def privacy_receipt(db=Depends(get_db)):
        receipt = db.scalar(select(PurgeReceipt).order_by(PurgeReceipt.purged_at.desc()).limit(1))
        return {"purged": is_purged(db), "purgeAt": event_config(db)["purgeAt"], "purgedAt": iso(receipt.purged_at) if receipt else None}

    return app


app = create_app()
