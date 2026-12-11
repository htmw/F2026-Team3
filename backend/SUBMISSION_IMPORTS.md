# Assessment submission imports

December 10, 2026. Additive Sprint 3 ingestion for the existing synthetic risk sidecar. No schema migration or automatic table creation.

## Admin workflow

In Admin > Integrations > the connected CSV import card, choose **Assessment submissions** and upload CSV or `.xlsx`. The existing Excel worksheet selection and upload limits apply. The first row must be:

```text
enrollment_id,assessment_id,version,submitted_at,known_at,grade_available_at,score,status,is_banked
```

Use existing identifiers from `enrollments`, `risk_enrollment_offerings` and `risk_assessments`. An assessment and enrollment must belong to the same dated offering, including matching course and term. Existing assessment versions supply deadlines and maximum scores. This importer does not invent assessment schedules, enrollments or missing records.

- `version`: positive integer, starting at 1, increasing without gaps for each enrollment/assessment pair.
- `submitted_at`: actual submission time, with an explicit timezone.
- `known_at`: when this source version became available, with an explicit timezone. It must not precede submission or offering/enrollment availability. It is source availability, not a fabricated grading delay or the upload time.
- `grade_available_at`: release time of a scored version. For `graded` records it is required and must fall between submission and version availability.
- `score`: blank for `submitted`; a finite number from zero through the maximum known at version availability for `graded`. Zero is a valid score, distinct from a blank.
- `status`: `submitted` or `graded`. Missed work is derived only from known deadlines and complete submission coverage; it is not a submission with an invented timestamp.
- `is_banked`: explicitly text `true` or `false` (format this Excel column as Text; native Excel Boolean cells are rejected by the shared adapter). Banked records remain excluded from the frozen submission feature calculation, as before. Nonbanked submission times cannot precede registration/course start.

Example lifecycle: version 1 records an ungraded submission with blank score/release fields; version 2 records the later released score with a later `known_at`. All timestamps normalize to UTC. Later versions may not move `submitted_at` backward and must have a strictly later `known_at`.

An identical existing version returns `unchanged`; changed contents for an existing version are skipped with an explanation. Corrections append new versions so earlier snapshots remain reproducible. Unknown references, cross-offering records and invalid values are skipped by line, while valid rows are saved. Structural CSV/Excel errors reject the entire file before writes. Excel responses retain worksheet row numbers.

## API and persistence

`POST /api/v1/admin/imports/submissions?format=csv` accepts raw UTF-8 CSV. Use `format=xlsx` with raw Excel bytes and optional exact `sheet` name. Existing admin authentication is required. Result fields are `created`, `unchanged`, `skipped` (line/reason), and `message`. The integration must be connected. Missing risk tables return HTTP 409 without creating tables.

This separate route preserves the existing `import_jobs.type` PostgreSQL enum, which only permits courses, enrollments and grades. Submission file contents are not stored as a new import-job type. Existing audit and integration activity record counts and results. The existing integration JSON metadata tracks the latest import kind: Sync rejects replay after a submission upload rather than silently replaying an older academic file. Re-upload the submission file for an idempotency check or append new version rows. A subsequent ordinary academic import restores its existing Sync behavior.

The importer uses the main application's existing database session and transaction. It does not call the standalone demo bootstrap, the generator or a separate database URL. No academic enrollment grades/statuses, assessment definitions, coverage rows or trained artifacts are changed. The existing prediction routes remain unchanged.

## Coverage and scientific limits

Importing some submissions does **not** prove the feed is complete. No coverage is created or upgraded by this importer. Scoring still requires independently supplied complete schedule, submissions and activity coverage as of the selected cutoff, plus offering/enrollment history. A missing source remains missing. New activity or schedule ingestion/coverage administration is separate work.

Source timestamp truthfulness and completeness must come from an authorized source process; the software validates internal consistency, not historical authenticity. Current end-to-end tests use synthetic records and do not establish institutional predictive accuracy. Scores remain descriptive evidence, excluded from the existing frozen model's 16 input features.

## Verification

The guarded runner creates a new disposable local PostgreSQL database and provisions only verified existing frozen artifacts. It does not target the clean demo or Neon.

```powershell
.\.venv\Scripts\python.exe tools/run_sprint3_regression.py backend/tests/test_integrations.py backend/tests/test_submission_imports.py
.\.venv\Scripts\python.exe tools/run_sprint3_regression.py
npm.cmd test --prefix frontend
npm.cmd run build --prefix frontend
```

Focused acceptance: **49 passed**, including CSV/Excel, authorization, missing storage, invalid timestamps/status/IDs, wrong offering, duplicate/conflicting versions, released zero score, immutable history, no automatic coverage, day 7/14/28 extraction and actual frozen inference with `Pipeline.fit` blocked. Evidence: `ml/outputs/sprint3-postgres/20261210172313/backend-regression.log` (before the final persistence-only change to use existing integration JSON instead of audit timestamps for the Sync guard; the full run below validates the final code).

Frontend: **13 passed**, including the dedicated submission URL and coverage warning. Full backend: **503 passed, 11 skipped, 17 subtests passed**, exit 0, 184.95 seconds. Evidence: `ml/outputs/sprint3-postgres/20261210172351/backend-regression.log` and `backend-regression.xml`. This run includes the final integration-metadata Sync guard and real frozen inference. The 11 opt-in risk database skips remain unexecuted rather than counted as passes. Production build succeeded with the existing bundle-size warning; frontend tests also reported the existing HMR port warning. The local backend was restarted; live OpenAPI contains the submission route and an unauthenticated POST returned 401. No clean-demo upload was performed.


Files in this increment: `services/submission_imports.py`, `tests/test_submission_imports.py`, `services/imports.py`, `routers/admin_integrations.py`, `schemas/integrations.py`, `frontend/src/components/admin/CsvImportForm.jsx`, `frontend/tests/excel-import.test.js`, `SUBMISSION_IMPORTS.md`, `IMPORT_ACCEPTANCE.md` and `SPRINT3_PROGRESS.md`. No database/model declarations or trained artifacts were changed. No commit or push.
