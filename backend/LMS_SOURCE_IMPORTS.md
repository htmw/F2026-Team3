# LMS activity and source coverage imports

December 10, 2026. Sprint 3 synthetic LMS ingestion. Uses existing sidecar tables and admin authorization; no schema migrations or model changes.

## Admin workflow

Open Admin > Integrations > the connected CSV import card. Choose **LMS activity** or **Source coverage**. CSV and `.xlsx` use the existing upload limits, sheet selection and row-level validation. Format Boolean fields as Text in Excel. No import takes place until Upload is selected.

Activity header:

```text
enrollment_id,source_event_id,occurred_at,known_at,count,event_type
```

- Enrollment must already have a matching dated course-offering link.
- Event IDs are globally unique, 1?100 characters. Exact repeated records return `unchanged`; conflicting contents are skipped without overwriting the event. Do not mint a new ID merely to re-upload the same event. Cumulative exports that revise an existing event count are not accepted as new events; doing so would double-count activity. A controlled activity-correction workflow remains separate work.
- `occurred_at` and `known_at` require timezone-aware ISO 8601 timestamps. Known time cannot precede event time or offering/enrollment availability. Activity cannot precede course start/registration.
- `count` is an explicit nonnegative integer. Blank does not mean zero. An explicit zero is retained.
- The only accepted `event_type` is **synthetic_resource_interaction**, matching the frozen feature extractor. Logins, attendance and page views are not silently mapped to OULAD clicks. This is not a live Brightspace connector.

Coverage header:

```text
enrollment_id,source,starts_at,through_at,known_at,complete,evidence_reference
```

- `source` is `activity`, `submissions` or `schedule`.
- All timestamps require a timezone; they normalize to UTC. The interval must satisfy `starts_at <= through_at <= known_at` and an available offering/enrollment.
- `complete` must be text `true` or `false`, never blank. A complete declaration means the authorized source was checked for unresolved gaps and rejected records, not merely that a file was uploaded.
- A nonblank source reference of at most 200 characters is required. Use a synthetic manifest/reference ID; do not include credentials or private student information. References are recorded with the admin's coverage-confirmation audit event.
- The admin must explicitly check the coverage confirmation in the form. Changing file, type or worksheet clears it. The API independently requires `confirmed=true` and rejects omission with HTTP 400.
- Coverage versions are keyed by enrollment, source and known time. Identical repeats stay unchanged; conflicting versions are skipped. Corrections append a strictly later known time, including declarations of incomplete coverage. Existing coverage history is never rewritten.

Activity and submission uploads do **not** create or upgrade coverage. Coverage may be confirmed for a period with no events only if the source is independently verified complete for that period. That is the distinction between observed zero activity and an unknown/missing feed.

## API and persistence

- `POST /api/v1/admin/imports/activity?format=csv`
- `POST /api/v1/admin/imports/coverage?format=csv&confirmed=true`

Both accept raw UTF-8 CSV; use `format=xlsx` with raw workbook bytes and optional exact `sheet` name for Excel. The OpenAPI route is `/imports/{source_kind}` with the two literal choices above. The existing static submission route remains registered before it. Responses contain `created`, `unchanged`, `skipped` (line/reason), and `message`.

Existing integration connection and admin authentication are required. Missing sidecar storage returns HTTP 409; import routes never create tables. Each row uses a savepoint. Existing enrollment links are locked while checking records; database uniqueness conflicts are reported as row conflicts instead of exposing database internals. Exact duplicates are idempotent. Structural file errors reject the entire file before writes; semantic row errors skip invalid rows.

The existing audit and integration activity record counts/results. Coverage additionally records explicit confirmation and references. Existing integration JSON marks the latest upload kind, so Sync cannot silently replay an older course/grade file after a sidecar upload. Re-upload sidecar files to reconcile unchanged records. There is no new `import_jobs` enum or stored raw sidecar upload.

## From imports to prediction

1. Provision valid enrollments, dated offering links, enrollment history and assessment definitions using the existing reviewed data setup.
2. Import versioned submissions and activity with truthful source availability timestamps.
3. Resolve import errors and verify complete source periods independently. Import explicit coverage declarations only after this check.
4. The unchanged prediction extractor selects only events, submissions, schedule versions and coverage known at the cutoff. The latest applicable coverage must be complete, start no later than course start and extend through the cutoff, for all three sources.
5. The unchanged frozen model receives the 16 computed features; its existing API response includes explanatory factors. Neither importer retrains or hardcodes probabilities.

The current extractor uses UTC end-of-day cutoffs (`23:59:59.999999Z`). A declaration made available after a cutoff cannot prove coverage was known at that earlier cutoff. Do not backdate known time to force a score. A short, incomplete or not-yet-known feed still yields unavailable features rather than fabricated zeros.

The software validates internal consistency and admin attestation, not the independent truth of a source's completeness. An evidence reference is an audit pointer, not cryptographic proof. The schema does not currently retain independent ingestion timestamps or signed source manifests: adding previously missing, backdated records may revise a recomputed historical view. Production ingestion provenance and controlled correction of erroneous immutable activity events remain separate work. Synthetic inference success does not validate institutional prediction accuracy or intervention effectiveness.

## Acceptance evidence

Focused imports: **78 passed**, `ml/outputs/sprint3-postgres/20261210173322/backend-regression.log` (fresh disposable local PostgreSQL database).

Checks cover duplicate/conflicting events; invalid identifiers/counts/timestamps/semantics; explicit attestation and audited references; immutable coverage corrections; day 7/14/28 extraction; future-event exclusion; verified zero activity versus missing feeds; CSV/Excel row reporting; authorization; missing storage; stale Sync prevention; and actual frozen inference with retraining blocked. The returned inference response includes explanation factors.

Frontend: **13 passed**, including activity/coverage routing and resetting confirmation after file changes. Production build passed with the existing bundle-size warning. Full backend: **532 passed, 11 skipped, 17 subtests passed**, exit 0, 289.62 seconds. Evidence: `ml/outputs/sprint3-postgres/20261210173506/backend-regression.log` and `backend-regression.xml`. Skipped opt-in risk database checks are not counted as passes. The restarted local backend exposes the source import route; unauthenticated activity and coverage POSTs both returned 401. No live demo import was performed.

```powershell
.\.venv\Scripts\python.exe tools/run_sprint3_regression.py backend/tests/test_integrations.py backend/tests/test_submission_imports.py backend/tests/test_source_imports.py
.\.venv\Scripts\python.exe tools/run_sprint3_regression.py
npm.cmd test --prefix frontend
npm.cmd run build --prefix frontend
```

All import writes in this checkpoint are confined to newly created guarded test databases. No imports into the clean demo or Neon, no original CSV changes, no database schema changes and no commit/push.


Files in this increment: `services/source_imports.py`, `tests/test_source_imports.py`, `routers/admin_integrations.py`, `schemas/integrations.py`, `services/imports.py`, `frontend/src/components/admin/CsvImportForm.jsx`, `frontend/tests/excel-import.test.js`, `LMS_SOURCE_IMPORTS.md`, `IMPORT_ACCEPTANCE.md` and `SPRINT3_PROGRESS.md`.
