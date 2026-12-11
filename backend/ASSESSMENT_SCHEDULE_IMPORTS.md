# Assessment schedule imports

December 10, 2026. Additive Sprint 3 support for existing dated course offerings. No table/enum migrations, automatic coverage, model changes or original dataset edits.

## Admin workflow and template

Admin > Integrations > Academic data import > **Assessment schedules**. Import CSV or `.xlsx` using the existing 1 MB upload limit, Excel bounds and explicit sheet selection.

```text
offering_id,assessment_id,label,kind,version,due_at,max_score,known_at
```

Use an existing `risk_course_offerings.id`. Leave `assessment_id` blank when creating an assessment: the database allocates the ID and the result returns its mapping for submission files. Blank IDs also reconcile an exact existing label within the offering, so re-uploading the same creation row does not create another assessment. Multiple matching labels require an explicit existing ID. Supplied IDs must already belong to that offering.

`label` is 1?100 characters. `kind` is exactly `TMA`, `CMA` or `Exam`, using the agreed synthetic semantics; arbitrary quizzes or institutional classifications are not automatically equivalent to OULAD assessment types. Existing labels and types cannot be changed by a schedule version because those identity fields are not historically versioned. Exams remain excluded from frozen coursework features.

`version` starts at 1 and increases without gaps for each assessment. `due_at` and `known_at` require timezone-aware ISO 8601 timestamps and normalize to UTC. `known_at` cannot precede offering availability; a revision needs a strictly later known time. A deadline may already have passed when its source version becomes available: the system must use the actual availability time rather than inventing advance knowledge. No new institutional deadline or grading policy is introduced.

`max_score` must be positive and finite. A revision cannot set it below a latest submission score already known at the revision's availability; reconcile submission versions first. Zero student scores remain valid. Scores remain descriptive and are not frozen model features.

Identical schedule versions return `unchanged`. Conflicting contents for an existing version are skipped; append a later version to revise a deadline or maximum. Schedule imports do not create enrollments or dated offerings and never mark schedule coverage complete. Explicit source coverage remains a separate, attested workflow.

## API and results

`POST /api/v1/admin/imports/schedules?format=csv` with raw UTF-8 CSV. For Excel use `format=xlsx`, raw workbook bytes and optional exact `sheet` name. Existing admin authorization and connected file-import integration are required. Missing sidecar storage yields HTTP 409, without creating tables.

Response fields: `created`, `unchanged`, `skipped` (line/reason), `message`, and `assessments`. Each accepted row mapping includes `line`, `assessmentId`, `offeringId`, `label` and `version`. The form exposes those mappings under **Assessment IDs for submission files**. Excel mappings preserve worksheet row numbers. Validation errors skip the affected row; structural file errors reject the file before writes. Offering locks serialize importer checks, and row savepoints prevent a rejected row from leaving a new identity behind.

The importer uses existing audit/integration records and the existing JSON latest-import marker; it does not extend the `import_jobs` enum or retain raw source files. Sync cannot replay an older academic import after schedule uploads. Re-upload schedules to reconcile identities or append corrections.

## Acceptance results

Focused imports: **100 passed**, including 22 new schedule cases, evidence `ml/outputs/sprint3-postgres/20261210193026/backend-regression.log`.

Full backend: **554 passed, 11 skipped, 17 subtests passed**, exit 0, 194.11 seconds. Evidence `ml/outputs/sprint3-postgres/20261210193159/backend-regression.log` and `backend-regression.xml`. The skipped opt-in risk DB tests are not counted as passes. Subsequent changes were limited to import-card wording, header spacing, punctuation and singular/plural result text.

Frontend: **13 passed** after the header-wrap correction. Final production build passed after the wording/layout corrections (existing bundle-size warning). Existing bundle/HMR warnings do not represent failed gates.

Tests cover IDs and duplicate creation rows, immutable identities and versions, invalid fields/references, unknown storage, CSV/Excel row mapping, score consistency, authorization, stale Sync prevention, unchanged earlier-cutoff features after a later deadline revision, exam exclusion, and the full schedule-ID -> submission -> activity -> explicit coverage -> actual frozen inference path with explanation factors and retraining blocked. Synthetic success does not establish institutional predictive accuracy.

## Browser review isolation

The clean demo's file integration was disconnected. It was left disconnected and no files were uploaded there. Instead, a separate backend on `127.0.0.1:8012` and frontend on `localhost:5174` use only the completed disposable database `acadmate_sprint3_regression_20261210193026_test` and a separate session cookie. External AI provider keys are blank in this review process.

Chrome review verified the enabled schedule template, file selection, successful synthetic CSV upload, returned assessment **76** / offering **1** / version **1**, and repeat upload reporting zero new versions and one unchanged record. The column header initially overflowed and was corrected to wrap with comma spacing. The returned-ID separator was corrected to plain punctuation. The ignored sample is `ml/outputs/schedule-visual-review.csv`; it is not part of the original dataset or a release fixture. Browser review tested schedule upload/re-upload. It then opened the separate, automatically imported acceptance case (test student 135, enrollment 377, assessment 25) as synthetic advisor Sarah Smith at the September 29, 2026 cutoff. The browser displayed the completed CS 600 course review, overdue-coursework explanation, next-step control and discussion suggestions without an API error. This case is distinct from the browser-created assessment 76. The test student was assigned to advisor 201 only inside this disposable DB for that visual check. Submission/activity/coverage import operations for this case were performed by the acceptance tests; they were not manually re-uploaded in Chrome.

The normal clean demo remains on `localhost:5173` / `127.0.0.1:8011`. No Neon changes, shared schema changes, frozen-artifact changes, commit or push.

## Reproduce automated checks

```powershell
.\.venv\Scripts\python.exe tools/run_sprint3_regression.py backend/tests/test_integrations.py backend/tests/test_schedule_imports.py backend/tests/test_submission_imports.py backend/tests/test_source_imports.py
.\.venv\Scripts\python.exe tools/run_sprint3_regression.py
npm.cmd test --prefix frontend
npm.cmd run build --prefix frontend
```

Remaining import work includes attendance, account/profile Excel support, offering/history administration, full error exports/preview, ingestion provenance and controlled corrections for immutable source records. The full import backlog is not complete.


Implementation files: `services/schedule_imports.py`, `tests/test_schedule_imports.py`, `routers/admin_integrations.py`, `schemas/integrations.py`, `services/imports.py`, `services/integrations.py`, `frontend/src/components/admin/CsvImportForm.jsx`, `frontend/tests/excel-import.test.js`, this guide, `IMPORT_ACCEPTANCE.md` and `SPRINT3_PROGRESS.md`.
