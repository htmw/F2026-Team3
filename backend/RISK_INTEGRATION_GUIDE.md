# Academic risk integration - current architecture

Updated December 10, 2026. This document describes the Sprint 3 worktree; older Sprint 2 setup notes describe historical experiments.

## Application database and permissions

The main FastAPI application registers `risk_mvp.router`. Its HTTP routes use `database.SessionLocal`, backed by the same configured `DATABASE_URL` as the student/advisor application. They do not select a second database through `ACADMATE_RISK_DATABASE_URL`.

Risk reads open a separate **read-only REPEATABLE READ transaction** on that application database. Assigned-advisor authorization and feature extraction share that snapshot. Students, administrators acting as administrators, foreign advisors, expired sessions and inactive accounts do not gain access to the advisor risk routes. Existing academic APIs remain registered.

The `risk_*` sidecar tables must already exist in the target application database through a reviewed deployment process. Importing or starting FastAPI and requesting predictions do not create them. The additive schema proposal is `migrations/proposed/001_risk_mvp.sql`; support outcome/reminder additions are in `002_support_followup.sql`. Review target compatibility and backup/restore before applying either. Nothing in this guide authorizes changes to Neon.

`risk_mvp/database.py` and `ACADMATE_RISK_DATABASE_URL` remain for standalone, explicitly named loopback test/demo utilities and opt-in tests. They are **not** the HTTP router's application database selector. Do not use the historical bootstrap as an application upgrade or fresh-install migration.

## Runtime and artifacts

Install `backend/requirements-research-demo.txt` from a suitable Python environment; it includes backend and ML requirements. Follow `ML_ARTIFACT_SETUP.md` and `tools/provision_ml_artifacts.py` for the exact verified frozen logistic-regression and sigmoid artifacts. No trained binaries belong in Git. Verify the bundle/source/artifact hashes before any deserialization; never change expected hashes merely to make loading succeed.

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-research-demo.txt
.\.venv\Scripts\python.exe tools/provision_ml_artifacts.py verify --smoke
$env:PYTHONPATH = "$PWD/backend;$PWD/ml/src"
.\.venv\Scripts\python.exe -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8011
```

Keep `DATABASE_URL`, Gemini credentials and other secrets only in the ignored backend `.env`. Enable the database demonstration with `ACADMATE_RISK_MVP_ENABLED=true` only in an intended environment. `ACADMATE_RESEARCH_DEMO_ENABLED=true` separately enables the preserved fixed-fixture regression endpoint. Do not expose a deployment merely by changing local feature flags.

## Data and prediction contract

The database flow is enrollment -> dated offering/history -> versioned assessment schedule/submissions and timestamped activity -> explicit source coverage -> as-of features -> unchanged frozen model/calibration -> API explanation -> advisor review. Later source availability is excluded from earlier cutoffs. Missing coverage is not replaced with zero. Grades are descriptive evidence and not features of the frozen 16-feature model; attendance is not a frozen input.

Admin CSV/Excel ingestion is documented in `IMPORT_ACCEPTANCE.md`, `SUBMISSION_IMPORTS.md`, `LMS_SOURCE_IMPORTS.md` and `ASSESSMENT_SCHEDULE_IMPORTS.md`. Upload success alone does not establish complete coverage. Synthetic workflow checks do not establish institutional predictive accuracy. No retraining occurs during imports or prediction requests.

## Release checks

`tools/run_sprint3_regression.py` creates a new guarded application test database. `tools/run_risk_release_checks.py` creates a different guarded clone of the existing local canonical demonstration, verifies source fingerprints, advances only clone sequences when imported explicit IDs have left them behind, and runs opt-in risk database suites. It does not reuse or modify the clean demo's academic records. This local helper is machine-specific; it is not a deployment/bootstrap installer.

See `FINAL_READINESS.md` for current pass evidence and remaining release gates. A passing local suite or successful artifact smoke does not alone establish complete deployment, updated teammate-branch compatibility, external delivery or user acceptance.
