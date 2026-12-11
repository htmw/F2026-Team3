# Sprint 3 integration checkpoint

November 18, 2026. Working branch: `feature/sprint3-risk-integration`, based on team main `554883a`. The Sprint 2 branch remains unchanged. Changes are not committed or pushed.

## Requirements baseline

Use the repository's `Doumentation/Sprint Planning/Product Backlog.xlsx` (PB-01 through PB-11), user stories US-01 through US-31 under `Doumentation/Github wiki page/`, and https://github.com/htmw/F2026-Team3/wiki. Treat completion labels as claims requiring current acceptance evidence. The supplied Sprint 2 presentation is supporting context, not proof of implementation.

| Backlog | Remaining acceptance work |
| --- | --- |
| PB-01 authentication | This checkpoint adds advisor authorization to the database risk routes. Full authentication and role regression remains pending. |
| PB-02 imports | Reconcile the general courses/enrollments/grades CSV importer and synthetic sidecar loader with the requested attendance, submission, LMS and Excel inputs. Preserve original records. |
| PB-03 student dashboard | Verify academic summaries, student-visible support and privacy settings against the canonical population. |
| PB-04 admin dashboard | Verify user management, workload, settings, imports, reports and audit evidence in the integrated app. |
| PB-05 advisor dashboard | Verify assignment-filtered population, record navigation, approvals, meetings and risk access together. |
| PB-06 prediction/explanation | Compare main's transformed-center SHAP implementation with the Sprint 2 branch's stage-reference implementation. Do not duplicate or silently replace methods. Preserve frozen artifacts, source hashes and incomplete-coverage handling. |
| PB-07 recommendations/interventions | Complete and test student visibility (US-28), follow-up reminders and closure outcomes (US-29), recommendation actions and audit behavior. Existing advisor CRUD/status support is a starting point. |
| PB-08 conversational AI/RAG | US-31 explicitly carries into Sprint 3. Upload/chunk processing alone is insufficient. Verify approved-source selection, retrieval, grounded answers, citations, permissions and sensitive-topic handling. |
| PB-09 integrations/notifications | Verify actual internal notices and authorized provider behavior. Keep the agreed synthetic LMS boundary explicit; do not claim a live Brightspace connection. |
| PB-10 quality/security/performance | Full latest-main regression, concurrency, build, population, performance and visual acceptance remain pending. |
| PB-11 release/feedback | Verify a fresh install, trusted artifact/reference provisioning, target deployment, user guidance and documented acceptance. |

US-23 requests High/Medium/Low model bands, whereas the frozen experiment marks 0.5 diagnostic only. Resolve the requirement/policy explicitly rather than inventing operational thresholds. Synthetic activity demonstrates software behavior, not predictive accuracy or intervention effectiveness.

## Completed in this checkpoint

- All three existing `/api/v1/research/database` routes require the team's current advisor authentication dependency.
- Student selection returns only assigned students. Student insights and enrollment assessment check current assignment before reading insights or invoking inference.
- Signed-out, expired and inactive sessions return 401. Student/admin roles and foreign or unassigned student records return 403. Existing unknown-ID, validation and unavailable status behavior is preserved.
- Risk reads use a separate read-only REPEATABLE READ transaction against the configured application database. Assignment checks and source extraction share that snapshot. Authentication retains its normal session; the service does not change the isolation/read-only mode of a transaction already used for authentication.
- Authorization and request-validation exceptions survive the read-only dependency instead of becoming infrastructure 503 errors.
- Removed the second registration of `admin_knowledge.router`, preserving the endpoints and eliminating duplicate operation IDs.
- Updated existing schema and opt-in PostgreSQL route fixtures to provide explicit advisor context and check the assigned population instead of assuming every advisor can see all 100 students.

No model, calibration map, feature contract, original CSV, database model, migration or frontend file was changed. No PostgreSQL or Neon connection was made for this checkpoint.

## Verification

- Risk access/main registration suite: 12 passed, including the opt-in real-artifact HTTP smoke.
- Existing schema compatibility suite: 4 passed, 1 skipped (PostgreSQL opt-in not enabled).
- HTTP artifact smoke uses existing trusted local artifacts, validates configuration/hashes through the normal loader, and invokes the actual model and main's SHAP implementation. The known fixture probability remains 0.3783828964249184. Pipeline fitting is blocked during the test.
- Authorization uses synthetic identities and ephemeral SQLite. Source extraction is substituted only for the artifact smoke, so this is not a complete PostgreSQL-to-model end-to-end test.
- Main OpenAPI retains 110 unique paths, including 22 student and 20 advisor paths and all three database-risk paths. This proves registration, not every endpoint's runtime behavior.
- Full application regression, optional PostgreSQL scenarios, frontend build and visual review have not been run in this worktree. Older 433/52-pass results apply to their documented earlier checkpoints and are not claimed here.

An initial combined test invocation disabled logging globally and failed the expected-error-log assertion. The corrected invocation preserved application error logging and passed. No production assertions were weakened.

## Local verification commands

From this worktree, use a Python environment with the existing backend and ML/SHAP dependencies installed. The example URL deliberately cannot reach a database; these unittest commands avoid the PostgreSQL pytest conftest.

```powershell
$env:DATABASE_URL = 'postgresql+psycopg://unused@127.0.0.1:1/acadmate_no_connection'
$env:PYTHONPATH = "$PWD\backend;$PWD\ml\src"
python -B -m unittest discover -s backend/tests -p test_risk_access.py -v
python -B -m unittest discover -s backend/tests -p test_risk_schema_compatibility.py -v
```

For the actual model smoke, set `ACADMATE_ARTIFACT_ROOT` to your own trusted checkout containing the frozen config, source fixtures, academic CSVs and verified model/calibration artifacts, then rerun the access suite. Without that opt-in, the smoke is explicitly skipped. Do not place binary artifacts or environment files in Git.

## Next implementation

Finish the assigned intervention workflow from advisor creation to student visibility and saved status, before adding reminder/outcome behavior. Use the existing intervention tables and APIs, preserve private advisor notes, and test foreign-role/assignment denial, validation, persistence, student isolation and reassignment behavior. Reconcile data ownership with the shared app rather than creating a second support workflow.


## Shared intervention workflow — November 18 follow-up

This update supersedes the earlier next-implementation paragraph and frontend-unchanged statement for this new work only. No database schema, academic CSV, frozen ML source or trained artifact changed.

Delivered US-28 behavior:

- Existing advisor routes still create and update support actions. The current assigned advisor can read and manage shared support history after reassignment, while the original advisor_id retains authorship and the former advisor loses access.
- New GET `/api/v1/students/me/interventions` uses the authenticated student's profile, never a caller-supplied student identifier. Its response contains only id, title, description, dueDate and status. Private advisor notes and advisor identities are excluded.
- The student dashboard shows Support from your advisor with the shared action, next steps, due date and status. Students cannot change an advisor-recorded status through this endpoint. Completed actions remain available after active actions.
- Both views use Open, In progress and Completed. The existing stored states remain open, in_progress and done. Only the current advisor advances open to in_progress to done; backward/skipped transitions are rejected.
- Creation and actual edits produce an internal Acadmate notice and audit entry within the existing transaction. No-op updates do not duplicate notices. A notice failure rolls back the support write. No external email or provider is called.
- Whitespace-only titles are rejected. Advisor save controls prevent repeated actions while requests are pending. Both views have manual refresh; no timer polling was introduced. Failed student refresh hides stale support and offers retry.

Verification after this update:

- Combined access, schema and intervention unittest run: **26 passed, 1 skipped**, 27 total in 11.955 seconds. The opt-in frozen-model/SHAP HTTP smoke passed. The skipped case is the separate disposable PostgreSQL schema scenario.
- Intervention suite alone: **10 passed**. It uses synthetic users, real ORM persistence, real internal notices and audit records in ephemeral SQLite, real authorization dependencies with a substituted session-token lookup, and the actual advisor/student routers.
- SQLite strips timezone offsets and cannot autogenerate a BIGINT primary key like PostgreSQL. The test fixture restores the known UTC conversation timestamp and uses an INTEGER test audit key. Production models and messaging behavior were not modified for these SQLite differences.
- Rendered frontend workflow: **6 tests passed** (one parent and five subtests), including advisor creation/progress, student read-only display, escaped text, pending-save controls and failed-refresh recovery.
- Frontend production build passed under Vite 8.3.2. The existing greater-than-500-kB bundle warning remains. jsdom 30.1.3 is a development-only test dependency, with a locked dependency update.
- These are isolated regression/rendered checks, not full PostgreSQL concurrency, real browser visual, deployment or whole-application acceptance results. PostgreSQL row locking is present for updates but its concurrent behavior has not been exercised here.

Reproduction from the Sprint 3 checkout with the established Python dependencies:

```powershell
$env:DATABASE_URL = 'postgresql+psycopg://unused@127.0.0.1:1/acadmate_no_connection'
$env:PYTHONPATH = "$PWD\backend;$PWD\ml\src"
python -B -m unittest discover -s backend/tests -p test_intervention_workflow.py -v
npm.cmd --prefix frontend ci --ignore-scripts --no-audit --no-fund
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
```

Remaining PB-07/US-29 work: follow-up reminder scheduling, closure outcome recording and evidence for recommendations/resources. A Completed status alone does not establish an academic improvement or effective intervention. Full PostgreSQL regression, visual review and shared release integration also remain pending. No commit, push, merge, shared database change or actual notice to a teammate/student was performed.


## Closure outcomes, daily reminder runner and Claude tools — November 18

See FOLLOWUP_AND_CLAUDE_SETUP.md for the rollout prerequisite, API contracts and exact offline/live setup commands. This update supersedes the earlier schema-unchanged and reminder/outcome-pending statements for this new implementation only.

Implemented required shared closure outcomes, closure timestamps, daily internal follow-up reminders with delivery deduplication, opt-in read-only Claude tools for own support actions and approved student guidance, admin-only source approval/revocation, verified source excerpts, source-permission checks and deterministic missing-policy-evidence handling. No live integration or institutional accuracy claim is made.

The code adds five nullable intervention fields and a proposed migration. The migration has NOT been applied. Existing databases need a reviewed rollout before running this version. No shared database, original dataset, frozen feature source, trained model or calibration map was modified. No commit, push or merge was performed.

Combined isolated regression: 36 passed and 1 PostgreSQL opt-in skipped (37 total). This includes actual frozen inference/SHAP through the existing artifact smoke, mocked Claude tool use and the support workflow. Rendered frontend: 7 passed (one parent plus six subtests). Production build passed with the existing greater-than-500-kB bundle warning. Current OpenAPI and test counts should be read as this checkpoint, not added to older test totals.

Offline Claude configuration check: API key not configured; both new tools off by default. No live provider request was made. The reminder runner was extended but not scheduled or executed on an application database. Full PostgreSQL migration/concurrency/regression, browser visuals, approved academic sources, admin source-approval UI, live Claude tool smoke and deployment remain pending.


## Local PostgreSQL acceptance — November 18

See POSTGRES_FOLLOWUP_VALIDATION.md for the exact environments, preserved population, migration rollback/repeat checks, real-cookie advisor/student workflow, row-lock concurrency, partial-delivery rollback and actual two-run daily CLI results. These checks supersede earlier PostgreSQL-pending statements within their scope. Shared databases and working demos remain unchanged.

Full backend: 416 passed, 12 opt-in skipped, 15 subtests passed in 132.66 seconds on a new local test database. Original prediction endpoint/artifact suite separately: six passed, zero skipped. These overlapping scopes are not additive. The former full-run artifact skip was explicitly exercised by the separate run; eleven older risk-database opt-in scenarios remain outside this full run.

The proposed migration is applied only to a new disposable clone, not Neon or the working demo. The actual daily reminder command created two internal notices on its first run and none on its second. A scheduler is not registered. Live Claude tools, approved policy material, real browser checks and release acceptance are still pending. No commit/push/merge was performed.


## Gemini provider switch — November 18

At the user's request, Gemini replaces Claude as the active conversational provider. See GEMINI_SETUP.md. The provider-independent tool builder preserves identity/source permissions, proposed-plan validation and approved-guidance citations. Active settings, API schemas, admin UI and student context now say Gemini. Legacy stored Claude settings normalize on read, without a database migration or historical-message rewrite.

The official google-genai 3.5.0 SDK runs in a new isolated checkout .venv. Installation, pip check and the repaired demo-requirements dry-run passed. Gemini 3.5 Flash-Lite is the configurable default, selected from Google's current free-tier documentation. No API key or live provider access is assumed.

Full backend regression in acadmate_sprint3_regression_20261118210444_test: 424 passed, 11 opt-in skipped, 17 subtests passed in 139.40 seconds. JUnit/log evidence is under ignored ml/outputs/sprint3-postgres/20261118210444/. Seven Gemini transport tests and ten support/approved-guidance tests also passed in focused runs; scopes overlap. Frontend workflow/source tests: seven passed. Production build passed with the existing large-bundle warning; final provider-label changes are rechecked separately.

The local key check reports GEMINI_API_KEY absent. Live connectivity/conversation quality and provider tool-use checks remain pending private key configuration. No Neon access, frozen model/CSV change, commit, push or merge occurred. The previous PostgreSQL migration and concurrency results remain valid for their documented scope.


## Live Gemini verification ? November 18

Private configuration is now present; no key value was printed, committed or stored in reports. check_gemini_setup.py --live passed. verify_gemini_conversations.py --live passed two real provider conversations on the guarded synthetic clone: own support actions with actual tool invocation/persistence, and approved synthetic guidance with a verified citation. Sensitive-topic handoff bypassed the provider. A deliberately injected provider failure fell back to Rules. The generated wording was reviewed: it described the recorded next step and correctly stated that completion does not prove improved grades.

Ignored evidence: ml/outputs/sprint3-gemini/20261118211744/live-conversations.json. Missing guidance tables were initialized only in the disposable clone, and its prior AI settings were restored after verification. Test support actions, guide and conversation evidence remain in that clone. This supersedes the prior missing-key/live-provider-pending statement for these tested cases. Real-browser visuals, actual institutional sources, scheduler registration and release acceptance remain separate work. No Neon/working-demo change, model retraining, commit, push or merge occurred.

## Visual review fixes â€” November 18, 2026

Implemented in feature/sprint3-risk-integration, preserving the pre-existing Sprint 3 work:

- Advisees now passes controlled search settings to PageHeader. Previously a JSX element was spread as settings and produced an unconnected input. A rendered-page regression test covers filtering, query persistence, and clearing the query.
- Student and advisor dashboards, the advisor record, caseload and degree audit use one read-only graduation-label helper. Valid future stored targets remain intact; missing, invalid or past targets receive a credit-pace estimate. The fallback uses current Spring/Fall enrollments, then 9 credits per regular semester, with May/December labels. Completed non-F courses are counted once and completed repeats are not counted again. Estimates do not guarantee course offerings, prerequisites, approvals or graduation eligibility. The student/advisor tiles explicitly label the fallback as an estimate and disclose the pace and current-course pass assumption. No stored target is written back.
- Approved-plan wording now says the student can see the approval and that availability/registration still need confirmation. It no longer promises registration in courses whose availability checks warn otherwise.
- Student dashboard wording now says suggestions are for review with the advisor, rather than claiming department review.

Validation:

- Final fresh local PostgreSQL regression run: **432 passed, 11 skipped, 17 subtests passed**, 139.53 seconds, exit 0. Evidence: ignored `ml/outputs/sprint3-postgres/20261118213929/`. The first run found a seeded-advisor lookup error in the new test; it was corrected before this passing rerun. Existing skipped gates remain skipped, not claimed as passing. Regression runner explicitly blanks live provider keys.
- Frontend: **8 tests passed**, zero failures; production build passed. Existing >500 kB bundle warning remains.
- `tools/verify_visual_data.py`: all 100 synthetic students agree across dashboard, advisor record, degree audit and all four advisor caseloads in a PostgreSQL read-only transaction. Student 101: December 2027.
- Browser: normal student question returned Gemini guidance based on the saved support action. Advisor moved the synthetic action from open to in progress, then completed it with an outcome. Empty-outcome attempt did not complete it. Student sign-in showed the exact same saved outcome.
- Browser after fixes: student estimate visible with its assumptions; advisor search for Santos produced one matching row and `?q=Santos`; preview and full record matched December 2027; approved-plan text no longer promised registration.

Scope: synthetic isolated local clone only. No shared/Neon schema or records, original CSVs, or model artifacts were changed. No commit, push or merge. This is evidence for these flows, not final whole-app release acceptance. Actual institutional guidance, scheduling and the rest of the Sprint 3 backlog retain their separately documented status.



## Gemini usefulness evaluation

See GEMINI_USEFULNESS_EVALUATION.md for nine evaluated situations across three synthetic students, actual provider results, fixes and limitations. Final backend regression: 443 passed, 11 skipped, 17 subtests passed. Final live course proposal used the real Gemini tools and server validation; policy fallback abstained. No prerequisite relationships exist in the demo data, so unmet-prerequisite behavior is covered by isolated automated fixtures rather than claimed as a live institutional check. Shared database, model and schema unchanged; nothing committed or pushed.


## Advisor-reviewed Gemini support drafts

Implemented the advisor-only draft endpoint and edit/review/share UI. Drafting writes no action or notification; explicit sharing uses the existing authenticated creation route. Private notes are excluded, effective source settings are respected, malformed/provider failures retain manual creation, and the real synthetic read-only smoke test passed. See SUPPORT_DRAFTS.md for contract, boundaries and usage.

Final regression: **452 passed, 11 skipped, 17 subtests passed**, 93.37 seconds, exit 0. Fresh local database: acadmate_sprint3_regression_20261118231551_test. Evidence: ignored ml/outputs/sprint3-postgres/20261118231551/. Frontend: **9 passed**, zero failures; production build passed with the existing >500 kB bundle warning. Live Gemini draft smoke test passed with no persistent changes. Existing skipped gates remain unverified.


## Approved guidance workflow follow-up

See APPROVED_GUIDANCE.md. Added an admin source-review/approval panel and role-scoped preview API; policy replies must carry current verified retrieved citations or fall back. Full regression: 467 passed, 11 skipped, 17 subtests passed. Final isolated guidance/follow-up suite: 13 passed; frontend: 12 passed and production build passed. Actual institutional source approval, admin visual review and live-provider acceptance with approved material remain pending. No shared database or model changes.

## December 10: import acceptance audit

See `IMPORT_ACCEPTANCE.md` for PB-02 coverage and gaps. Strict malformed-CSV rejection and five additional API acceptance tests are implemented; focused integration suite: 19 passed on a fresh local test database. CSV, Excel, attendance and timestamped risk-source ingestion must not be presented as interchangeable. Final full-suite result: 473 passed, 11 skipped, 17 subtests passed (156.47 seconds, exit 0); the skipped opt-in risk database checks are not counted as passes. No demo/Neon imports, model retraining or Git publication.

## December 10: Excel imports

Native `.xlsx` support is available in the existing admin form for courses, enrollments and both grade templates. The bounded adapter reuses CSV validators, requires sheet selection for multi-sheet workbooks, rejects formulas/errors/unsupported cells before writes, preserves worksheet row numbers in initial results and keeps repeat imports as updates. See `IMPORT_ACCEPTANCE.md` for limits, API commands and remaining PB-02 work. Validation: 28 focused integration tests passed; complete backend suite 482 passed, 11 skipped, 17 subtests passed; frontend 13 passed; production build succeeded (existing bundle warning). Local backend restarted and live OpenAPI/authentication checked without importing into the clean demo. No shared DB, original dataset, frozen model or Git publication changes.

## December 10: assessment submission ingestion

A separate admin-only CSV/Excel submission route preserves the existing import-history enum and database schema. Existing assessment/offering links are required; versions append immutably, identical rows remain unchanged, and timing/score validation produces row-specific skips. Coverage is not inferred or created. Existing integration JSON tracks latest upload kind so Sync cannot replay an older academic file after a submission upload. See `SUBMISSION_IMPORTS.md`. Validation: 49 focused imports passed (before the final metadata-only Sync guard revision), final full backend suite 503 passed, 11 skipped, 17 subtests passed, frontend 13 passed, production build passed. Full regression includes actual frozen inference with retraining blocked and day 7/14/28 leakage checks. Local backend restarted; route registration and 401 verified without importing into the clean demo. No Neon, shared schema, original dataset or frozen-model changes; no commit/push. Remaining PB-02 work includes LMS activity imports, explicit source coverage administration, attendance and account/profile Excel support.

## December 10: activity ingestion and explicit coverage

Admin CSV/Excel imports now accept immutable synthetic activity events and separately attested coverage declarations using existing sidecar tables. Event identifiers are idempotent; timestamps, integer counts and exact synthetic semantics are validated. Coverage requires explicit confirmation, source references and append-only known-time corrections; no upload automatically marks a feed complete. The UI clears confirmation when files/types/sheets change. See `LMS_SOURCE_IMPORTS.md` for contracts, source-authenticity and correction limitations. Validation: focused imports 78 passed; full backend 532 passed, 11 skipped, 17 subtests passed (289.62 seconds, exit 0); frontend 13 passed; production build passed (existing chunk warning). Full import-to-frozen-inference acceptance includes explanation factors and cutoff/coverage checks. Backend restarted; both source endpoints returned 401 without authentication. No clean-demo or Neon imports, schema changes, original CSV/model changes or Git publication. Remaining PB-02 work includes attendance, assessment schedule administration, account/profile Excel support and full preview/error exports.

## December 10: assessment schedule ingestion

Admin CSV/Excel imports create assessment identities for existing offerings and append deadline/maximum-score versions. Results return IDs for submission files; duplicates are unchanged, identity fields cannot be rewritten, earlier cutoffs exclude later revisions, and coverage remains explicit. See `ASSESSMENT_SCHEDULE_IMPORTS.md`. Focused imports: 100 passed; full backend: 554 passed, 11 skipped, 17 subtests passed (194.11 seconds, exit 0); frontend: 13 passed; final production build passed. Chrome verified schedule upload, returned ID and idempotent repeat on a separate review frontend/backend using a completed disposable test DB, not the clean demo. Header wrapping and result punctuation were corrected after visual inspection. Clean demo remains disconnected for imports; no Neon/shared schemas, original datasets, model artifacts, commit or push changes. A full downstream workflow was verified by automated tests. Chrome subsequently opened the imported test case (student 135 / enrollment 377) as its assigned synthetic advisor, at the September 29, 2026 cutoff, and displayed the course-review explanation and next-step suggestions. The assignment fixture was added only in the disposable review DB.
