# CLAUDE.md — Bike + Brew Passport system

Context for Claude Code sessions on this repo. Read with [SPEC.md](SPEC.md) (the
full spec) and [README.md](README.md) (setup). **Never put secrets in this repo**
(API keys, passwords, `.env` contents) — it is public on GitHub.

## Keeping this file current

Steve works on this repo from more than one machine, each with its own Claude memory that does
**not** sync — this file is the shared memory. The laptop that was the main machine from 5 Oct
2026 **died on 15 Nov 2026** (nothing recovered from it). Since then his **personal desktop
PC** (`C:\Projects\BikerPassport\BikerPassport`) is the main dev machine again; the work PC is
occasional. So:

- **Every push includes a CLAUDE.md update.** Before pushing, update "Current
  status", the Day 1 list, "Waiting on Steve", "Parked" and "Gotchas" to match
  what the commits being pushed change, and commit it with them. A project hook
  (`.claude/hooks/claude_md_before_push.sh`, wired in `.claude/settings.json`)
  refuses Claude's `git push` when CLAUDE.md isn't among the commits being
  pushed; if it genuinely needs no change, append `# claude-md-reviewed` to the
  push command. (The hook only sees pushes Claude runs, not VS Code's Sync button.)
- Anything worth remembering across sessions goes **here**, not only in local memory.
- At the start of a session, if the working tree is behind `origin/master`, suggest pulling first.

## What this is

Internal staff tool for Make Your Mark's (MARK) annual **Bike + Brew** charity
fundraiser. Bikers collect stamps at up to 296 numbered cafes/venues in a paper
passport; volunteers ("Passport Loggers") type each returned passport in; every
10 stamps earns a raffle ticket (cap 28). The system emails the bearer a
confirmation with their ticket numbers, and runs the raffle draw.

Owner: Steve (runs the project for the charity; non-developer stakeholders
include "the boss" at MARK). 30–40 volunteers will use it concurrently at peak.

## Stack

Django 5.2, Python 3.11, django-simple-history (audit log), WhiteNoise, Resend
(email API). SQLite locally; Postgres on Railway; MySQL (via PyMySQL) on Krystal.
Browser tests with pytest-playwright against `live_server`.

- `config/` — settings (all env-driven, see `.env.example`), urls
- `passports/` — the app: models, intake form (`views.py`, `static/passports/intake.js`),
  admin, `emailing.py` + `resend_client.py`, `public_views.py` (the only no-login page)
- `scripts/` — `loadtest/` (load-test kit), `transfer_reference_data.txt` (Railway→Krystal data copy)
- `docs/krystal_migration.md` — the production migration runbook

## Business rules that matter

- **One submission per bearer per season** (DB constraint). Bearer's phone is the
  unique identifying key and the access-control "secret" (§5.2 of SPEC): Loggers must search by
  phone before they can edit a bearer or see their phone. Superusers and (since 2 Oct 2026, as MARK
  has effectively one) Site Admins skip this check (`access.is_privileged`).
- **Save & Exit locks** a submission (and its bearer) for Loggers; Site Admins/superusers can still edit.
- **Closing passport logging** (25 Nov 2026, migration `0030`, live on Krystal):
  untick **Passport logging open** on the season (Admin → Seasons, editable in the list). Loggers
  then see "Passport logging is closed until next season" instead of Log a Submission; the intake
  form redirects them, the save endpoints refuse them, and they can't edit bearers/submissions in
  the admin (`access.is_logging_closed`, also checked inside `is_submission_editable` /
  `is_bearer_editable`). **Since 29 Nov 2026 (live on Krystal) it blocks everyone**, Site Admins
  and superusers included (Steve's call): the dashboard shows a greyed "Logging closed" instead of
  Log a Submission, and no one can log or change a submission anywhere. Site Admins/superusers can
  still correct a bearer's contact details in the admin. Tick again to reopen.
- **Raffle tickets** (`RaffleTicket`): issued at Save & Exit for every locked submission,
  email or not; sequential per season, zero-padded 6 digits (`000001`); **never
  renumbered or removed** once issued (they've been emailed). The export and the
  live draw work only from issued numbers; the draw reveals the winner's own number.
  **Since 28 Nov 2026 (migration `0031`, live on Krystal):** tickets are issued **only at Save &
  Exit** (and admin saves / the confirmation email, which top up the same submission). The ticket
  list download (button renamed **Download Raffle Ticket List**; its dialog used to wrongly say it
  "re-shuffles") and the draw **never issue tickets** any more; submissions still owed tickets
  (`RaffleTicketManager.owed_for_season`, e.g. never Save & Exited) are listed in a yellow warning
  on the dashboard instead. **Raffle tickets frozen** on the season (Admin → Seasons) freezes the
  table: no new tickets anywhere, no voiding, no submission changes even for superusers (checked
  in `ensure_for_submission`, `is_submission_editable`, `submission_save_view`, `void`,
  `issue_raffle_tickets`); the draw still runs. Untick to lift.
- **2026 raffle drawn 28 Nov 2026** (5 winners, 15:10–15:15; winners notified). Post-draw extract of
  the whole ticket table (8,060 tickets) taken read-only from Krystal and held privately by Steve;
  its SHA-256 and the winning numbers are in [docs/raffle_2026_record.md](docs/raffle_2026_record.md).
  **Never commit extracts** (`raffle_tickets_*.csv` is git-ignored): they hold personal data and
  the repo is public.
- **Confirmation email** (§5.3): sent at Save & Exit via Resend, transactional —
  **no consent request** in it (raffle data needs none). Failures set
  `email_send_failed`; staff retry via the admin action or `retry_confirmation_emails`.
  Since 4 Oct 2026 (live on Krystal): a later Save & Exit of an already-locked submission (only
  Site Admins/superusers can — correcting a Logger's premature exit) emails again, subject "…has
  been updated", headed "This replaces our earlier email". Save & Exit now asks "Finished entering
  all the stamps?" first (Cancel = nothing saved). Earlier corrected submissions: resend via the
  admin action.
- **Voiding a submission** (13 Oct 2026, migration `0029`, live on Krystal): for a bearer who
  broke the one-per-season rule by submitting again under another phone (the DB constraint can't
  catch that). Superuser-only admin action "Void submission and its raffle tickets" on Passport
  submissions, with a confirmation page and a required reason. Nothing is deleted: the submission
  and its tickets get `voided_at` (plus `voided_by`/`void_reason` on the submission). Voided tickets
  keep their numbers (never reused) but are out of the export and the draw. A voided submission
  is read-only for everyone (even superusers), gets no new tickets or confirmation emails, and is
  left out of the dashboard counts. The audit log shows it as "Voided — … tickets voided: … reason: …".
  Refused once one of its tickets has won. There's no un-void.
- **Notes alert**: Save & Exit with anything in Notes emails `DJANGO_NOTES_ALERT_EMAILS`.
- **Public page** `/message/` is the **ambassador venue report** (since 29 Sep 2026; was a general
  contact form): ambassador name/number, venue name/number (must be a real venue), today's
  date (server-set), collected kit (unused passports + count, stamp, 2nd stamp, inkpad, folder, stationery, passports for validation + count — `0028`, 2 Oct, live on Krystal),
  notes, optional reply contact. Plain text only (letters, digits, ordinary punctuation). Off
  unless `DJANGO_PUBLIC_MESSAGES_ENABLED=True`; login-page link "Ambassador? Send a venue report".
- **Consent can't be sought by email.** MARK may not email bearers whose address it holds
  without permission, so there is **no consent-request email campaign** (Steve, 29 Sep 2026).
  Consent can only be recorded when the bearer gives it: in person at intake, or (future) a
  tick box printed on the paper passport. A bearer never asked stays `pending` and falls under
  the post-season retention purge.
- **Intake consent (1 Oct 2026, live on Krystal):** the capture form's bearer section asks two separate
  questions, each Not set (default) / Yes / No, with the answer date stamped: **keep contact
  details** after the season (`retention_consent_status`, was `next_season_…`, migration `0025`)
  and **use them for marketing** (`marketing_consent_status`). Saved by Save bearer *and* by
  Save / Save & Exit. Planned next (not built): before any use, an email to those who said Yes
  explaining what MARK will do with the data, with a no-login link to withdraw (`consent_token`).
  The parked bulk email now needs both consents granted; its unsubscribe withdraws marketing.
- Physical anti-duplicate safeguard: every processed passport's **corner is snipped**
  before it's returned (nothing in the data model tracks this).
- Three intake channels, same data model: left at a venue (volunteer collects),
  posted to Steve, or handed over in person at the **3–4 October 2026 event**
  (the most time-pressured case — keep intake fast).
- Raffle draw: yellow/black roulette wheel only (slot machine removed at MARK's request).
  25 Nov 2026 (live on Krystal): MARK logo either side of the
  wheel (`passports/static/passports/mark-logo.svg`, from the WordPress theme; a Bike + Brew logo
  was wanted but none could be found), wheel lowered, no "Prize (optional)" box (the model's
  `prize` field stays for old winners), draws only by clicking the button (no Space/Enter shortcut), and (the boss's request) no
  "N entrants" label under the wheel and no "N tickets" on the winner reveal (name and winning
  ticket number only).
  **Raffle complete** (29 Nov 2026, live on Krystal): setting the season's **Raffle concluded at**
  date (Admin → Seasons, editable in the list) replaces the dashboard's Run Raffle Draw with a
  greyed "Season 2026 Raffle Complete", and the draw page redirects to the dashboard and refuses
  spins. Clear the date to reopen the draw. (The same date also starts the retention grace period.)
  26 Nov 2026 (live on Krystal): the spin is
  15 s (was 5 s) with 18–24 turns (was 6–8), so the same speed for longer. Draw tests wait up to 20 s.

## Hosting

- **Railway** — **web app stopped 28 Sep 2026** (Krystal is live); Postgres left running with
  staff/venue data. Restart = redeploy the BikerPassport service. Was the test site, and is the planned **fallback** for real intake if Krystal
  can't be used: [docs/railway_fallback.md](docs/railway_fallback.md) (plan only, deliberately
  not pre-built; recovery takes ~half a day, starting with building `reset_intake_data`). Only one site may take intake at a time.
  Project "Make Your Mark", service "BikerPassport", deploys automatically from `master`;
  served at www.steve-newman.com (404 while stopped). Test data only. Disconnect the GitHub
  source in Railway settings, or any push to `master` restarts it.
  Start command runs `migrate` + `collectstatic`. Single gunicorn worker. **Since 29 Nov 2026 the start
  command and restart policy (On Failure, 10 retries) live in the service's own Railway settings**,
  not in the repo: `railway.json` was deleted because Railway stopped reading Config as Code on
  1 Dec 2026. Set via the API (`railway api` `serviceInstanceUpdate`), since `railway environment
  edit` saw "no changes" while `railway.json` still supplied the same values. Builder: Railpack.
  **Variable changes need a Deploy/Redeploy** before the app sees them.
- **Krystal (production)** — shared cPanel hosting, Passenger + MySQL, same account as
  MARK's WordPress site; Python 3.12 there. SSH/cPanel Terminal venv:
  `source /home/cfdfcfde/virtualenv/bikerpassport/3.12/bin/activate && cd /home/cfdfcfde/bikerpassport`.
  The live app is at **staging.bikeandbrew.org** (folder `~/bikerpassport`, `.env` in the app
  folder). **Domain layout decided 29 Sep** ([docs/krystal_migration.md](docs/krystal_migration.md)):
  **makeyourmark.co.uk** (public WordPress) has been **live on Krystal since 7 Nov 2026**, as a
  cPanel alias of `public_html` (Krystal allows unlimited aliases, so no main-domain rename was
  needed). Steve is now MARK's **webmaster** (WordPress handed over); that site is its own repo,
  **Kentigern/MakeYourMark** (private, `C:\Projects\MakeYourMark`; its CLAUDE.md has the details).
  Still to do: move the app to a **subdomain of makeyourmark.co.uk** and decide what
  **bikeandbrew.org** should do (redirect to MARK or to the app). Krystal requires the footer
  credit "Hosting kindly provided by Krystal" (linked) — contractual, don't remove it.
  Trustee-facing overview of both sites: Claude Docs "Make Your Mark — Websites Handover Guide"
  (https://claude.ai/artifact/NMSz4v2NF7emHNVQgDjzi5).
- **Email**: Resend. The verified domain is the **subdomain `passports.makeyourmark.co.uk`**,
  so the sender must be `…@passports.makeyourmark.co.uk` (default
  `noreply@passports.makeyourmark.co.uk`). The bare `makeyourmark.co.uk` is NOT verified.

## Current status (1 Oct 2026 — on Steve's personal PC)

**Released to Krystal 1 Oct** (migrations up to `0025`): venue report "2nd stamp" box ("1 stamp"/
"2 stamps"); intake consent questions (see Business rules); MariaDB fixes (see Gotchas).

**Venue kit recovery (1 Oct, live on Krystal):** venue reports now link to their `Venue` and
`Season` (migrations `0026`/`0027`, which also backfill old reports and grant Site Admin access).
New model `VenueSeason` = a venue's part in one season; admin list **Venues by season** shows each
active venue's kit recovery status (Outstanding / Collected / Kept at venue for next year / Lost,
editable from the list), report count (links to its reports) last report (date, ambassador) and its kit as one column per item (passports count, stamp, 2nd stamp, inkpad, folder, stationery — blank if no report); filters
by season, status, "no report yet". Rows for the current season are created when the list is
opened. Deliberately the home for MARK's hoped-for venue management (recruitment stage, that
year's passport number, ambassador, contact details — `Venue` already has contact fields).
Steve's Gemini draft of a full venue management system (serialised assets, depot, routes) was
reviewed and judged too heavy; this lean version was agreed instead (draft not kept in the repo).

**Krystal releases** are one command, [scripts/deploy_krystal.sh](scripts/deploy_krystal.sh), in cPanel
Terminal or `ssh krystal`: `bash ~/bikerpassport/scripts/deploy_krystal.sh`. It first runs
`recent_activity --fail-if-busy` (read-only: who saved anything in the last 15/60 min, the last save,
unexpired logins) and, if anyone saved in the last 15 min, asks "Deploy anyway? [y/N]"; then pull,
`check`, `migrate`, `collectstatic`, restart, login-page check, stopping at the first failure.
(`scripts/recent_activity.sh` was folded in on 29 Nov 2026, also gone from Krystal; for the activity report alone,
`python manage.py recent_activity`.)

**Krystal is in real use** (2 Oct 2026): 100+ submissions logged by 17 volunteers. By 5 Oct real use had passed the projected peak, which also served as the real-passport smoke test. It performed well and was very well received by MARK's trustees and volunteers; Steve plans to expand it with new use cases. Release at quiet
moments, and never run load-test cleanup there.

**Ambassador venue report (29 Sep):** replaces the public message form (migration `0023`, 78 tests
pass, checked in a browser). Live on Krystal since 1 Oct.

**Railway is a test site again (29 Sep):** web app running, GitHub reconnected (deploys on push to
`master`), every pre-existing account inactive except `Kentigern`, plus Steve's new test users;
alert lists go to Steve only; public page on. **Never re-run `transfer_reference_data`** (it would
copy the inactive flags to Krystal).

**Krystal is ready for real intake at staging.bikeandbrew.org.** Steps 1–6 of
[docs/plan_2026-09-24_krystal.md](docs/plan_2026-09-24_krystal.md) done; step 7 (DNS prep for
the cutover) on hold with the WordPress work. Intake will start at #1 / ticket 000001.
- Code current (incl. migration `0022`: Site Admin sees Public messages).
- `.env` on Krystal (Steve edits it with WinSCP): Resend key, sender, alert lists set;
  **`DJANGO_DEBUG=False`** (it was True until tonight — see Gotchas). Public message page
  is **on** there — decide with MARK whether it stays on.
- Reference data copied Railway → Krystal: 70 users, 3 groups, season 2026, 296 venues.
  Staff log in with their Railway passwords. (`railway ssh` needs Steve's
  passphrase-protected key, so he runs those commands himself.)
- HTTPS verified: http→https 301, HSTS (1 h), secure cookies, CSRF OK, plain 404s.
- Smoke test passed (confirmation + resend emails, notes alert, locking, CSV export, draw
  page, audit log, Krystal footer); test data then removed (`loadtest_fixtures --cleanup`,
  test raffle export and public message deleted).
- `DJANGO_DEBUG` now **defaults to False** (released 25 Sep); tests no longer depend on `.env`'s
  DEBUG (conftest forces plain-HTTP test servers). 58 pass with DEBUG on, off or unset.
- Load test on Krystal (24 Sep, 23:48): 40 volunteers × 10 min, 775 passports, p95 < 0.42 s,
  0 app errors (24 tool-caused duplicate-phone 400s). Report: Claude Docs "Bike + Brew Krystal
  Test Report". cPanel Resource Usage: 0 faults on every limit (CPU est. ~70% of one core during the test,
  memory 117 MB of 1 GB). Load-test data cleaned up 25 Sep — Krystal back to 0 submissions.
- **Railway fixed (25 Sep, 00:18 redeploy):** `DJANGO_DEBUG` was explicitly True — now False
  (verified: http→https 301, HSTS, secure cookies, plain 404, CSRF OK). Misnamed
  `DJANGO_PUBLIC_MESSAGES_ALERT_EMAILS` renamed to `DJANGO_PUBLIC_MESSAGE_ALERT_EMAILS` (same value).
- The personal desktop PC (main machine again since the laptop died, 15 Nov) has a dev setup:
  Python 3.11 `.venv`, `pip install -r requirements-dev.txt`, `playwright install chromium`,
  Railway CLI (linked to "Make Your Mark"), Node.js, GitHub CLI (signed in as Kentigern), WinSCP
  (saved site "MakeYourMark"), `ssh krystal` alias in `~/.ssh/config`. 120 tests pass (15 Nov,
  with `DATABASE_URL` pointed at SQLite). The Windows ssh-agent is **not** set up on this PC yet,
  so Steve types the key passphrase himself and `ssh -o BatchMode=yes krystal` fails.

**Domains:** `bikeandbrew.org` is an alias of the account's main domain. The 24 Sep plan to make it
a full domain is superseded by the 29 Sep layout (see Hosting above); intake runs on
staging.bikeandbrew.org meanwhile, and the switch needs no data migration.

Done and on Railway: ticket numbers, draw from issued numbers, email retry, notes
alerts, public message page (off), yellow/black wheel, 10s Resend timeout.
Repo is set up for two PCs (work + Steve's personal PC, both with Claude Code);
`scripts/fix_claude_path.bat` fixes a Claude Code install that isn't on PATH.

Tested live on Railway (2026-09-23), all passing: confirmation email end to end
(Resend, verified sender); failed send → admin resend; ticket backfill; Save & Exit
with no email (tickets issued, no email); notes alert to staff; raffle CSV export
(108 rows, ticket number/name/email/phone — mailing address removed because multi-line
addresses broke it in spreadsheets); live draw revealing the winner's own issued
ticket. Tested only locally: bulk retry, public message page (off on Railway), 10s
timeout, data-transfer matching. Nothing tested on Krystal yet. Railway holds one test
RaffleWinner (removed by `reset_intake_data` if Railway becomes the fallback).

Day 1 MVP — remaining (Day 1 may be brought forward at short notice):
1. Later, raise HSTS (`DJANGO_SECURE_HSTS_SECONDS`) once HTTPS has been solid for a while.
2. Domain switchover, app side (runbook Phase 3): makeyourmark.co.uk is already live on Krystal
   (7 Nov, done in the MakeYourMark project, no rename). Remaining: app → a subdomain of
   makeyourmark.co.uk, and bikeandbrew.org's redirect. No longer blocked: Steve is webmaster.

**Krystal is current (29 Nov 2026):** deployed OK from `master` (migrations up to `0031`): the
15-second spin, tickets issued only at Save & Exit plus the **Raffle tickets frozen** switch,
logging closed for everyone, and **Raffle complete**; then the one-script deploy (`d7a88a9`), so
from the next deploy on `deploy_krystal.sh` starts with the activity check and its question. To wrap up 2026, Admin → Seasons → 2026:
untick **Passport logging open**, tick **Raffle tickets frozen**, set **Raffle concluded at**
(draw was 28 Nov). The 25 Nov release lifted the 15 Nov deploy hold (Steve decided `f7b1d47`,
"email me a copy of a submission's confirmation email", goes to production). Steve runs deploys
himself (`ssh krystal`, his key's passphrase; or cPanel Terminal).

Waiting on Steve: recipient lists for `DJANGO_NOTES_ALERT_EMAILS` / `DJANGO_PUBLIC_MESSAGE_ALERT_EMAILS`;
the boss's wishes for the confirmation email design (it's a hand-coded HTML template —
logo, wording, conditional messages, an existing MARK/Mailchimp design are all possible;
admin-editable wording deferred until after Day 1).

**Parked** (don't pursue unless asked): bulk email campaigns (only ever to bearers who have
*granted* that purpose's consent);
recording Resend bounces (needs a webhook). (Load testing: done 24 Sep — the kit's cleanup
must never run once real tickets are emailed.)

## How Steve likes to work

- **Lean v1s**: build the smallest genuinely useful version; name what's deferred.
- **Verify larger/riskier changes in a real browser** (pytest-playwright + screenshots,
  temp test files deleted after). **Skip verification for small edits** — just make them.
- Commit/push only when asked; he usually works directly on `master` and asks to push.
- Before anything that changes live sites (Railway variables, deploys, data), confirm first.
- Plain-English summaries; he's the owner, not a full-time developer.

## Gotchas learned the hard way

- Steve's local `.env` holds the **live** settings (live Resend key, alert addresses, a
  MySQL `DATABASE_URL`). Run tests/`manage.py` locally with `DATABASE_URL=` blanked to use
  SQLite; `passports/tests/conftest.py` blanks the Resend key and alert lists for every test.
- New-admin-model checklist: Site Admin only sees it after a data migration grants the
  permissions (pattern: `0009`, `0014`, `0022`) — superusers see everything, so it's easy to miss.
- `DJANGO_DEBUG` used to **default to True when unset** (now False; local dev sets
  `DJANGO_DEBUG=True` in `.env` if wanted). Krystal staging ran with `DEBUG=True` until
  24 Sep (no HTTPS redirect, debug error pages). Fixed in its `.env`; with DEBUG off, Krystal's
  LiteSpeed works with `SECURE_PROXY_SSL_HEADER` (http→https 301, HSTS, secure cookies, CSRF OK).
- Windows **PowerShell `>` writes UTF-16** — use cmd or Git Bash for `dumpdata > file`.
- `bikeandbrew.org` is a cPanel **alias (parked domain)**: no document-root setting; check domain types with `uapi DomainInfo list_domains` in cPanel Terminal. Removing an alias can drop its DNS zone — export records first.
- Krystal's database is **MariaDB**: it can't enforce conditional unique constraints, so "one
  current season" is enforced in `Season.save()` (W036 silenced); the app turns on strict mode
  for MySQL connections (was W002). Both live on Krystal since 1 Oct (strict mode came up
  cleanly on real MariaDB).
- Krystal MySQL needs `?ssl_disabled=true` on `DATABASE_URL` (PyMySQL SSL handshake fails otherwise).
- WhiteNoise manifest storage: a missing `collectstatic` makes every page 500.
- `dumpdata` returns nothing inside the pytest harness — tests serialize directly instead.
- SQLite "database is locked" under concurrent load is a local-only artefact (MySQL/Postgres are fine).
- Resend free tier is ~100 emails/day — watch it when testing with real sends.
- Intake numbers have gaps where test submissions were deleted; they're never reused.
- `.sh` files must stay LF (`.gitattributes`) — bash on Windows fails on CRLF scripts; `.bat` files stay CRLF.
- The push hook matches the text `git push` anywhere in a command, so an unrelated command mentioning it can be refused — use the `# claude-md-reviewed` comment.
