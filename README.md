# Vodacom All White — VIP guest journey

A web application for managing approximately **300 personal invitations** to the Vodacom Lesotho VIP tent, with individual accounts for **five or more welcome-team members**.

The journey is: import a spreadsheet → prepare invitation SMS text → guest RSVP → prepare a personal QR-pass message → download the branded pass → redeem it once → issue a wristband.

**Project status:** application code and a dedicated Neon database have been prepared. GitHub Pages and the Render API are not yet verified as deployed. Use fictional guest details until the hosted application, access controls and retention schedule have been checked. No live SMS provider is connected.

## What each person can do

| Role | Access |
| --- | --- |
| Sales manager | Import and review guests; see RSVPs and admissions; copy invitation/pass messages; configure event details; create, disable and reset welcome-team accounts. |
| Welcome-team member | Sign in to the check-in screen; scan a pass; see that guest's name, optional photo and admission result; see the original operator and time when a pass has already been redeemed. No guest directory, phone-number list or outbox access. |
| Invited guest | Open their personal invitation link; confirm their name and RSVP or decline; optionally upload/take a photo; view and download their own named QR pass. No access to another guest's record. |

Photos help a person on the welcome team recognise the visitor. **There is no facial recognition.** A photo is never required to RSVP. Uploaded photos require consent and are resized and re-encoded to remove original metadata.

## Hosting architecture

| Component | Responsibility | Hosting |
| --- | --- | --- |
| Browser application | Manager workspace, guest RSVP/pass and staff scanner | Static files on GitHub Pages |
| FastAPI service | Authentication, role checks, invitation/pass lookup, import validation, QR redemption and retention | Dedicated Render web service |
| Shared database | Guests, messages, team accounts, sessions, admission records and deletion receipt | Dedicated Neon PostgreSQL project |

GitHub Pages serves the interface. It cannot securely store the guest list or arbitrate simultaneous scans on its own. All scanners use the API and the same PostgreSQL database. The API performs a conditional database update so that only the first valid redemption succeeds.

The dedicated Neon free project is **`cold-rain-04722525`**, configured with **`history_retention_seconds=0`**. No connection strings or database credentials belong in this repository. This setting addresses the configured restore history; it is not proof of physical deletion from every provider-managed system.

The planned development/demo branch is **`develop`**. The generated Pages output is in `docs/`; source UI files are in `frontend/`. This project does not require changes to existing SARGON product repositories.

## Event settings and branding

| Setting | Current demo value |
| --- | --- |
| Event | Vodacom All White Fashion Festival |
| Date | Saturday, 12 December 2026 |
| Venue | Thaba Bosiu Cultural Village |
| VIP arrival | **10:00 AM**, as requested; editable by the manager |
| Event end | **13 December 2026, 03:00 Africa/Maseru**, provisional |
| Retention | Seven days after the configured event end |
| Current resulting expiry | **20 December 2026, 03:00 Africa/Maseru** |
| Capacity | 300; editable within application limits |

The public event date and venue were researched. The public ticketing interval does not establish the VIP tent itinerary. The host should review the VIP arrival instructions, event end and final artwork before real invitations are used.

The interface uses authentic Vodacom logo assets with a custom white/red hospitality layout. The exact official **2026 event lockup was not available** in the research. This layout should not be represented as an approved official event artwork. See [BRAND-SOURCES.md](BRAND-SOURCES.md) for provenance and research links.

## Run locally

Use Node.js with npm and Python 3.12 or later.

```sh
npm ci
npm run build
python -m pip install -r requirements.txt
npm run dev
```

Open **http://localhost:3000/**. The preview serves the built interface and API together. It creates an isolated local SQLite database and generates a manager password on first run. Read the credentials from `.local/preview-credentials.json` on your own machine. That local file is private and must never be committed or displayed in a recording.

The preview uses the most recent `docs/` build. After changing the frontend, run `npm run build` again. SQLite is for local rehearsal and automated tests; the hosted application requires PostgreSQL for shared persistent state.

To exercise the manager workspace, sign in and either import a small fictional spreadsheet or use **Load sample guests** on an empty demo event. Sample loading is an explicit manager action, not a public sign-in shortcut.

### Verification commands

```sh
npm run test:frontend
python -m pip install pytest httpx
python -m pytest -q tests/backend
npm run build
```

`pytest` and `httpx` are test dependencies, separate from the API runtime requirements. Tests cover import validation, roles, own-record guest access, optional photos, redemption, duplicate attribution and retention. Hosted API connectivity, real camera behaviour and simultaneous scans from separate devices also need to be checked after deployment.

## Configure the hosted application

`render.yaml` describes the API service. `.env.example` documents its environment variables without real credentials. The essential settings are:

| Setting | Where to configure it |
| --- | --- |
| `DATABASE_URL` | Render secret; dedicated Neon PostgreSQL connection string |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `ADMIN_NAME` | Render; the bootstrap manager account |
| `FRONTEND_URL` | Render; complete Pages URL including the repository path |
| `CORS_ORIGINS` | Render; Pages origin only, for example `https://sargont.github.io` |
| `PURGE_SECRET` | Render/deployment scheduler secret; separate from login credentials |
| `DEMO_MODE` | `true` for this fictional-data demonstration |
| `EVENT_END` | Initial event-end timestamp, including its timezone offset |
| `window.VAW_CONFIG.apiBase` | `frontend/config.js`; public HTTPS API location only, then rebuild |

For a separate API deployment, the start command is:

```sh
uvicorn backend.app:app --host 0.0.0.0 --port 8000 --no-access-log --workers 1
```

The Render blueprint uses the platform-provided port. Access logging is disabled because guest bearer credentials are used in API request paths. Verify equivalent handling at the proxy/hosting layer. Keep guest lists, photographs, database dumps, live SMS contents and credentials out of Git and the Pages output.

The full API contract and retention implementation are documented in [backend/README.md](backend/README.md).

## SMS and entry behaviour

Import accepts CSV or XLSX guest lists, with name and mobile-number columns and an optional company column. The manager previews validation before submitting the list. Duplicate and malformed numbers are rejected; eight-digit Lesotho mobile numbers are normalised to international form.

The **SMS outbox contains copyable drafts**. Import prepares invitation text with a personal RSVP link. A successful RSVP prepares a second message with the pass-download link. A prepared or copied message is not a sent or delivered SMS. There is no background outbound SMS activity.

The card contains a real QR code backed by an opaque random token. The first successful scan displays **green: issue one wristband**. A later scan displays **red: already checked in**, with the original team member and timestamp. An invalid, cancelled or expired pass is rejected. A network failure does not mean admission succeeded; staff must obtain a confirmed result before issuing a wristband.

The QR is used once to exchange the invitation for a wristband. **The wristband governs subsequent access to the VIP tent.** It does not establish a new festival main-gate or re-entry policy; the event host must align that procedure with gate/security staff.

## Privacy and deletion

The application calculates expiry as **configured event end + seven days**. At expiry, guest access closes and cleanup deletes names, mobile numbers, photos, invitation/pass credentials, SMS drafts, admission/audit records, event staff accounts and sessions. It retains nonpersonal event configuration and aggregate deletion evidence.

The API checks retention on requests and with a timer while it is running. The deployment workflow is being configured to arrange scheduled purge calls; **hosted scheduled execution and the resulting deletion receipt still require verification**. A sleeping free host cannot run its own timer. A schedule existing in code is not evidence that deletion happened.

Original spreadsheets held by the sales manager, downloaded cards, copied SMS text, screenshots and screen recordings are outside the application's storage. App cleanup cannot delete those copies. Provider backup, restore-history and request-log settings require their own verification. Personal links and QR tokens stop granting access after expiry.

## Before using this at the event

Confirm the hosted Pages/API/database connection, individual team access, cross-device duplicate protection and the scheduled purge. Review the itinerary and branding with the host, connect an approved SMS provider if automated delivery is required, and rehearse the wristband procedure.

Free hosting can take time to wake and is not an event-day availability plan. Agree reliable hosting, gate connectivity and a controlled manager escalation procedure before using real invitee data. Staff cannot safely redeem independently while offline because separate phones would not know whether another scanner had already admitted the same pass.

See [DEMO-WALKTHROUGH.md](DEMO-WALKTHROUGH.md) for a concise recording plan.
