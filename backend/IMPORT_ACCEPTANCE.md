# Sprint 3 import acceptance review

Reviewed December 10, 2026 on `feature/sprint3-risk-integration`. No commit or push.

## Backlog scope and current implementation

Source: `Doumentation/Sprint Planning/Product Backlog.xlsx`, sheet1, A3:D3 (PB-02).
PB-02 requires CSV or Excel import of student profiles, grades, attendance, course enrollment, assignment submissions and LMS engagement, with missing/duplicate handling and status/error reports.

| Requirement | Current path | Finding |
| --- | --- | --- |
| User/profile provisioning | `/api/v1/admin/users/import`, `services/admin_users.py` | Separate CSV account provisioning; this is not a complete academic-history import. Existing account-import regression remains applicable. |
| Courses | `/api/v1/admin/imports?type=courses` | CSV upsert by normalized course code; validates name, credits and type. |
| Enrollments | Same route, `type=enrollments` | CSV upsert by student/course/term; validates known references and canonical `in_progress` status. |
| Final/component grades | Same route, `type=grades` | Two CSV headers supported. Components update by enrollment and case-insensitive label. Final grades affect the existing academic calculations. |
| Attendance | No attendance option in the general admin importer | Open backlog item; no attendance policy or substitute engagement value introduced. |
| Assessment submissions | Dedicated admin submission route and CSV/Excel option | Append-only imports into existing linked risk assessments; timestamps, scores and identifiers validated. Existing definitions required; coverage is never inferred from an upload. See `SUBMISSION_IMPORTS.md`. |
| LMS activity | Dedicated admin CSV/Excel activity import | Immutable events with explicit synthetic semantics, timestamp validation and duplicate handling. Not a live Brightspace connector. Source coverage uses a separate attested import. See `LMS_SOURCE_IMPORTS.md`. |
| Excel | General admin form accepts `.csv` and `.xlsx` for courses, enrollments and grades | Native XLSX adapter reuses existing CSV academic validation and update rules. Profile/account Excel import is still outside this change. |
| Status/error reporting | General importer returns created/updated counts and skipped lines; UI shows first five errors | Basic partial-import reporting exists; downloadable full error reports and pre-import preview are not present. |

PB-02 is **partially implemented**, not complete.

## Fix and acceptance checks

Malformed quoted CSV previously used permissive parsing. The parser now uses strict quoting and returns the existing HTTP 400 BAD_REQUEST envelope with a line indication. The whole file is parsed before writes, so a later malformed quoted row cannot leave earlier rows imported. Semantic row errors continue to skip only invalid rows and report their line numbers; valid rows remain importable.

Focused API tests exercise:

- Existing admin-only authentication/authorization and integration enablement.
- Valid course, enrollment, component and final-grade imports, GPA propagation, audit and sync behavior.
- Repeat enrollment rows and component re-imports update records without duplication.
- Unknown student, unknown term and obsolete `inprogress` status produce line-specific skips.
- Invalid UTF-8 and files over 1 MB return useful HTTP 400 errors.
- Broken quotes reject the file without partial writes.
- UTF-8 BOM, blank lines, quoted commas and multiline descriptions remain supported; NaN and extra-column rows are skipped with correct physical line numbers.

Focused result: **19 passed**, including five new acceptance tests, on a newly created disposable local PostgreSQL database. Evidence: `ml/outputs/sprint3-postgres/20261210165745/backend-regression.log` (ignored output).

Final full-suite result: **473 passed, 11 skipped, 17 subtests passed** in 156.47 seconds, exit 0. Evidence: `ml/outputs/sprint3-postgres/20261210165832/backend-regression.log` and `backend-regression.xml`. The 11 skips are opt-in risk database tests; their skip status is not a pass. The frozen-artifact smoke opt-in was enabled by the runner.

Reproduce from the checkout root (creates a new disposable local database each time):

```powershell
.\.venv\Scripts\python.exe tools/run_sprint3_regression.py backend/tests/test_integrations.py
.\.venv\Scripts\python.exe tools/run_sprint3_regression.py
```

The runner requires the existing local PostgreSQL cluster and verified artifact source paths documented in its implementation. It never chooses the clean demo database.

## Isolation and remaining implementation order

The guarded runner verifies the original loopback PostgreSQL cluster, creates a new `_test` database and uses blank external-provider keys. The clean demo, original academic CSV files, frozen model artifacts and Neon are not import targets. No shared database migrations were performed. The helper now accepts optional pytest targets while retaining its fresh-database guards.

Recommended next increments:

1. Completed for courses/enrollments/grades: bounded XLSX adapter, explicit worksheet selection, typed-cell validation, formula rejection and row/file limits. Account/profile Excel support remains open.
2. Define and implement submission/activity import templates against the existing risk sidecar contracts, including stable external IDs, offering/enrollment links, event/availability timestamps and explicit source-coverage metadata. A missing feed must remain missing, not become zero engagement.
3. Specify attendance representation and aggregation with the team; do not infer attendance from LMS clicks.
4. Add preview plus full error export, then verify imported academic/source data through the student/advisor views and actual frozen inference pipeline in a disposable database.

Do not claim that the current grade CSV import alone refreshes risk features. Academic grades and the timestamped risk sidecar have different contracts. Do not infer predictive accuracy from synthetic import success.


## Excel import implementation ? December 10

Courses, enrollments and both grade templates now accept `.xlsx` files through the same admin form. `.xls`, `.xlsm`, formulas and Excel errors are not supported. Cells must contain text or finite numbers; use textual term names rather than Excel date cells. Zero scores remain zero, while blank scores remain missing.

The first row must contain the exact existing template headers. Use one worksheet, or enter an exact worksheet name when the workbook has multiple sheets. Limits: 1 MB uploaded bytes, 10 MB total ZIP member sizes, 200 ZIP members, the existing data-row limit and 50 worksheet columns. Formatted rows/columns count toward worksheet dimension limits. Workbook parsing does not evaluate formulas, preserve macros or resolve external links. Dependencies are pinned in `backend/requirements.txt`: openpyxl 3.1.5, et-xmlfile 2.0.0 and defusedxml 0.7.1.

The adapter converts only the selected worksheet into canonical CSV, then uses the existing course/enrollment/grade validators and transaction behavior. Structural workbook and cell-type errors reject the entire file before database writes. Valid cells with invalid academic values continue to yield row-level skips. Initial Excel error reports use original worksheet row numbers even when cells contain multiline text. Stored import jobs retain canonical CSV for the existing Sync operation; subsequent Sync error lines refer to that canonical CSV, not the original worksheet.

API: `POST /api/v1/admin/imports?type=courses&format=xlsx&sheet=Data` with raw workbook bytes and the XLSX media type. `type` also accepts `enrollments` or `grades`; `format` defaults to `csv` for existing clients. Worksheet selection is not valid for CSV requests. The existing admin authorization, response schema, audit and integration enablement remain in place.

From the checkout root:

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe tools/run_sprint3_regression.py backend/tests/test_integrations.py
npm.cmd test --prefix frontend
npm.cmd run build --prefix frontend
```

Focused API suite: **28 passed**, evidence `ml/outputs/sprint3-postgres/20261210170742/backend-regression.log`. Frontend suite: **13 passed**. Production build succeeded with the existing bundle-size warning. Full backend regression: **482 passed, 11 skipped, 17 subtests passed**, exit 0, 170.62 seconds. Evidence: `ml/outputs/sprint3-postgres/20261210170850/backend-regression.log` and `backend-regression.xml`. The skipped opt-in risk database tests remain explicitly unexecuted. The existing Vite HMR port warning also appeared during the passing frontend run. The restarted local backend exposes `format=csv|xlsx` and `sheet` in OpenAPI; an unauthenticated Excel upload returned 401. No upload was performed against the clean demo database.

Files in this Excel increment: `backend/services/excel_imports.py`, `backend/services/imports.py`, `backend/routers/admin_integrations.py`, `backend/requirements.txt`, `backend/tests/test_integrations.py`, `frontend/src/components/admin/CsvImportForm.jsx`, `frontend/tests/excel-import.test.js`, this report and `SPRINT3_PROGRESS.md`. No database schema, original dataset or frozen model changes.


Submission ingestion is now implemented separately from final/component grades. See `SUBMISSION_IMPORTS.md` for its contract, acceptance results and remaining source coverage requirements. LMS activity and attendance imports remain open; assessment schedule/coverage administration is also needed for data not already provisioned with those records.


Activity ingestion and explicit source-coverage imports are implemented in `LMS_SOURCE_IMPORTS.md`; no upload alone creates complete coverage. Attendance, account/profile Excel support, assessment schedule administration and full error export/preview remain separate PB-02 work.


Assessment schedule administration is now implemented for existing offerings via `ASSESSMENT_SCHEDULE_IMPORTS.md`. It returns IDs for submission imports, versions deadlines/maxima without rewriting history and leaves coverage explicit. Attendance, account/profile Excel support, offering/history administration and full preview/error exports remain open.
