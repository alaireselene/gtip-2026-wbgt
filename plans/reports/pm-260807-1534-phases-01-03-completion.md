# Phases 1–3 Completion

## Status

| Phase | Result | Key evidence |
|---|---|---|
| 1: Bootstrap/runtime | Completed | Isolated clean-source install, tests, build; loopback-only local ports |
| 2: Secure foundation | Completed | Auth/config tests, secret scan, live-capture approval gate |
| 3: Durable events | Completed | Atomic outbox, concurrency winner, retention, snapshot recovery |

## Verification

| Gate | Result |
|---|---|
| Ruff | Pass |
| pytest | 86 passed; 1 upstream Starlette/httpx warning |
| TypeScript | Pass |
| Vite production build | Pass; 989 modules |
| Docker Compose config | Pass |
| Isolated source-only verification | Pass; 85 tests before final password test |
| Frontend credential sentinel scan | Pass |

## Changes

- Exposed plaintext RTSP inference only on host loopback.
- Added local startup, storage, backup/restore, outage, and emergency guidance.
- Added validated live-capture compliance approval artifact.
- Enforced minimum supervisor password length and test-only clean-checkout settings.
- Added transactional event/audit/outbox/snapshot retention.
- Corrected concurrent acknowledgement to return the persisted actor.
- Corrected tech-stack documentation to match actual dependencies.

## Remaining Risks

- Repository still has no committed baseline or PR; shipping was not authorized.
- Starlette TestClient emits one upstream httpx deprecation warning.
- Field use remains blocked on Phase 8 evaluation and operational approval.

## Unresolved Questions

- None for Phases 1–3 scope.
