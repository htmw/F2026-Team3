# Fresh synthetic dataset installation recovery

Chintu's PR #20 accurately records a failed fresh installation on baseline 554883a. The complete preserved local demo previously passed, but that was not proof that the repository CSVs could initialize an empty database.

Recovery compares two independently preserved copies in AcadMate-Team and Projects/AcadMate. Missing users 1/2 and student 101's advisor assignment were restored. A partial program remapping was reversed to the original program 1: 99 student program references, the single program row and the original three requirement rows. No academic records were regenerated. Course, enrollment and advisor CSV records are unchanged. Repository CRLF formatting is retained; record values match the originals even where whole-file newline hashes differ.

The loader now imports only the eight academic CSV tables plus deterministic risk sidecar tables; unrelated application tables start empty. Absent added fields retain declared defaults. User first/last display fields are derived from the existing name without changing stored CSV values or password hashes. Canonical eligible_course_ids maps to the current ORM's eligible_courses_ids column. Required course counts are derived only when eligible courses have uniform positive integer credits and required credits divide exactly; ambiguous weights are refused. This is a compatibility mapping of existing credits, not a new institutional policy.

Validation on a NEW empty local database: 105 users, 100 students, four advisors, one program, 30 courses, 800 enrollments, 100 assignments and three requirement groups. All advisors have 25 students. Foreign keys, enrollment statuses, required-course calculations and default values pass. Actual frozen inference at UTC course day 28 returns a scored result with three SHAP factors. A nonempty reload is refused. Evidence: ml/outputs/fresh-dataset-install/20261211135932/report.json (ignored).

Run portable CSV regression tests via the normal backend pytest setup: backend/tests/test_synthetic_dataset_integrity.py. The local PostgreSQL rehearsal helper tools/check_fresh_dataset_install.py uses the documented fixed Windows cluster and creates a new *_test database per run; it is not a production deployment command. Failed rehearsal databases remain isolated and were not reused or deleted.

For Chintu: install the verified artifact release using backend/ML_ARTIFACT_SETUP.md, update to this fix, and configure an EMPTY disposable localhost database whose name begins acadmate_risk_demo. Use risk_mvp.generate.load with the deterministic generated sidecar as described by its CLI; do not run the Windows-only bootstrap.py on macOS. Never point this loader at Neon or an existing application database. The frozen-artifact smoke check requires no database. Do not hand-edit FINAL_EXPERIMENT_V1.json, CSV identifiers or artifact hashes to make installation pass.

This check verifies the academic/risk loader, not a full ready-to-sign-in portal seed. Terms, office hours and other application configuration remain empty unless separately provisioned. SMTP/OAuth and Chintu's local UI observations are not established by these checks. His original report should be retained as historical evidence and linked to this resolution rather than rewritten as a test he personally reran.

Targeted backend regression: 10 passed, 11 opt-in skips, exit 0; evidence ml/outputs/sprint3-postgres/20261211140029/. Fresh-database real inference is independently exercised by the new loader check. CSV attributes preserve existing CRLF bytes across checkouts and treat carriage returns as line endings while retaining other whitespace checks.


Separate opt-in risk checks also passed: 13 database/generator tests plus five schema-compatibility tests, with frozen artifacts and canonical source records preserved. Evidence: ml/outputs/risk-release-checks/20261211140112/.

### macOS example: a new disposable risk-only database

Run from the repository root after installing the pinned requirements and artifact bundle. Replace LOCAL_USER with your local PostgreSQL role and adjust the local port. Choose a database name that does not already exist. Never use a shared database URL.

```bash
createdb -h 127.0.0.1 -p 5432 -U LOCAL_USER acadmate_risk_demo_fresh_test
export PYTHONPATH="$PWD/backend:$PWD/ml/src"
export ACADMATE_RISK_DATABASE_URL="postgresql+psycopg://LOCAL_USER@127.0.0.1:5432/acadmate_risk_demo_fresh_test"
.venv/bin/python -m risk_mvp.generate --output ml/outputs/fresh-load/bundle.json --load-local
.venv/bin/python tools/provision_ml_artifacts.py verify --smoke
```

The output bundle path must also be new; the command refuses overwriting an existing bundle. This constructs deterministic LMS sidecar fixtures for the original academic CSVs; it does not regenerate any academic CSV record. CSV placeholder password hashes are preserved, so this is not an authentication-ready application seed. Use the separately reviewed full demo provisioning for portal sign-in.
