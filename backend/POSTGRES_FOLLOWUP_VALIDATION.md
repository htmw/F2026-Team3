# Sprint 3 local PostgreSQL verification

Verified November 18, 2026 on `feature/sprint3-risk-integration`. This supersedes earlier PostgreSQL-pending statements only for the checks below. No commit, push or merge was performed.

## Database isolation

- Source: existing loopback-only synthetic demo `acadmate_risk_team_review_sprint2` on port 55439. Source access was read-only; its eight academic-table fingerprints were checked before and after the clone verification.
- Migrated copy: `acadmate_sprint3_followup_20261118183805_test`.
- Full-suite database: a separately created `acadmate_sprint3_regression_20261118183919_test`. Pytest's reset/seed fixture was permitted to rebuild only this newly created test database.
- Every helper validates the loopback connection, exact local cluster directory and restricted target name. No Neon connection or change to either working demo occurred. The temporary test databases and ignored evidence remain available for review; they were not deleted.

Population retained: 105 users, 100 students, four advisors, one program, 30 courses, 800 enrollments, 100 advisor assignments and three requirement groups.

## Migration results

Passed: applying the additive SQL, rolling it back transactionally, applying it again and safely repeating it. The five new nullable fields exist in the copy; the historical completed support record keeps its title, description, ownership and status, with no fabricated outcome, closure time or reminder timestamp.

All eight academic-table fingerprints matched after the migration. Real HTTP sign-ins subsequently changed only the expected users.last_login_at field; academic data and all other user fields were still required to match. The verifier initially treated that expected login timestamp as an unexpected mutation; its comparison was corrected to distinguish authentication activity from academic changes. It did not weaken academic or source-database preservation checks.

## Real advisor/student workflow

Passed with actual session-cookie login and current FastAPI routes:

1. Assigned advisor creates a dated support action.
2. Student signs in and sees only the shared support fields.
3. Advisor advances the action to In progress.
4. Completion without an outcome is refused.
5. Advisor records an outcome and completes the action.
6. Student signs in again and sees the saved outcome and Completed status.

No authentication dependency or database source was substituted for this workflow. This is HTTP integration evidence, not a browser visual inspection.

## Reminders, concurrency and rollback

- Separate PostgreSQL transactions: first support reminder run delivered notices; second delivered none.
- A held row lock caused a second worker to skip that action.
- Two simultaneous workers returned counts [0, 1], with exactly one notice for each recipient.
- An injected failure after the first real internal notice rolled back that notice and left the delivery marker unset. Retry then delivered one notice per recipient.
- PostgreSQL rejected an attempted write in a read-only transaction (SQLSTATE 25006).
- The actual `backend/scripts/send_reminders.py` command ran twice in the migrated copy. First run: one support action, two new internal notices. Second run: zero support actions, zero new notices. There were no due meeting/stale-approval reminders in that particular clone/time window.

No SMTP, external calendar, real student or LLM provider was involved. The daily job is tested but has not been registered with a scheduler.

## Full regression and artifact smoke

Full backend pytest run: **416 passed, 12 skipped, 15 subtests passed**, 132.66 seconds, exit code 0. Eleven skips are the older opt-in disposable-risk scenarios; one is the separately opt-in original artifact smoke. These skips were not counted as passes.

The original prediction endpoint suite was then run separately with its correct artifact opt-in: **six passed, zero skipped**, including actual frozen-artifact inference. The steady fixture remains 0.3783828964249184. The full run also included the newer authorized artifact smoke. Test totals overlap and must not be added together.

Verified artifact bytes were copied only into ignored local ML output paths; their frozen hashes were checked before use. No model/calibration/source hash was changed and no frozen model was retrained.

## Evidence and reproducibility

Ignored local evidence:

- `ml/outputs/sprint3-postgres/20261118183805/verification.json`
- `ml/outputs/sprint3-postgres/20261118183805/concurrency.json`
- `ml/outputs/sprint3-postgres/20261118183805/daily-job.json`
- `ml/outputs/sprint3-postgres/20261118183919/backend-regression.xml`
- `ml/outputs/sprint3-postgres/20261118183919/backend-regression.log`

Authored helpers under tools:

- `verify_followup_postgres.py` creates a new copy each run and refuses an existing target. It is a local verification tool, not a shared deployment command.
- `verify_support_concurrency.py --database <verified-followup-test-name>` exercises row locks and transactional delivery only in the named disposable clone.
- `verify_daily_reminder_job.py --database <verified-followup-test-name>` invokes the actual CLI twice only in that clone.
- `run_sprint3_regression.py` creates a fresh test database, verifies local artifacts and runs the full backend suite. It intentionally leaves the older separately provisioned risk-database suite off.

Use the established Python environment with backend/ML dependencies installed. The helpers contain explicit machine-local paths and require the reviewed local PostgreSQL instance. Do not replace the target with a shared connection string or disable their guards.

## Remaining work

Shared migration approval/rollout, real browser review, live Claude tool execution with an authorized local key, approved academic documents, deployment scheduling and release acceptance remain outstanding. Existing SQLite/mock tests and the frontend build remain evidence for their own scope. This checkpoint does not claim live provider verification, academic accuracy on synthetic students or production readiness.
