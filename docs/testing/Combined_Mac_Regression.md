# Combined Mac regression

Code candidate tested: ff6368a
Branch: test/combined-fixes-regression
Runtime: Node 24.21.0 / npm 11.19.0

## Results

- Backend: 679 passed, 11 skipped, 17 subtests passed.
- Backend duration: 130.79 seconds; exit code 0.
- Separate risk suite: 13 passed.
- Separate schema compatibility suite: 5 passed.
- Frontend: 13 passed, no failures or skips.
- Production build succeeded using Vite 8.3.3.
- npm audit: 0 vulnerabilities.
- Tracked files remained unchanged during verification.

Backend pytest used acadmate_combined_regression_test.
Opt-in risk checks ran separately using unittest against the populated
acadmate_risk_demo_pr22_test database.

Backend evidence:
ml/outputs/combined-mac-regression/backend-results.log
ml/outputs/combined-mac-regression/backend-results.xml

## Remaining warnings and scope

- Main JavaScript bundle: 636.77 kB; size warning remains.
- Test-created Vite server reported occupied HMR port 24678.
- npm reported an unapproved fsevents install script; no approval was added.
- The 11 backend skips remain reported; separate risk tests do not establish
  that every skipped test was covered.
- Earlier manual checks were performed on individual fixes, not as a new
  complete browser rehearsal of this exact combined candidate.
- Live AI providers, external delivery/synchronization and deployment
  readiness are not established by these results.
