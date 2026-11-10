# DARYA Project Guidance

## Before implementation

- Protect accepted baselines. Inspect the real running architecture, current data flow, existing dependencies, relevant acceptance reports, and the latest `PRODUCT_TRUTH_LEDGER.md` before changing code.
- Do not silently redesign accepted UX or broaden the authorized phase. Never begin a future phase without explicit user authorization.
- Update only Product Truth Ledger entries affected by the task. Use only `LOCKED`, `SCHEDULED`, `IMPLEMENTED`, and `VERIFIED`; `VERIFIED` requires actual acceptance evidence.

## Stable product truths

- DARYA is the primary product brand. Tide / 潮汐 is the world and internal metaphor; existing `tide_*` technical names may remain.
- CENTER owns relationship, current judgment, and direction. SIDECAR owns work objects, evidence, and optional depth. Do not turn Sidecar into a generic dashboard or duplicate Center.
- Do not expose private chain-of-thought. Give concise conclusions, evidence, decisions, and inspectable outputs instead.
- Do not create fake functionality, fake citations, mock-only acceptance, decorative buttons with no real path, or fixed text presented as generated capability.
- Reuse the existing `GeneratedItem` / `GeneratedItemVersion` and artifact quality/review contracts; do not create competing persistence or reviewer systems without an explicit architecture decision.
- `impeccable` may critique, audit, or polish visuals, but root `PRODUCT.md` and `DESIGN.md` are compatibility views beneath the Product Truth Ledger. The Skill may not silently redesign accepted DARYA UX or visual identity.

## Engineering and acceptance

- Prefer the smallest replaceable vertical slice that reuses accepted architecture. Preserve failure, empty, and rollback paths.
- Perform real vertical acceptance proportional to the phase. Automated PASS is not Product Visual PASS.
- For desktop visual acceptance, 1600×1000 is primary authority and 1440×900 is secondary. Record honestly when browser/manual evidence cannot be obtained.
- Reuse targeted regressions and existing QA/evidence scripts before creating new automation.
- After task completion, keep required frontend/backend services running by default. Stop them only when technically necessary and report why.

## Review delivery

- Prepare one compact review ZIP only when requested. Include only required reports, contracts, decisive evidence, and an index; exclude source trees, dependencies, caches, unrelated screenshots, nested ZIPs, databases, and secrets.
- Report one clean absolute Windows path, its SHA-256, runtime status, frontend URL, and backend URL. Avoid optional stage/baseline archives unless rollback risk genuinely requires one.
