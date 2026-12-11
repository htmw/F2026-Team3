# AcadMate integration verification on Mac

Integration commit tested: 65c33df
Branch: test/acadmate-integration-verification

## Verified results

- Downloaded the frozen model release bundle.
- ZIP SHA-256 matched:
  0cedcdb50402612df878415360cf13e1423063d595b4b2cb15ba5a097a5a9c30
- Installed model and calibration artifacts; both hashes verified.
- Model smoke test passed.
- Enrollment 20014 probability: 0.37838289642491846.
- Risk pytest results: 3 passed, 10 skipped.
- The original missing-model failure in the SHAP test is resolved.

## Local setup findings

- Installed the integration branch's backend and research dependencies.
- Existing acadmate_test schema failed during setup because an expected
  knowledge-document constraint was absent.
- Created acadmate_integration_test and reran successfully: 3 passed,
  10 skipped.

## Remaining verification

The 10 opt-in database tests have not run. The local
acadmate_risk_demo_sprint2 database contains no academic or risk records.
The supplied release helper depends on a populated database and Windows
paths from the artifact owner's machine.

A synthetic database fixture with Mac-compatible restore instructions,
or a portable bootstrap process, is needed to complete those checks.

No model retraining or frozen-hash changes were performed.
