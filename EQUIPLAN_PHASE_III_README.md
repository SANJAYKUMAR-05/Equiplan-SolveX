# EquiPlan Phase III — SolveX integration handoff

**MH26-03 · Student Availability Planner for Maatram Events**
Sanjay Kumar S · Abisri M · Shenbaga Kasthuri R · MeenaPriya M

## Status

A working, standalone synthetic-data full-stack application (not a deployed service). It carries the V1 OR-Tools solver forward unchanged. The approved React/TypeScript/FullCalendar, FastAPI/Python, PostgreSQL and Supabase Auth direction is retained. SQLite is also supported for a quick local demo. The original archive includes a compiled frontend. The GitHub repository tracks source, tests, the reproducible data seed and benchmark evidence; generated frontend assets and local logs are excluded. **Do not use real Maatram student information or expose the synthetic role picker to the public internet.**

## 1. Start the app

### Fast local demo (without Docker)

For a fresh GitHub clone, build the frontend first with `cd frontend && npm ci && npm run build && cd ..` (Node 24). The original downloadable archive already includes the compiled frontend.

Python 3.12, a working pip environment, and this extracted folder:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements_app.txt
EQUIPLAN_DEMO=1 python -m uvicorn equiplan_app.api:create_app --factory --host 127.0.0.1 --port 8000
```

On Windows PowerShell use `.venv\Scripts\Activate.ps1` and `$env:EQUIPLAN_DEMO="1"` separately before the uvicorn command. Open **http://127.0.0.1:8000**. API reference: http://127.0.0.1:8000/docs.

This creates `equiplan_demo.db` on first startup, containing 1,000 synthetic students, 50 institutions, and a draft weekend programme with 8 candidates. It persists between runs. The locale/horizon uses the fixture Monday 2026-11-23 (28 days, Asia/Kolkata). Use a different new database URL for a fresh demo rather than deleting a database.

### PostgreSQL Docker local demo

From a machine with Docker and Compose installed:

```bash
docker compose up --build
```

Open http://127.0.0.1:8000. PostgreSQL data is persisted in `equiplan_demo_data`; only the web app port is mapped to localhost. This Compose file is deliberately demo-only. Its default database password is not suitable for deployment; use `EQUIPLAN_DB_PASSWORD` with a URL-safe local test value if needed. Docker builds were not exercised in the current environment; the same SQLAlchemy/psycopg stack was tested against an actual PostgreSQL 17.7 instance.

### Source development

Use Node 24 and npm. To rebuild and run frontend tests:

```bash
cd frontend
npm ci
npm run build
npm test
```

`npm run dev` proxies API calls to the backend on localhost:8000. The prebuilt frontend is served by FastAPI at `/` when present. Restart or refresh after rebuilding.

## 2. Demo walkthrough

1. Choose a Student account. Mark Saturday and Sunday available, or explicitly unavailable; leave unknown days unsubmitted. Add a date exception and save. Calendar preview shows repetition and exception precedence.
2. Sign out and choose Office planner. Check overview and roster, then open Planner and the seeded weekend request. Edit/add candidates as necessary: same event ID denotes alternatives; target filters must agree across its options. Resource IDs represent rooms, mentors or other uniquely shared resources. The synthetic travel zones and costs are illustrative, not verified road distances.
3. Select Balanced equity and Run optimization. The engine executes as a durable background job. Inspect selected options, worst institutional coverage, maximum allocations, participation floor, travel, option filtering and objective certificates. A partial or stale result is not approvable.
4. When a result is current and `PROVEN`, choose Confirm & create invitations. Confirmation and the invitations/outbox are committed atomically. Repeated confirmation of the same revision is idempotent. No email is sent.
5. Copy any invited student ID from the office invitation table. Sign out and open that synthetic student by ID. Accept or decline a session. Return to Office to record attendance separately and queue pending RSVP reminders.
6. Choose Admin to see users, institutions, audit activity, and local outbox. Admin can deactivate/reactivate students or institutions and create synthetic institutions. Staff provisioning is reserved for trusted operators. Admin can access office facilities.

## 3. Architecture and consistency

| Component | Responsibility |
|---|---|
| React + TypeScript + FullCalendar | Three role workspaces; weekly pattern, date overrides, planning form, proof details, invitations, attendance and administration |
| FastAPI `/api/v1` | Server-enforced role checks; revisioned write contracts; immutable approved plans; audit |
| PostgreSQL / SQLite | Users/institutions, student availability, requests, jobs, invitations, outbox and audit; relational constraints and JSON snapshots |
| OR-Tools CP-SAT V1 | Feasible schedule generation and lexicographic objectives with analytical certificates |
| Persistent worker | Claims queued jobs from DB; one running job, four outstanding; soft solver budget and lease, marks expired work as error; retains results |

All mutations use a serialized dataset coordination row within the database transaction. Every availability or institution/account change affecting scheduling increments the dataset revision. Each job carries the immutable input snapshot, hash, plan revision and dataset revision. A confirmation re-reads the current snapshot under the write lock and re-audits constraints and participation floor. Confirmed sessions add travel footprints as student commitments and disable overlapping shared-resource options in subsequent planning requests. Invited seats remain reserved even after a decline until explicit cancellation; no automatic reallocation. Cancellation keeps historical invitations, supersedes pending notices, queues cancellation notices and releases resource and student commitments.

RSVP and attendance are separate fields and separate commands. A student's own invitation is not visible to another student. Reminder and cancellation notices are idempotent by invitation+kind; responses supersede queued reminders. The outbox is intentionally local-only; external provider and reliable delivery worker remain unconfigured.

## 4. Auth boundary / Supabase test integration

Demo login is opt-in and issues short-lived process-local signed tokens for synthetic accounts. It is not production authentication. Without demo mode, the app requires a trusted HTTPS `EQUIPLAN_SUPABASE_ISSUER`, verifies RS256/ES256 JWTs using the issuer's JWKS, validates audience `authenticated`, expiry and issuer, and looks up the active role in the database by the authenticated subject. A token role claim never grants application privileges.

To connect a separately authorized Supabase **test** project:

1. Configure asymmetric JWT signing in that project and create test Auth users manually. Do not enable demo mode in the server. No real password is stored by EquiPlan.
2. Build frontend after setting `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY`. Only the publishable key (not a service-role key) belongs in the web build. The SDK performs email/password sign-in and refreshes in-memory tokens; sign-out clears local state.
3. Set `EQUIPLAN_SUPABASE_ISSUER=https://<project-ref>.supabase.co/auth/v1` and `EQUIPLAN_DATABASE_URL` for a dedicated initialized synthetic test database. Start the server to seed it.
4. Use the trusted operator CLI `python -m equiplan_app.provision office-demo <auth-user-subject-uuid>` to bind a synthetic account to a test Auth identity. Account roles are not changed. Repeat for permitted test roles.
5. Test sign-in and revocation/expiry before any real activation. The live Supabase project and credentials were not available in this workspace. Local asymmetric signature and claims tests use a generated RSA key with a JWKS stand-in and exercise actual database role mapping.

Official auth reference: https://supabase.com/docs/guides/auth/jwts

## 5. Tests and reproducibility

```bash
python -m unittest -v equiplan_app.test_integration equiplan_app.test_auth equiplan_v1.test_engine equiplan_poc.Checks
python -m equiplan_app.http_smoke
cd frontend && npm test
```

The HTTP smoke test launches a temporary localhost server, exercises the 1,000-student dataset, and uses an isolated SQLite DB by default. Set `EQUIPLAN_SMOKE_DATABASE_URL` only to a new disposable PostgreSQL database to test that dialect. It will seed and confirm data in that database. The two recorded evidence JSONs show verified full-size runs. Solver elapsed times depend on hardware; these are not production latency promises.

### Recorded results

| Evidence | Result |
|---|---:|
| Python regression/authentication/integration tests | 62/62 passed |
| TypeScript/Vitest model and DOM tests | 6/6 passed |
| Built frontend | successful |
| Live HTTP smoke, SQLite | PASS, 475 allocated, 2.691 s solver |
| Live HTTP smoke, PostgreSQL 17.7 | PASS, 475 allocated, 2.611 s solver |
| Both full-size runs | all 50 institutions reached, 44.82% worst institution coverage, zero violations, 475 confirmed in-app invitations, 474 local reminders, zero external messages |

The seed differs from the original equal-institution v0.1 benchmark; allocation counts should not be compared across those different candidate portfolios. Tracked full-size evidence: `phase3_http_evidence.json` and `phase3_postgres_evidence.json`. The original archive contains the local test/build logs; new GitHub Actions results are recorded in the repository's Actions tab.

For local browser acceptance, install Playwright as a development-only dependency (`pip install playwright`, `python -m playwright install chromium`) then run `python -m equiplan_app.browser_smoke` with the frontend built. This script covers student form, planner draft and optimization, explanations, confirmation, invitations, RSVP, attendance, administrator view and mobile widths. Chromium could not launch in the engineering workspace due to a restricted socket permission; browser visual acceptance remains a gate. DOM tests mock the API and calendar rendering, while live HTTP tests use the real DB, worker and solver.

## 6. Explicit remaining gates

- Validate all approved baseline decisions against actual Maatram workflows and permitted representative data. The current fixture is wholly synthetic and a fixed 28-day horizon (rolling horizon, travel matrix maintenance and migration of future date exceptions remain planned).
- Live Supabase test project integration with authorized test accounts, role lifecycle, key rotation/revocation, and security review. Do not publicly expose the demo role picker, data or credentials. Separate staff/account administration, rate limits, retention, database privileges/RLS, backup strategy and deployment monitoring are still required.
- Production schema migrations (current initial schema uses SQLAlchemy create_all), bounded resource limits, dedicated durable worker processes, cancellation/hard timeouts, queue retention, observability and concurrent load tests. The worker lease prevents late writes but is not a hard kill. Start as one app process for demo use.
- Test responsive UI in real browsers, evaluate accessibility and conduct office/student usability tests. The included browser script must pass on the target laptop/CI before declaring UI acceptance.
- Integrate an approved transactional email provider with delivery state, retries, suppression and time-based reminder rules; no live messages were sent. Add office completion and controlled replan workflows, real route validation, opt-in notification preferences and post-session operational rules.

No deployment, real user enrollment, email delivery, or external repository mutation has been performed.
