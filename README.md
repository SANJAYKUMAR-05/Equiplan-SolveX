# EquiPlan — Student Availability & Event Scheduling Platform

**An intelligent scheduling platform powered by OR-Tools CP-SAT optimization**

EquiPlan is a student availability-based event scheduling platform designed to help institutions organize community events efficiently.

The platform considers student availability, geographical location, travel time, session capacity, and institutional reach to generate feasible and balanced scheduling recommendations.

It uses an optimization engine to evaluate scheduling constraints and recommend suitable event sessions, while keeping final approval under the control of the office team.

### Tech Stack

- **Frontend:** Next.js, React, TypeScript, Tailwind CSS
- **Backend:** Python, FastAPI
- **Database:** PostgreSQL
- **Optimization:** Google OR-Tools CP-SAT
- **Infrastructure:** Docker, Docker Compose

### Project Status

Phase III integrated prototype — synthetic data only.

> This project is an adaptation and further development of the original EquiPlan project. Original contributors and ownership are credited in the repository.

## Run locally

Install Docker and Docker Compose, then run from the repository root:

```bash
docker compose up --build
```

Open the Next.js application at **http://localhost:3000**. The existing Vite compatibility demo remains at http://localhost:8000. API documentation: http://localhost:8000/docs.

The demo seeds 1,000 synthetic students and 50 institutions. Sign in as a synthetic Student, Office planner or Administrator. See [the complete setup guide](EQUIPLAN_PHASE_III_README.md) for Python development, testing and the Supabase test configuration.

## What to review

- **Student:** recurring availability, date exceptions, invitations and RSVP.
- **Office:** candidate sessions, feasibility, balanced optimization, explanations and approval.
- **Admin:** institution and user management, audit trail and notification outbox.
- **Algorithm:** travel feasibility, resource conflicts, 95% participation floor, equity and provable optimization.

## Evidence

| Validation | Recorded result |
|---|---:|
| Backend tests | 62/62 |
| Frontend tests | 6/6 |
| PostgreSQL synthetic acceptance | 475 allocations, 50/50 institutions |
| Hard-constraint violations | 0 |
| External messages sent | 0 |

Recorded solver time on the PostgreSQL smoke run: 2.61 seconds. This is not a production service-level commitment. [Validation evidence](phase3_postgres_evidence.json) · [V1 benchmark](benchmark_v1.json).

## Project layout

- `web/` — Next.js 16, React, TypeScript, Tailwind, FullCalendar, React Query-ready dependencies and SolveX theme
- `frontend/` — Original Vite compatibility frontend retained intact
- `equiplan_app/` — FastAPI, role authorization, persistence, background jobs
- `equiplan_v1/` — OR-Tools CP-SAT scheduling and validation
- `compose.yaml` — local PostgreSQL demo

## Feedback and collaboration

Open a GitHub issue using the Feedback template. Include the workflow, expected behavior, actual behavior, a proposed improvement, and whether the issue affects the hackathon demo. Use feature branches and pull requests for changes; see [CONTRIBUTING.md](CONTRIBUTING.md).

Remaining gates: real-browser/mobile acceptance, live Supabase test authentication, authorized email delivery, deployment and security/usability review. No production deployment or real data has been authorized.

## Team SolveX

Sanjay Kumar S · Abisri M · Shenbaga Kasthuri R · MeenaPriya M

## Implementation status — 24 November 2026
The Next.js application now reuses the validated Phase III workflows and adds student dashboard/profile and travel editing, office heatmap, admin paginated student management, synthetic-only CSV import (simple unquoted CSV), admin staff provisioning, and operational charts. New backend endpoints are covered by regression tests. The demonstration is **synthetic only** and is not a production deployment.

**Pending against the master implementation brief:** polished independent App Router page modules (the functional views currently use a shared client application), production-grade Supabase account provisioning, Alembic migrations, Redis/Celery notification delivery, real email/SMS/WhatsApp providers, hybrid session allocation, complete student/institution bulk import workflow, proper CSV quoted-field support, confirmed-event replanning, and full Playwright mobile E2E acceptance. Do not use real student data or expose the demo role picker publicly.

Development quick start: `docker compose up --build -d`. Open `http://localhost:3000/login` and select a labelled synthetic role. Use `http://localhost:8000/docs` for REST documentation. No live messages are sent.


## Availability collection and reminders — implementation review
The office heatmap now shows Saturday/Sunday completeness for each of the
four weeks in the demonstration planning horizon. Explicit UNAVAILABLE
responses count as submitted; missing availability remains UNKNOWN. Office
users can review incomplete respondents and queue one in-app reminder per
student per week. The database enforces deduplication and updates the
student's reminder status when both weekend days are answered.

There is **no external notification provider**: no email, SMS or WhatsApp
messages are sent. The UI explicitly labels this as a synthetic-only in-app
demonstration. Real outbound reminders and a rolling planning horizon remain
separate follow-on work. Quick weekend presets let students submit a repeatable
Saturday/Sunday pattern with fewer taps; date-specific exceptions still
override the recurring pattern.


## Rolling planning calendar (PR #4)
- `control.week_start` remains an **immutable Monday anchor** for existing
  relative day indexes, approval snapshots and confirmed invitation footprints.
- The current **28-day planning view advances every Monday in Asia/Kolkata**
  without a cron job, data rewrite or new database table.
- `GET /api/v1/me` returns `planning_week_start`, `window_start_day`,
  `window_end_day` and `window_end_exclusive`; old `week_start` is unchanged.
- Office availability heatmaps and weekend reminder weeks use the moving view.
  Student date exceptions and new session drafts can select dates after the
  original 28 days, and old date-specific overrides remain stored.
- Confirmed invitations, historical event IDs, snapshots and conflict footprints
  are still represented in their original absolute-epoch coordinates.
- The domain bounds allow day indexes for approximately 100 years; this is a
  bounded engineering safeguard, not a plan for long-term data retention.
- Demo limits remain: past-date draft validation and archive/retention policies
  are not implemented in this change. New scheduling continues to require human
  office approval. No real messages or students are involved.


## Scheduling safety — PR #5
All enabled event candidates are server-validated when an Office/Admin user
creates or edits a planning request and again when optimization is queued.
Events must start **strictly in the future in Asia/Kolkata time** and fall
within the current moving 28-day planning view. Input validation returns
HTTP 422; a previously valid draft that has expired returns HTTP 409 when
queued. On approval the **selected sessions** are rechecked to prevent
a solved job crossing a start time before office confirmation.

Disabled legacy alternatives may remain in saved draft data without becoming
schedulable. Confirmed historic events remain readable, cancelable and
idempotent on approval retries; no existing records are rebased or deleted.
Date pickers default to the next upcoming Saturday and avoid past dates,
but **server-side validation is authoritative**, including same-day times.
No delivery provider, migration, background scheduler or new infrastructure
is introduced. The synthetic 2026 regression fixture uses a deterministic
clock so tests remain repeatable after that demonstration weekend passes.

## MH26-03 acceptance audit (25 November 2026)

Scope: official Problem Statement Catalogue, printed pages 6–7, using only synthetic data.

| Requirement | Current prototype |
|---|---|
| Student weekly/weekend availability, recurring patterns and date exceptions | Implemented |
| Student, Office and Admin role separation | Implemented in synthetic demo; live Supabase provisioning remains pending |
| Office availability by institution, year or group | Combined cohort filters and full-slot availability counts implemented; reminder targeting remains institution-based |
| Suggest event dates and let office confirm | CP-SAT candidate optimization and human confirmation implemented |
| Session invites and confirmed-attendance list | In-app invitations, separate accepted RSVP list and recorded attendance implemented |
| Reminders via email, SMS or WhatsApp | External provider not configured; in-app reminder demonstration only |
| Add/import students and institutions, manage roles | Synthetic student and institution CSV import, institution add/deactivate, and protected demo staff creation, role changes and activation controls; production identity management pending |
| Remove old data and activity log | Activity log, account deactivation and confirmed cleanup of expired availability exceptions implemented; wider historical retention policy pending |

This is a hackathon prototype, not a production release. Attendance recording in the synthetic walkthrough is a simulation; no real session or message is sent.

For a write-enabled end-to-end browser check, use a disposable synthetic-only instance:
```bash
cd web
EQUIPLAN_ACCEPTANCE_URL=http://127.0.0.1:3002 EQUIPLAN_ACCEPTANCE_DISPOSABLE=1 node tests/acceptance.mjs
```
The test creates a synthetic student, saves availability on a phone-sized viewport, filters the audience, creates and optimizes a session, confirms the invitation, accepts RSVP, records attendance and checks the audit log. Do not run it against the team's normal shared demo database.

## Admin housekeeping
The Next.js Admin workspace includes a Housekeeping page for local synthetic
data. Import up to 100 fictional institutions from CSV (`id,name`, IDs starting
with `demo-`, names starting with `Demo `), preview duplicate/invalid rows, then
explicitly confirm the batch. The import is atomic and supports quoted names.

Administrators can change the office/admin role and active status of unbound
synthetic staff accounts. Their own account, seeded recovery accounts and
externally bound accounts are protected. Production identity provisioning
remains outside this demo.

Expired-availability cleanup removes only date exceptions before the current
planning week (Asia/Kolkata), following explicit preview and confirmation.
A dataset revision or planning-week change invalidates the preview.
Recurring availability, future exceptions, plans, jobs, invitations, attendance,
notification records and the activity log are not deleted. There is no automatic
purge or production retention policy. All three new operations are demo-only.
