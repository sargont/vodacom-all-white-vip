# VIP journey demo — 2 to 3 minute recording

Demonstrate one complete personal invitation, from spreadsheet to wristband, and then prove that a second staff member cannot reuse the pass. Use fictional data throughout. The recording should show outcomes clearly without exposing passwords or private configuration.

**Hosting status:** Pages and the API have not yet been verified as deployed. The storyboard works in local preview now and should be repeated against the hosted application after deployment.

## Prepare before recording

1. Build and start the application using the root README, or open the verified hosted URL when available. Let the API finish any free-host warm-up.
2. Prepare a small CSV/XLSX with `Name`, `Mobile` and optional `Company` columns. Use an unimported fictional guest for the on-screen journey. Sample numbers must not receive actual messages.
3. Sign in as the manager. In **Welcome team**, create or reuse two distinct check-in accounts, for example **Welcome Team One** and **Welcome Team Two**. If the hosted smoke test has already provisioned five accounts, reuse two of those. Save one-time passwords privately; finish account setup before recording.
4. Prepare separate browser contexts for the manager, guest, first staff member and second staff member. Sign the staff contexts in beforehand. Keep passwords and credential dialogs out of shot.
5. Check **Privacy & event** before preparing messages: event date 12 December 2026, Thaba Bosiu Cultural Village, VIP arrival 10:00 AM. Pass use closes at the provisional event end; the personal-data retention deadline is seven days later. Show these distinct dates without implying the host has approved the provisional itinerary. Existing SMS drafts and downloaded cards do not rewrite themselves if settings change.
6. Use a guest that has not already been admitted. The hosted smoke test redeems one fictional pass; choose another for filming. A redeemed card must continue to fail on the next rehearsal; import a fresh fictional guest for another take.

For the strongest recording, scan the downloaded card from a second screen with a phone camera. If that is awkward to film, expand **Other ways to check a pass** and choose **Read a saved QR image**. It decodes the real downloaded QR and performs the same server redemption. Say which method is being demonstrated. Pasting a pass link is also supported but shows less of the scanning experience. A local desktop recording does not establish that a phone camera works on the hosted site.

## Storyboard

| Time | Action to show | Suggested narration |
| --- | --- | --- |
| 00:00–00:12 | Open the branded event landing screen. | “This is the Vodacom All White VIP guest journey: a personal invitation, a simple RSVP and a controlled welcome at the tent.” |
| 00:12–00:35 | Manager: **Import guests** → select spreadsheet → review preview → **Prepare invitations**. The app opens **SMS outbox** automatically. To show a pending RSVP, briefly open **Guest list**, then return. | “The sales manager uploads the invitation list. The system checks names, mobile numbers, duplicates and available places before preparing the invitations.” |
| 00:35–00:50 | **SMS outbox** → locate the invitation → **Copy SMS** → show the text briefly → open the guest link. | “SMS integration is not connected in this demo. The exact invitation text and personal link are ready to copy for testing.” |
| 00:50–01:12 | Guest context: confirm the name, point out the optional photo area, leave it empty, submit RSVP. | “The guest confirms their name and attendance. A photograph is optional; they can continue without one. Each personal link opens one invitation and should be kept private.” |
| 01:12–01:30 | Show the named branded card and its large QR. Click **Download VIP pass**. Briefly show the pass-ready message in the manager outbox if convenient. | “Once confirmed, the guest gets a personal QR pass to save to their phone. The second SMS draft links directly to this card.” |
| 01:30–01:55 | First staff context: scan the card, or expand **Other ways to check a pass** → **Read a saved QR image**. Hold the green result long enough to read the name and staff/time. | “The welcome team signs in with individual accounts. The first valid scan redeems the pass and shows green: issue one VIP wristband.” |
| 01:55–02:15 | Second staff context: scan exactly the same card. Hold the red result and original team member/time. | “Another team member sees that the pass has already been used, including who redeemed it and when. No second wristband is issued.” |
| 02:15–02:35 | Manager overview: refresh and show confirmed/checked-in counts and guest activity. Briefly show **Welcome team**. | “The manager can track responses and arrivals. Check-in staff have access to admission tasks; the guest directory and SMS outbox remain manager-only.” |
| 02:35–02:55 | **Privacy & event**: show event end, seven-day retention and calculated data deadline. | “Passes stop working when the event ends. Personal-data access closes seven days later. Cleanup completion is recorded separately, and the hosted schedule must still be verified. Cards and messages on phones remain outside the app.” |

End on the branded card or dashboard. Avoid showing setup commands, API keys, database details or login credentials in the final video.

## What the recording should establish

- Spreadsheet import creates a real guest record and copyable invitation text.
- RSVP succeeds without a photo and produces a named downloadable card.
- The downloaded image contains a decodable QR, not a decorative placeholder.
- Two distinct staff accounts share one redemption state: first green, second red.
- The duplicate result names the original staff member and original scan time.
- The dashboard reflects the response and admission.
- SMS is described as copy-only, and scheduled deletion is described according to its verified deployment status.

## Optional short follow-up checks

After the main take, capture a separate optional-photo RSVP, an invalid QR rejection and a staff account being disabled. These are useful acceptance evidence but do not need to lengthen the main story.

A red duplicate result is expected after the first take. Do not reset a used pass just to make it scan green again. Use another fictional guest if you need a clean recording.

## Admission procedure to explain alongside the demo

At the VIP welcome point, check the guest name and optional photo, scan the card, and issue one wristband only after a green result. The wristband is then the visible proof of VIP-tent access. A red duplicate result means no additional wristband.

A connection error leaves the result unknown: the server may have accepted the scan before its response was lost. Retry the same pass and use any original operator/time shown to resolve the outcome with the manager, including whether a wristband was already issued. Do not reset a used pass to force another acceptance. A screenshot alone cannot prove that the server accepted a scan. After data cleanup, all event accounts including the manager are removed; the nonpersonal deletion receipt is the way to verify completion.

Festival main-gate admission and re-entry rules must be confirmed with the organiser. This application manages the VIP invitation-to-wristband exchange and does not replace the venue's wider access policy.
