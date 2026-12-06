# VIP event API

Python 3.12+ / FastAPI / SQLAlchemy. Production state is PostgreSQL; SQLite exists only for local development and automated tests. Every scanner uses the same database. No code contacts an SMS service.

## Run

Install `requirements.txt`, supply the environment variables below, and run:

```sh
uvicorn backend.app:app --host 0.0.0.0 --port 8000 --no-access-log --workers 1
```

Use a dedicated PostgreSQL database when hosted. If `RENDER=true`, startup refuses a missing or non-PostgreSQL connection string instead of falling back to ephemeral SQLite. Public clients keep invitation/pass secrets in browser URL fragments and send them to the API in `X-Guest-Token` / `X-Pass-Token` headers; request paths contain no bearer secret. Access logs remain disabled as a precaution. Database exceptions hide SQL parameters. Do not enable request-header/body logging for guest or check-in endpoints.

| Variable | Meaning |
| --- | --- |
| `DATABASE_URL` | PostgreSQL URI. `postgres://` and `postgresql://` are converted to the psycopg SQLAlchemy driver. |
| `ADMIN_USERNAME` | Bootstrap manager username; default `sales.manager`. |
| `ADMIN_PASSWORD` | Initial manager password, at least 12 characters. No hardcoded password exists. Changing this variable does not silently reset a previously created account. |
| `ADMIN_NAME` | Manager display name; default `Sales Manager`. |
| `FRONTEND_URL` | Complete GitHub Pages application URL including repository path. Used only when constructing invitation/pass links. |
| `CORS_ORIGINS` | Comma-separated allowed browser origins, e.g. `https://sargont.github.io`. Origin matching ignores repository paths. No wildcard or cross-origin credential cookies. |
| `DEMO_MODE` | `true` enables an admin-only, opt-in fictional guest seeder. Does not make login public. |
| `EVENT_END` | Initial event end, including timezone offset. Default `2026-12-13T03:00:00+02:00`; manager can configure before use. |
| `PURGE_SECRET` | Separate random credential for maintenance calls. Never put it in frontend JavaScript. |
| `ALLOW_LEGACY_TOKEN_PATHS` | Default `false`. Tests/legacy clients can explicitly enable old token-in-path aliases; keep disabled on the hosted app to avoid secrets in proxy URLs. |

VIP arrival defaults to **From 10:00 AM**, as confirmed by the event owner, and remains editable. The public festival date/venue and event end should be checked against the VIP programme. `event.detailsConfirmed` begins false. The administrator can edit arrival time and entrance instructions before real invitations are prepared.

## Authentication and roles

`POST /api/auth/login` takes `{username,password}` and returns `{token,user,expiresAt}`. Subsequent staff/manager requests send `Authorization: Bearer <token>`. Staff/manager session tokens are opaque, expire after 12 hours, and are stored only as SHA-256 hashes. Invitation/pass credentials are also retained in the guest/outbox records so the manager can retrieve personal links; the session-token hashing statement does not describe those records. Passwords use PBKDF2-SHA256 with 600,000 iterations and per-account random salts. Login is throttled per username and by aggregate client IP across usernames. Password hashing happens before the event-row lock; successful login briefly locks and rechecks account status/password revision/expiry before session creation. Staff password reset or disabling an account immediately revokes its sessions.

Only the manager can enumerate guests, phone numbers, outbox messages or staff. Check-in users can scan a pass and receive only the guest name, company, optional photo, and original admission name/time. They receive no guest directory. Guest invitation and pass URLs are distinct high-entropy bearer links. Each link authorizes one linked guest record; public endpoints never return a phone number or a guest directory. Anyone holding a forwarded link can use its bearer access, so it must be kept private. Phone OTP and separate identity verification are not implemented. No face recognition is performed.

## API contract

All dates are ISO 8601. Errors return a meaningful HTTP status with `{detail: "..."}`. A failed network call leaves admission **unknown**: the server may have committed redemption before its response was lost. Do not issue a wristband until the outcome is resolved. A retry can show the original admission as a duplicate; use its operator/time for manager escalation and establish whether a wristband was already issued. Never reset the pass to force a second acceptance or infer success from a saved screenshot/local cache.

| Endpoint | Request / response |
| --- | --- |
| `GET /api/config` | `{event:{name,date,venue,arrivalTime,entranceInstructions,endsAt,purgeAt,capacity,timezone,detailsConfirmed},demoMode,smsMode:'copy_only',purged}`. Also returns top-level eventName/eventDate/eventEnd/venue/arrivalTime/entranceInstructions/capacity/purgeAt aliases. |
| `GET /api/auth/me` | `{user:{id,name,username,role,active}}`. |
| `POST /api/auth/logout` | Invalidates the current bearer session. |
| `GET /api/admin/dashboard` | `{event,summary:{invited,confirmed,declined,pending,checkedIn,capacity,revoked,allocated,available},guests,activity}`. `checkedIn` and allocated capacity include every admitted guest. The API rejects revocation after admission; defensive reporting also preserves issued wristbands in legacy/imported admitted-and-revoked states. |
| `PATCH /api/admin/event` | Editable `name,date,venue,arrivalTime,entranceInstructions,endsAt,capacity,detailsConfirmed`. Instructions allow up to 600 characters. End must follow the event date and be in the future; capacity must be a whole number and cannot drop below current invitees. `purgeAt` is always recomputed as exactly seven days after `endsAt`; arbitrary retention is not editable. A purged event cannot be revived. |
| `POST /api/admin/import` | `{rows:[{name,phone,company?}],commit:false}` previews; `commit:true` creates invite records and copyable messages. Response `{valid,errors:[{row,message}],rows,imported,guests?,messages?}`. Whole batch is rejected on any error. Row numbers assume a header row. |
| `GET /api/admin/messages` | `{messages:[{id,kind,recipient,name,text,link,createdAt,status}]}`. Status is `copy_ready` or `copied`, never “sent”. |
| `POST /api/admin/messages/{id}/copied` | Marks manual copy as copied; does not send a message. |
| `GET /api/admin/team` | `{team:[{id,name,username,role,active,checkins}]}`. |
| `POST /api/admin/team` | `{name,username?,password?}` -> `{user,password}`. Random password is generated if omitted; shown only in that response. Creates check-in staff only. |
| `PATCH /api/admin/team/{id}` | `{active?:boolean,resetPassword?:boolean}` -> `{user,password?}`. Cannot edit manager roles. |
| `GET /api/guest` | Send `X-Guest-Token: <inviteToken>`; response `{event,guest}` safe guest view. |
| `POST /api/guest` | Send `X-Guest-Token`. Body `{name,status:'confirmed'|'declined',photoDataUrl?,photoConsent?}` -> `{event,guest}`. Photo is optional. `photoDataUrl:null` removes a photo. A photo requires explicit boolean consent. |
| `GET /api/pass` | Send `X-Pass-Token: <passToken>`; response `{event,guest}` with `qrPayload`, `passToken`, `passUrl`, `checkedInAt`. Returns HTTP 410 once the event ends; the pass cannot be displayed as active after expiry. |
| `POST /api/checkin` | `{code}` -> `{status,message,guest?,checkedInAt?,checkedInBy?}`. Status is `accepted`, `duplicate`, `invalid`, `not_confirmed`, or `expired`. Accepts `VAW1:<token>`, raw token or a pass URL. |
| `GET /api/checkin/summary` | Staff user and their own admission count only. |
| `POST /api/admin/guests/{id}/revoke` | Revokes an unadmitted invitation/pass, removes photo and queued messages. HTTP 409 if already admitted: an issued wristband cannot be undone, and the original duplicate-scan attribution remains intact. |
| `POST /api/admin/demo/seed` | Creates 12 fictional demo guests: seven confirmed, one declined and four pending. Requires demo mode and an empty guest list. No outbound messages. |
| `POST /api/maintenance/purge` | Requires Bearer `PURGE_SECRET`. Deletes only when the configured deadline has arrived. Returns aggregate deletion receipt; cannot force early purge. |
| `GET /api/privacy/receipt` | Nonpersonal `{purged,purgeAt,purgedAt}`. |
| `GET /health` | Health check also enforces expiry. |

Manager guest objects contain `id,name,phone,company,status,photoDataUrl,inviteUrl,passUrl,passToken,qrPayload,createdAt,rsvpAt,checkedInAt,checkedInBy`. Guest-facing objects omit phone/inviteUrl/createdAt. Activity rows have `id,type,name,staffName,createdAt,detail`.

## Single-use admission

Redemption is one conditional SQL update: the guest must be confirmed and `checked_in_at IS NULL`. Exactly one request can change that row. Later scans return `duplicate` with the original staff name and timestamp. A successful first scan means **issue one wristband**; subsequent physical entry uses the wristband. No offline redemption is permitted, because five isolated devices cannot guarantee one use.

Manager/staff mutations and guest RSVP submissions lock the event row in PostgreSQL to serialize privacy/capacity decisions. Admissions then use the conditional update as a second invariant. Capacity includes pending/confirmed invitations and every issued wristband. Declining releases an unadmitted place; a declined guest cannot reconfirm after that place has been allocated to a replacement. An admitted guest cannot be revoked or reset; its wristband remains counted against capacity and admission KPIs. Photo uploads received by the API are restricted to JPEG/PNG, 2 MB and 25 megapixels; the original is never stored. The frontend can accept a larger supported image and convert it before upload. Uploaded pixels are reoriented, resized to at most 480×480, copied to a fresh image and re-encoded without original metadata.

## Retention and operational requirement

The personal-data access cutoff is **exactly seven days after the configured event end**. For the provisional end, this is **20 December 2026 at 03:00 Africa/Maseru**. RSVP submission, pass display and check-in close earlier, at the configured event end. Every request checks the retention deadline; a 60-second in-process maintenance thread also checks while the service is awake. Actual deletion happens on the next executed retention check, and the receipt records its completion time. Purging deletes guests, photos, invite/pass tokens, messages, scan/audit records, all event users including the manager, and all sessions. After purge, admin bootstrap is not recreated automatically. Only event configuration and nonpersonal deletion counts remain; verify completion through `/api/privacy/receipt`, not the now-inaccessible manager dashboard.

**A sleeping free host cannot execute its own timer.** The included retention workflow reads public `/api/config` and `/api/privacy/receipt` approximately every five minutes, waking the API and triggering only deletion already due. It does not need `PURGE_SECRET`; the authenticated `/api/maintenance/purge` endpoint remains an alternative. Configure `deployment.json.apiUrl` and ensure the workflow is present and enabled on the repository's default branch. Scheduled jobs can be delayed. A request at or after the retention deadline denies access even before a deletion receipt exists. Monitor failures and verify the actual receipt rather than treating workflow configuration as proof of deletion. Hosted execution remains unverified until the deployment and a real scheduled run are observed.

Database provider backups, point-in-time recovery and proxy logs need their own retention configuration; deleting active rows does not prove deletion of provider backups. Disable historical retention where supported and record the configured provider policy. Downloaded QR images and SMS texts copied to a recipient’s phone are outside this application's storage. Their tokens stop working after expiry. Never put private guest lists, database dumps, credentials, or uploaded photographs in Git or GitHub Pages.

## Verification

Install `pytest` and `httpx` alongside runtime requirements, then run `python -m pytest -q tests/backend`. The SQLite suite uses isolated files and a controlled clock; it covers access isolation, normalized numbers and duplicates, capacity limits, link-scoped guest access, optional photo/consent/sanitization, single-use redemption, original operator attribution, invalid/revoked links, expiry/purge across every personal table, credential revocation, explicit demo seeding and CORS origin isolation.

`tests/backend/test_postgres.py` adds two tests against a real disposable PostgreSQL service. Set `TEST_POSTGRES_URL` to the local `vip_test` database/user to run them; without it they skip. Each test creates a unique schema and applies that `search_path` to every connection, then drops only its own schema. Five independent staff clients must produce one acceptance and four duplicates with immutable operator/time; concurrent imports for one available place must produce one success, one capacity rejection and exactly one saved guest. The CI workflow supplies PostgreSQL 16. These are configured tests, not a claim of an observed passing hosted/CI run.

`scripts/hosted_smoke.py` can verify the deployed demo through hidden stdin configuration and private credential output. It checks staff restrictions, guest token headers, pass-data retrieval, concurrent admission and persistence after fresh logins. It does not verify the frontend's branded PNG rendering, real phone cameras, or event-day connectivity; those need browser/device checks after deployment.
