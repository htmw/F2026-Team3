# Frontend dependencies and Mac report reconciliation

Review date: December 11, 2026 (America/New_York). Base: main at 094dbcd, after PR #22.

## Dependency repair

The current npm audit reproduced the three high-severity package findings documented in PR #25 (react-router, react-router-dom and Vite). These counts describe vulnerable packages, not three independently exploitable application paths. AcadMate is a browser-rendered app; the React Router SSR advisory does not establish exposure in this deployment. The affected dependencies were nevertheless patched. Vite includes development-server/editor issues, so its update matters for local development too.

- react-router-dom and its resolved react-router: 7.18.4 -> 7.18.7 (same major).
- Vite: 8.3.2 -> 8.3.3 (patch release).
- Exact versions retained; no npm audit fix --force, no audit suppression or warning-threshold changes.
- package.json records the installed jsdom-supported Node range; .nvmrc selects the tested Node 24.21.0. Chintu's reported Node 24.13.0 predates the 24.x minimum of 24.15.0 for jsdom 30.1.3.

Advisories: https://github.com/advisories/GHSA-2rq8-3rm6-2w8f and https://github.com/advisories/GHSA-587h-7wmj-h5pm. npm audit also reports the related prototype-pollution and Vite advisories; the final audit covers the installed dependency tree.

## Actual verification

Node 24.21.0 / npm 11.19.0 on Windows. Clean npm ci succeeded with no engine warnings. All 13 frontend tests passed with no skips. Production build succeeded. npm audit returned zero vulnerabilities across all severities. This is current advisory evidence, not a guarantee that future vulnerabilities cannot be found.

The first clean-install attempt hit a native lightningcss file lock held by the candidate dev server. Only that verified port-5175 process was stopped, installation repeated successfully, and the patched server restarted on the original loopback port. Other demos were preserved.

Existing warnings remain: ~636.45 kB main JavaScript (~176.42 kB gzip) exceeds the 500 kB build guidance. Some test-created Vite servers report an occupied HMR port because other local demos run; the tests still passed. These warnings are not audit failures.

Representative Chrome checks passed for student dashboard/degree-plan routing and consistent credits/graduation, advisor sign-in and 25-student caseload/approval routing, and admin sign-in/dashboard/knowledge routing. The course-review page sent the actual request; backend logs confirmed HTTP 200, but the browser result was still loading when navigating to the next page, so a completed inference rendering is not newly claimed by this rehearsal. No decisions, document approvals, email, calendar operations or external AI calls were submitted. Prior actual model and Gemini verification remains separately documented.

## How the open reports fit together

PR #26 preserves Chintu's earlier artifact verification on 65c33df: the model smoke passed but its local database tests were skipped. Treat its remaining-blocker section as historical, not the current release status. Chintu later confirmed successful fresh loading, 673 backend tests plus 17 subtests (11 skips), and all 18 separate risk/schema tests without skips on PR #22. That fix and the detailed PR22_Mac_Retest.md are already on main.

PR #25 adds the later frontend verification and honestly records the three audit findings. Its base is still fix/synthetic-dataset-fresh-install, a branch already merged into main. Retargeting its documentation-only change to main would make the review path clearer. Preserve the original results; this dependency repair supplies a new resolution checkpoint rather than attributing this Windows run to Chintu. Neither PR #25 nor #26 was merged, closed or rewritten during this repair.

Remaining: a Mac clean-install/audit rerun on the patched dependencies and supported Node version, and an exhaustive final presentation rehearsal if required. No backend/database/model/CSV changes are part of this dependency fix.
