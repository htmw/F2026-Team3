# PR #22 Mac retest

Date: December 11, 2026
Commit tested: 7e518de
Branch: test/acadmate-pr22-retest
Database: acadmate_risk_demo_pr22_test (local disposable PostgreSQL)

## Results

- Fresh academic CSV and deterministic risk fixture loading succeeded.
- test_risk_mvp.py: 13 tests passed in 2.911 seconds.
- test_risk_schema_compatibility.py: 5 tests passed in 1.245 seconds.
- Total: 18 tests passed, no failures or skips.
- The 10 previously skipped database tests were executed successfully.
- Real frozen-model inference and SHAP explanation checks passed.
- No model retraining or artifact-hash changes were performed.

## Resolution and scope

PR #22 resolves the local fresh-dataset loading blocker reported during
the earlier Mac integration verification.

Tests ran using unittest with RUN_RISK_DB_TESTS=true against the newly
populated disposable database.

This verifies the focused risk and schema compatibility suites.
It does not establish full application regression or portal sign-in readiness.
The earlier verification report remains historical evidence.

## Full backend regression follow-up

- Full backend suite: 673 passed, 11 skipped, 17 subtests passed.
- Duration: 128.72 seconds.
- Exit code: 0.
- Used a separate local database: acadmate_pr22_regression_test.
- Included the synthetic CSV integrity tests.
- Opt-in risk database tests were disabled in this regression run;
  the separate risk/schema run above passed all 18 tests with no skips.
- Local detailed evidence:
  ml/outputs/pr22-mac-regression/results.log
  ml/outputs/pr22-mac-regression/results.xml

The full regression still reports 11 skips; it is not a zero-skip run.

## Frontend verification follow-up

- npm ci completed with engine compatibility warnings.
- Runtime: Node 24.13.0, npm 11.6.2.
- Several dependencies require a newer supported Node version.
- Frontend tests: 13 passed, no failures or skips.
- Production build: succeeded.
- Build warning: main JavaScript bundle exceeded 500 kB.
- npm audit reported 3 high-severity package findings involving
  react-router, react-router-dom and vite.
- Suggested dependency updates have not been applied or verified.
- Manual browser testing remains pending.

Passing tests and build do not resolve the dependency audit findings.

## Dependency remediation follow-up

The frontend findings above remain the original Mac test evidence. PR #27 (https://github.com/htmw/F2026-Team3/pull/27) supplies the dependency repair and supported Node setup. Its Windows verification passed clean installation, all 13 frontend tests and the production build, with npm audit reporting zero vulnerabilities. That PR is still open; a Mac rerun on the patched dependencies remains pending. The bundle-size warning is separate and remains documented.
