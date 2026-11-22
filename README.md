# EquiPlan — SolveX

**MH26-03 | Maatram HackForge | Student Availability Planner**

EquiPlan helps the office team plan community events around student availability, location, travel time, capacity and institutional reach. A CP-SAT engine produces auditable recommendations; the office retains final confirmation authority.

> **Current status:** Phase III integrated prototype, synthetic data only. This private repository is for team review and feedback. Do not enter actual student data or publish demo credentials.

## Run locally

Install Docker and Docker Compose, then run from the repository root:

```bash
docker compose up --build
```

Open http://localhost:8000. API documentation: http://localhost:8000/docs.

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

- `frontend/` — React, TypeScript and FullCalendar
- `equiplan_app/` — FastAPI, role authorization, persistence, background jobs
- `equiplan_v1/` — OR-Tools CP-SAT scheduling and validation
- `compose.yaml` — local PostgreSQL demo

## Feedback and collaboration

Open a GitHub issue using the Feedback template. Include the workflow, expected behavior, actual behavior, a proposed improvement, and whether the issue affects the hackathon demo. Use feature branches and pull requests for changes; see [CONTRIBUTING.md](CONTRIBUTING.md).

Remaining gates: real-browser/mobile acceptance, live Supabase test authentication, authorized email delivery, deployment and security/usability review. No production deployment or real data has been authorized.

## Team SolveX

Sanjay Kumar S · Abisri M · Shenbaga Kasthuri R · MeenaPriya M
