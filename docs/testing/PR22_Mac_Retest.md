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
