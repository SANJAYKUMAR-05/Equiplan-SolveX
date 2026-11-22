# Contributing to EquiPlan

This repository is the shared technical review workspace for SolveX.

## Review process

1. Run the local synthetic demo and explore one of the three roles.
2. Open an issue with a reproducible observation and suggested improvement; separate bugs from design suggestions.
3. Discuss scheduling-policy or data/privacy changes before implementing them.
4. Create a feature branch from `main`, commit focused changes, and open a pull request.
5. Request a teammate's review, run tests and address feedback before merging.

## Acceptance checks

- Preserve the 95% participation floor for the balanced policy and enforce hard constraints before ranking.
- Never silently approve a stale or partially proven recommendation.
- Preserve role boundaries, explicit office confirmation and distinct RSVP/attendance records.
- Keep all test profiles synthetic; no personal student data, passwords, tokens, .env files, local databases or external sending.
- Confirm Python regression and frontend tests remain green. Add tests for behavioral changes.
- Document limitations and do not present benchmark results as a production guarantee.

See [the Phase III guide](EQUIPLAN_PHASE_III_README.md) for setup and test commands.
