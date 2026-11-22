# EquiPlan V1 — SolveX

**Engineering deliverable · local synthetic-data prototype**

Sanjay Kumar S · Abisri M · Shenbaga Kasthuri R · MeenaPriya M

This package implements the next execution phase after the v0.1 mathematical proof-of-concept: an OR-Tools CP-SAT engine, extended synthetic validation, explanations, bounded background execution and a versioned FastAPI office-approval workflow. It does not connect to a live institution system or use actual student records. The available v0.1 model and decision details are the technical reference; reconcile the complete approved baseline before deployment.

## 1. Run locally

Requires Python 3.12. On a clean virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
python -m pip install -r requirements_v1.txt
python -m unittest -v equiplan_v1.test_engine equiplan_poc.Checks
python -m equiplan_v1.benchmark --budget 10 --seeds 10
```

The original Python model is retained as a source for the reproducible seed-42 fixture. The included `equiplan_benchmark.json` is the original evidence, `benchmark_v1.json` is the new evidence, and `test_v1.log` captures regression execution. The benchmark runner overwrites its named output and sample file on rerun. Expect different runtimes and possibly tied assignments on different hardware; CP-SAT uses four workers and a fixed solver seed, not a deterministic search guarantee.

### Recorded validation

51 tests passed (31 V1 and 20 original-model tests), including 40 exhaustive tiny-policy checks within one V1 test. The 11 balanced-policy benchmark runs (legacy seed 42 plus ten extended seeds, each 1,000 students and 50 institutions) all returned fully proven lexicographic optima, zero audited hard-constraint violations and all 50 institutions reached, within the configured 10-second solve budget.

| Metric | V0.1 legacy | V1 legacy | V1 extended (10 seeds) |
|---|---:|---:|---:|
| Allocations | 520 | 520 | 475 each |
| Distinct students | 519 | 520 | 475 each |
| Institutions reached | 50 | 50 | 50 each |
| Worst institutional coverage | 45% | 45% | 44.82–45.45% |
| Proven participation floor | 494 | 494 | 452 each |
| Hard-constraint violations | 0 | 0 | 0 each |
| Runtime | 49.940 s | 0.343 s | 2.293–4.465 s (median 3.266 s) |

The legacy speedup is about 146× for the recorded runs, not a general service-level guarantee. Extended fixtures intentionally change options and constraints, so their allocation counts are not directly comparable to the legacy result.

## 2. Optimization contract

The planning horizon is 28 days from a Monday and the time zone is Asia/Kolkata. An event has a set of alternative sessions. At most one option can be selected per event. Every selected option has at least one attendee. Eligibility includes active status and institution/year/group targeting. An attendee needs full availability, including travel, without overlap with existing commitments or another assignment. Missing availability or travel data fail closed. Physical routes require outbound and return durations (including same-city trips); online events have zero travel and do not count as local physical attendance. Shared resources cannot overlap. Allocation cardinality counts seats, while institutional coverage counts distinct students.

Coverage denominator: each institution's active students eligible for at least one enabled, positive-capacity event option, including those without usable availability or travel. The worst institutional coverage is represented in integer basis points (1 bp = 0.01 percentage point), rounded down. Define M as the proven largest number of feasible allocations and F=ceil(0.95*M). Lexicographic optimization fixes each proven objective before optimizing the next:

| Policy | Objective sequence |
|---|---|
| max_participation | maximize allocations; maximize distinct students |
| local_first | maximize allocations; maximize local physical allocations; minimize travel; maximize distinct students |
| balanced | maximize allocations to obtain M; enforce F; maximize minimum institutional coverage; maximize allocations; minimize travel; maximize distinct students |
| min_travel | maximize allocations; minimize travel; maximize distinct students |

## 3. Solver engineering

- Exact compression: group students of the same institution with identical feasible session footprints, travel costs and locality indicators. Compatible subsets become integer count variables. Unpack into individual synthetic IDs; wide option sets fall back to individual binary variables.
- Max-flow upper bound: enumerate small resource-compatible event portfolios and compute the maximum feasible institutional quota treating each reached student as one seat. This relaxation is safe because every distinct reached student needs a seat. A feasible witness matching the upper bound certifies the fairness objective.
- Min-cost-flow lower bound: for portfolios that attain the proven coverage level, relax distinct coverage to allocation quotas and ignore student clashes. The resulting travel cost cannot exceed the true minimum. A separate distinct-student feasible flow can match that bound and certify optimality. No proof is claimed from incomplete portfolio enumeration.
- The remaining objectives use CP-SAT. A single wall-clock solve budget is shared among stages including model compilation and analytical bounds; Python postprocessing and native solver calls can cause small overruns. This is a soft limit, not a kill guarantee.
- `PROVEN` means every lexicographic objective was certified. `PARTIAL` retains a valid incumbent but has at least one unfinished objective (or unproven maximum). `TIMED_OUT` means no incumbent. `NO_FEASIBLE` means zero allocations proved. Forced-option `NO_POLICY_SOLUTION` means infeasible under the retained policy floor. No partial result is labelled optimal or eligible for the prototype approval route.
- Every returned allocation is audited for hard constraints using domain rules outside the solver model. The brute-force test enumerates complete small assignments to compare policy optima; it shares the domain feasibility rules, so it does not establish independent semantic validation.

## 4. Explainability

Each option includes a filtering breakdown (e.g. unknown availability, travel limit, conflicting commitment), feasible and allocated counts, remaining capacity for selected options, other selected options for its event, and resource conflicts. These are structural explanations, not claims of causal optimality. Objective proof records provide stage status, value, bound and analytical proof marker where appropriate.

Call `compare_alternative(snapshot, proven_result, option_id, time_budget_s)` to force an option to receive at least one seat; the original proven allocation floor is retained. For fully proved comparisons the first differing objective gives the reason an option ranks lower, or identifies another equally optimal schedule. Unproved comparisons are explicitly labelled. This is a Python engine feature, not yet exposed as an API endpoint.

## 5. Local office workflow

Start only on your local machine:

```bash
export EQUIPLAN_OFFICE_DEV_TOKEN='replace-with-a-local-demo-secret'
python -m uvicorn equiplan_v1.api:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/docs`, authorize with your local development token, and use the following sequence:

| Step | Endpoint | Body / purpose |
|---|---|---|
| 1 | PUT /v1/planning-requests/demo-01 | contents of `sample_request.json` (expected_revision=0) |
| 2 | POST /v1/planning-requests/demo-01/jobs | `{"expected_revision":1,"policy":"balanced","time_budget_s":10}` |
| 3 | GET /v1/jobs/{job_id} | poll queued/running/completed state; inspect results, proof and explanations |
| 4 | POST /v1/jobs/{job_id}/approve | send expected_revision=1 and expected_snapshot_hash from job result; only proved current revision may be approved |
| 5 | GET /v1/audit | inspect audit events |

The snapshot hash and revision protect against stale recommendations in this single-process demo. No automatic rescheduling after approval; approved requests are immutable. No invitations are sent. Queue defaults: one active worker, three waiting jobs; requests and stored jobs are capped at 100 and 256. No cancellation endpoint or durable storage exists. Health endpoint is intentionally public; workflow endpoints require the configured office token.

## 6. Necessary production engineering gates

1. Reconcile all eight approved baseline decisions against the actual integrated schema and validate domain semantics with the office team.
2. Replace local demo token with verified Supabase JWT and institution/office role checks; implement row-level security, authorization tests, consent, retention and data minimization.
3. Persist immutable snapshots, results, approval records and audit events transactionally in the application database, with concurrent revision checks and idempotency.
4. Move optimization to dedicated worker processes with durable queues, hard limits, cancellation/retries, monitoring and deployment load testing. Provide manual office review/override policy for partial results if approved; do not silently weaken constraints.
5. Link approval to an explicit, auditable notification outbox. Test failure recovery without sending real invitations during validation.
6. Validate on permitted, de-identified representative data and repeat performance testing on target infrastructure. Synthetic tests are encouraging, not production acceptance.

## Technical reference

- OR-Tools CP-SAT solver: https://developers.google.com/optimization/cp/cp_solver
- Solver time limits: https://developers.google.com/optimization/cp/cp_tasks
- Benchmark and regression evidence included in this package.
