# Final Sprint 3 release readiness

Owner: Tafadzwa. Updated December 10, 2026. This is the current decision checklist; chronological entries in `SPRINT3_PROGRESS.md` remain historical evidence, including superseded pending statements.

## Current position

Working branch: `feature/sprint3-risk-integration`. Existing implementation remains local and uncommitted. No push, merge or PR. Fetch completed: `origin/main` remains `554883a`; HEAD and that main commit have no committed divergence, but the working tree contains the Sprint 3 implementation. It is not remotely reviewable as a committed release yet.

A newly discovered remote `origin/Adding_GeminiAI` commit **a4c859f** adds early alerts, attendance import, SIS/LMS sync, knowledge/RAG and advisor AI functionality across 104 changed files relative to the earlier reviewed `00a3330`. This existing implementation must be reconciled in an isolated candidate, rather than duplicated or blindly merged. It overlaps models, import schemas, AI source access, admin knowledge review and frontend routes. Nothing from it has been merged into this worktree.

## Verified evidence

- Latest full application baseline: **554 passed, 11 skipped, 17 subtests passed**; frontend **13 passed**; production build passed. See schedule-import acceptance for exact logs.
- The previously skipped risk DB suites were then executed on a fresh local clone: **13 + 5 = 18 passed, zero skips**, including all **11** opt-in DB scenarios. These 18 overlap existing unit coverage and must not be added blindly to the 554 count. Evidence: `ml/outputs/risk-release-checks/20261210195658/`.
- Retained hand-calculated day 7/14/28 checks, future/late-data and grade/schedule leakage checks, missing-feed no-score checks, read-only/FK constraints, multiple-course API inference and new-main-column compatibility. Stale calendar assumptions now derive expected elapsed/end dates from actual offerings; missing coverage is explicitly constructed in the transaction; the current student-service signature and existing section column are respected. No assertion was removed to make a production defect pass.
- The opt-in run revealed PostgreSQL sequences lagging explicit imported IDs. The runner repairs sequence state **only in its fresh disposable clone**, not the source. Source academic fingerprints were unchanged. This exposes a real provisioning preflight requirement for canonical imports; the clean demo's sequence state has not been silently repaired.
- Artifact setup tool/guide were missing from this worktree and restored from the existing reviewed original. Expected hashes remain unchanged. Fresh temporary-directory install and real scored/unavailable smoke passed; bundle is ignored and binaries are untracked. This is not a complete clean-runtime app install.
- Corrected `RISK_INTEGRATION_GUIDE.md`: HTTP risk routes use the main configured application DB with a separate read-only transaction, not the historical standalone risk connector.

## Product backlog acceptance matrix

Baseline: `Doumentation/Sprint Planning/Product Backlog.xlsx`, Sheet1 A2:D12; detailed stories in both repository user-story workbooks. Workbook Done labels are not release evidence. No backlog row is being silently removed.

| Item | Current evidence | Remaining release requirement |
| --- | --- | --- |
| PB-01 accounts/access | Authentication/role regression; assigned-advisor risk access tests | Fresh candidate role matrix and registration/reset/logout/session-expiry acceptance; no cross-student/private-note access |
| PB-02 imports | CSV/Excel academic + immutable schedule/submission/activity + explicit coverage; real inference acceptance | Reconcile existing branch attendance/SIS imports; account/profile Excel and actual academic-profile coverage; sequence preflight; usable complete error reporting |
| PB-03 student dashboard | Academic summaries, consistent graduation estimates, shared support workflow | Recheck full canonical population and privacy settings in the integrated candidate; attendance and agreed student-visible support/flags |
| PB-04 admin dashboard | Existing account/catalog/audit/integration/knowledge APIs and tests | Integrated dashboard/report consistency; accounts and import changes reflected in student/advisor views; truthful risk/statistics labels |
| PB-05 advisor dashboard | Assigned records, plans, support and course-review UI; imported case browser review | All four advisors/population consistency, full approvals/meeting/message/report journeys in candidate; imported attendance where applicable |
| PB-06 prediction/explanation | Frozen inference, calibration, source hashes, SHAP, temporal/coverage and plain-language evidence | Reconcile scope: frozen inputs do not include grades/attendance and do not establish validated High/Medium/Low probability bands. Keep rule-based attention separate from ML probabilities; do not invent thresholds or retrain without approval |
| PB-07 recommendations/interventions | Advisor edit/review/share, student visibility, status/outcome and reminder deduplication/concurrency checks | Integrated resource/actions acceptance and actual reminder scheduling in the selected runtime; completion is not evidence of grade improvement |
| PB-08 conversational AI/RAG | Live Gemini synthetic conversations; scoped tools, advisor-reviewed drafts, approved-source/hash/citation/revocation tests | Reconcile newer branch RAG/advisor assistant; approved authentic university material needed for real policy claims; failure/quota/privacy acceptance |
| PB-09 integrations/notifications | Internal notices, provider failure fallback; synthetic source imports | Reconcile existing SIS/LMS sync/early alerts, validate configured jobs and delivery; synthetic imports are not live Brightspace/SIS integration; email/calendar require actual configured-provider acceptance |
| PB-10 testing/security/performance | Full regression/build plus isolated opt-in risk gate; some visual/concurrency evidence | Current integrated-candidate regression; endpoint timing/query/load measurements, failure/restart/retry checks and user acceptance; no weaker security to pass |
| PB-11 release/feedback | Artifact round-trip, local startup, initial source/presentation/manual work | Fresh-runtime installation, reviewed migration/sequence/backup/restore, target deployment, reproducible source package, updated final slides/manual, rehearsal and feedback |

## Ordered work queue - no teammate wait dependency

1. **P0: build a coherent integration candidate** from this authored work and the existing a4c859f feature set, preserving model semantics, privacy/citations, both sets of tests and database compatibility. Do this in isolation; do not overwrite the current worktree or merge protected/shared branches automatically.
2. **P0: executable release setup/preflight**: clean installation, exact artifacts, schema/migration checks, sequence validation, deterministic preserved population and restore exercise. The skip runner is a test tool, not this installer.
3. **P0: entire user journeys and reliability** on that candidate: student plan -> advisor decision -> student result; meetings without duplicate booking; messages/notices; approved guidance/fallback; imports -> observed record -> prediction -> explanation -> human-reviewed support -> reminder -> closure.
4. **P1: remaining accepted scope** using existing implementations where possible: attendance, account/profile Excel, advisor AI, alerts and source sync. Keep grades/attendance outside the frozen model, and keep source completeness explicit.
5. **P1: schedule approved runtime jobs and measure performance** against documented criteria. Do not register tasks against an unintended DB or claim unscheduled reminders are automatic.
6. **P0 before presentation: final release package and rehearsal**: exact reproducible revision/source bundle, startup guide and demo accounts, real screenshots, traceable story evidence and accurate limitations. Present only functions observed in the release candidate.

## Presentation truthfulness and unresolved scope

The frozen model's actual inputs/validation population, rule-based attention flags, synthetic source integration and external provider setup are distinct. Existing backlog US-22/23 and PB-06/09 make broader claims; code and slides must not imply those claims are fulfilled merely because a probability or a fixture exists. Real institutional accuracy, operational probability bands, live regulated LMS access and improved student outcomes are not established. These require explicit scope reconciliation or additional approved validation; they are not cosmetic wording changes.

No clean-demo/Neon schema changes, original CSV regeneration, model retraining, publishing or teammate messages were performed during this readiness audit.
