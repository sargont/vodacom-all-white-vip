# Vodacom All White — VIP guest journey

A web application for managing approximately **300 personal invitations** to the Vodacom Lesotho VIP tent, with individual accounts for **five or more welcome-team members**.

The journey is: import a spreadsheet → prepare invitation SMS text → guest RSVP → prepare a personal QR-pass message → download the branded pass → redeem it once → issue a wristband.

**Demo environment:** [VIP application](https://sargont.github.io/vodacom-all-white-vip/) · [API health](https://vodacom-all-white-vip-api.onrender.com/health) · [Verification and deployment runs](https://github.com/sargont/vodacom-all-white-vip/actions). Use fictional guest details for this demonstration. No live SMS provider is connected. Check the latest successful publication and retention runs before recording or sharing the demo.

## What each person can do

| Role | Access |
| --- | --- |
| Sales manager | Import and review guests; see RSVPs and admissions; copy invitation/pass messages; configure event details; create, disable and reset welcome-team accounts. |
| Welcome-team member | Sign in to the check-in screen; scan a pass; see that guest's name, optional photo and admission result; see the original operator and time when a pass has already been redeemed. No guest directory, phone-number list or outbox access. |
| Invited guest | Open a personal invitation link; confirm the linked guest's name and RSVP or decline; optionally upload/take a photo; view and download that invitation's named QR pass. Each link is scoped to one guest record. |

Photos help a person on the welcome team recognise the visitor. **There is no facial recognition.** A photo is never required to RSVP. Uploaded photos require consent and are resized and re-encoded to remove original metadata.

Personal invitation/pass links are bearer credentials: anyone holding a forwarded link can access its linked record. Keep them private. Phone OTP and separate identity verification are not implemented.

## Hosting architecture

| Component | Responsibility | Hosting |
| --- | --- | --- |
| Browser application | Manager workspace, guest RSVP/pass and staff scanner | Static files on GitHub Pages |
| FastAPI service | Authentication, role checks, invitation/pass lookup, import validation, QR redemption and retention | Dedicated Render web service |
| Shared database | Guests, messages, team accounts, sessions, admission records and deletion receipt | Dedicated Neon PostgreSQL project |

GitHub Pages serves the interface. It cannot securely store the guest list or arbitrate simultaneous scans on its own. All scanners use the API and the same PostgreSQL database. The API performs a conditional database update so that only the first valid redemption succeeds.

The dedicated Neon free project is **`cold-rain-04722525`**, configured with **`history_retention_seconds=0`**. No connection strings or database credentials belong in this repository. This setting addresses the configured restore history; it is not proof of physical deletion from every provider-managed system.

The working branch is **`develop`**. Verified releases are also advanced to **`main`**, the default branch permitted by the GitHub Pages environment. The Pages workflow publishes from `main` after verification; the retention workflow is scheduled from that default branch. The generated Pages output is in `docs/`; source UI files are in `frontend/`. This project does not require changes to existing SARGON product repositories.

## Event settings and branding

| Setting | Current demo value |
| --- | --- |
| Event | Vodacom All White Fashion Festival |
| Date | Saturday, 12 December 2026 |
| Venue | Thaba Bosiu Cultural Village |
| VIP arrival | **10:00 AM**, as requested; editable by the manager |
| Event end | **13 December 2026, 03:00 Africa/Maseru**, provisional |
| RSVP, pass display and check-in close | At the configured event end |
| Retention | Seven days after the configured event end |
| Current personal-data retention deadline | **20 December 2026, 03:00 Africa/Maseru** |
| Capacity | 300; editable within application limits |

The public event date and venue were researched. The public ticketing interval does not establish the VIP tent itinerary. The host should review the VIP arrival instructions, event end and final artwork before real invitations are used.

Finalise event details before preparing invitations. Existing SMS drafts retain the wording captured when they were created; editing event details does not rewrite those drafts or already downloaded cards. The live guest/pass page uses current settings. If details change, review previously prepared messages and distribute updated cards where needed.

The interface uses authentic Vodacom logo assets with a custom white/red hospitality layout. The exact official **2026 event lockup was not available** in the research. This layout should not be represented as an approved official event artwork. See [BRAND-SOURCES.md](BRAND-SOURCES.md) for provenance and research links.

## Run locally

Use Node.js with npm and Python 3.12 or later.

```sh
npm ci
npm run build
python -m pip install -r requirements.txt
npm run dev
```

Open **http://localhost:3000/**. The preview serves the built interface and API together. It always uses this project's `.local/preview.db` SQLite database and private credentials from `.local/preview-credentials.json`, generating a manager password on first run. It overrides inherited database, login and hosting environment values, and serves a local `/config.js` that sends browser API requests to the same local server. Neither hosted configuration file is modified. The credential file has owner-only permissions and must never be committed or displayed in a recording.

The preview uses the most recent `docs/` build. After changing the frontend, run `npm run build` again. To choose another local port, use `npm run dev -- --port 3001`; an inherited hosted `PORT` does not redirect the preview. SQLite is for local rehearsal and automated tests; the hosted application requires PostgreSQL for shared persistent state. Do not deploy the local preview launcher to Render.

To exercise the manager workspace, sign in and either import a small fictional spreadsheet or use **Load sample guests** on an empty demo event. Sample loading is an explicit manager action, not a public sign-in shortcut.

### Verification commands

```sh
npm run test:frontend
python -m pip install pytest httpx
python -m pytest -q tests/backend
npm run build
```

`pytest` and `httpx` are test dependencies, separate from the API runtime requirements. The SQLite suite covers import validation, roles, link-scoped guest access, optional photos, redemption, duplicate attribution and retention. Two additional tests in `tests/backend/test_postgres.py` use a real disposable PostgreSQL service when `TEST_POSTGRES_URL` is set; otherwise they skip. They exercise five concurrent staff scans and competing imports for one available place, each in an isolated schema. The CI workflow configures PostgreSQL 16 for these tests. A configured workflow does not establish a passing run; verify its actual result.

Hosted API connectivity, real camera behaviour, branded PNG export and simultaneous scans from separate devices need deployment checks beyond the unit suite. `scripts/hosted_smoke.py` verifies the hosted demo API. It reads configuration through hidden stdin and saves generated credentials privately; its safe report distinguishes pass-data retrieval from browser-generated image download. Reuse the same private output file on subsequent runs to avoid creating duplicate test accounts.

## Configure the hosted application

`render.yaml` describes the API service. `.env.example` documents its environment variables without real credentials. The essential settings are:

| Setting | Where to configure it |
| --- | --- |
| `DATABASE_URL` | Render secret; dedicated Neon PostgreSQL connection string |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `ADMIN_NAME` | Render; the bootstrap manager account |
| `FRONTEND_URL` | Render; complete Pages URL including the repository path |
| `CORS_ORIGINS` | Render; Pages origin only, for example `https://sargont.github.io` |
| `PURGE_SECRET` | Render secret for the authenticated maintenance endpoint; separate from login credentials. The included public wake-up workflow does not require it. |
| `DEMO_MODE` | `true` for this fictional-data demonstration |
| `EVENT_END` | Initial event-end timestamp, including its timezone offset |
| `window.VAW_CONFIG.apiBase` | `frontend/config.js`; public HTTPS API location only, then rebuild |
| `apiUrl`, `frontendUrl` | `deployment.json`; public deployment URLs used by the Pages publishing gate and retention workflow |

Set the API URL in **both** `frontend/config.js` and `deployment.json`. Pages publication is gated on a configured `deployment.json.apiUrl`, and the retention script reads the same value. Keep `deployment.json.frontendUrl` and Render's `FRONTEND_URL` aligned with the complete Pages URL.

For a separate API deployment, the start command is:

```sh
uvicorn backend.app:app --host 0.0.0.0 --port 8000 --no-access-log --workers 1
```

The Render blueprint uses the platform-provided port. Guest bearer credentials travel in custom request headers; browser links keep them in URL fragments, which are not sent as HTTP paths. Legacy token-in-path endpoints are disabled by default. Access logging is also disabled. Keep guest lists, photographs, database dumps, live SMS contents and credentials out of Git and the Pages output.

The full API contract and retention implementation are documented in [backend/README.md](backend/README.md).

## SMS and entry behaviour

Import accepts CSV or XLSX guest lists, with name and mobile-number columns and an optional company column. The manager previews validation before submitting the list. Duplicate and malformed numbers are rejected; eight-digit Lesotho mobile numbers are normalised to international form.

The **SMS outbox contains copyable drafts**. Import prepares invitation text with a personal RSVP link. A successful RSVP prepares a second message with the pass-download link. A prepared or copied message is not a sent or delivered SMS. There is no background outbound SMS activity.

The card contains a real QR code backed by an opaque random token. The first successful scan displays **green: issue one wristband**. A later scan displays **red: already checked in**, with the original team member and timestamp. An invalid, cancelled or expired pass is rejected. An admitted guest cannot be revoked or reset; its issued wristband continues to consume capacity.

A network failure leaves the outcome **unknown**: the server may have redeemed the pass before its response was lost. Do not issue a wristband until that outcome is resolved. Retrying can show the original admission as a duplicate; use its operator/time for manager escalation and verify whether a wristband was already issued. Do not reset a pass to force a second green result.

The QR is used once to exchange the invitation for a wristband. **The wristband governs subsequent access to the VIP tent.** It does not establish a new festival main-gate or re-entry policy; the event host must align that procedure with gate/security staff.

## Privacy and deletion

The application calculates the personal-data retention deadline as **configured event end + seven days**. RSVP submission, pass display and check-in close at the event end. At the later retention deadline, access to all remaining personal records closes. Cleanup deletes names, mobile numbers, photos, invitation/pass credentials, SMS drafts, admission/audit records, **all event user accounts including the manager**, and sessions. It retains nonpersonal event configuration and aggregate deletion evidence.

The access deadline is exact; actual deletion runs when the service next executes its retention check, and the deletion receipt records the completion time. The API checks retention on requests and every 60 seconds while running. `.github/workflows/retention.yml` wakes the API through public config/receipt reads approximately every five minutes; those requests trigger only deletion that is already due. The workflow must be present and enabled on the repository's default branch. GitHub scheduling can be delayed, and a sleeping free host cannot run its own timer. **Verify hosted scheduled runs and the eventual deletion receipt**; a schedule existing in code is not evidence that deletion happened. After a run verifies completed deletion, the workflow disables itself.

After cleanup, manager login is no longer available. Verify completion through the nonpersonal `/api/privacy/receipt` endpoint and the scheduled-run report. A purged event cannot be revived by changing its date.

Original spreadsheets held by the sales manager, downloaded cards, copied SMS text, screenshots and screen recordings are outside the application's storage. App cleanup cannot delete those copies. Provider backup, restore-history and request-log settings require their own verification. Personal links and QR tokens stop granting access after expiry.

## Before using this at the event

Confirm the hosted Pages/API/database connection, individual team access, cross-device duplicate protection and the scheduled purge. Review the itinerary and branding with the host, connect an approved SMS provider if automated delivery is required, and rehearse the wristband procedure.

Free hosting can take time to wake and is not an event-day availability plan. Agree reliable hosting, gate connectivity and a controlled manager escalation procedure before using real invitee data. Staff cannot safely redeem independently while offline because separate phones would not know whether another scanner had already admitted the same pass.

See [DEMO-WALKTHROUGH.md](DEMO-WALKTHROUGH.md) for a concise recording plan.
