> Current review checkpoint (December 10, 2026): this file retains the historical integration notes below. The original conflict/pending-test statements describe the initial combination, not the current candidate. All Git conflict entries are now resolved. The candidate remains detached at `a4c859f` with mixed staged/unstaged authored changes; it has not been committed or pushed. See `backend/CANDIDATE_UPGRADE_REHEARSAL.md` for upgrade, population, visual and live Gemini evidence. Final regression results and publication caveats are recorded in `backend/FINAL_CANDIDATE_REVIEW.md`.

# Integration candidate review

December 10, 2026. Candidate: `C:/Users/nhesv/Documents/AcadMate-Team-FinalCandidate`, detached at team commit `a4c859f9518507394c4c85810ed113812ebb2239`. This is an **integration workbench**, not a running/releasable app.

## Preservation and actual checks

The existing `feature/sprint3-risk-integration` worktree and both running demos were preserved. Before applying anything, 112 authored source/documentation files were copied with SHA-256 manifests into ignored `ml/outputs/final-integration/20261210200226/`, together with the complete tracked binary-safe patch. All 112 source hashes still match after candidate preparation. No private `.env`, runtime environments or model binaries were copied into the candidate.

A detached worktree was created from the current team branch and the local authored patch applied only there. This did not merge any branch, create a commit, push, open a PR or touch a database. Connected GitHub searches for open repository PRs and a PR headed by Adding_GeminiAI returned no results; no review, comment or message was submitted.

Initial combination: 19 three-way conflicted files plus two distinct new-file collisions. Eight mechanical resolutions are staged **only in the detached candidate**:

- config: retained the selected Gemini Flash-Lite default;
- main app: retained the team knowledge/advisor AI/alert routers alongside the existing risk registration;
- requirements: retained team SDK/parser additions and our Excel parser dependencies;
- import router and schemas: retained attendance/SIS sync types plus our CSV/Excel schedule/submission/activity/coverage routes and result schemas;
- AI context: retained team advisor contexts;
- rules engine: retained retrieval plus the existing course-lookup correction;
- frontend API helper: retained support for raw bytes and custom headers.

Resolved Python files pass AST parsing and the API JavaScript passes `node --check`. This is syntax evidence only, not evidence that imports, permissions or behavior work together. Eleven files remain conflicted and both new-file collisions remain deliberately unreplaced. Runtime tests and frontend build have **not** run for this candidate; the separate worktree's 554-pass baseline must not be attributed to it.

## Blocking compatibility work

### P0: versioned knowledge model and API

The team branch adds `KnowledgeVersion`, moves file bytes/hash into versions, and requires chunk `version_id`. Our approved-guidance service currently reads file bytes from documents and hashes all document chunks. Against the new model that can fail or mix versions. Its old raw upload headers/response also differ from the team's metadata-driven knowledge API. A blind side selection would discard either approved-source integrity or the versioned admin workflow.

Required repair: adapt explicit approval, review, search and revocation to the current document version; retain byte/chunk integrity checks, effective dates and student/advisor audiences. Preserve tests for tampered, expired, replaced and revoked sources. Draft and test the legacy-document-to-version backfill in a disposable clone before any deployed DB update. Do not drop existing documents/passages or treat processed/uploaded material as approved.

### P0: bounded Gemini execution and shared tools

Both branches independently add `gemini_engine.py` and `tools.py`. Our path validates tool arguments and bounds manual tool execution; the team path adds advisor-only contexts, knowledge retrieval and SDK automatic execution. Do not replace our permission checks or bounded execution wholesale. Extend the shared tool interface for advisor/selected-advisee contexts and versioned retrieval, then prove both old and new tests pass with quota/provider failures and private-source boundaries intact.

### P0: citation and conversation compatibility

Legacy citations use verified excerpt IDs and quotes; the new RAG UI/API uses numbered references and source panels. Advisor threads add user ownership and nullable student contexts. Preserve historical messages, scope by authenticated identity/assignment, and normalize citations without accepting fabricated references. The current AI schemas, thread serialization, student/admin UI and tests cannot simply choose one side.

### P0: database upgrade and alert semantics

Team changes add attendance/import enum values, alert models, sync metadata, knowledge versions and advisor threads. Existing migrations are not yet a proven full upgrade path from our clean demo. Derive an additive migration/backup/restore plan and preserve 100 students/800 enrollments. Keep rule-based absence/GPA alerts distinct from the frozen model; adding attendance storage must not silently change its feature contract or invent probability bands.

## Next implementation order

1. Implement versioned-knowledge compatibility and migration backfill with source-integrity/role tests.
2. Reconcile bounded Gemini/shared tools, advisor threads and both citation formats; preserve Gemini as the active configured provider.
3. Finish remaining semantic conflicts and new-file collisions; keep both test sets.
4. Install candidate-only dependencies, provision exact artifacts, then run fresh-DB baseline, import/alert/sync/RAG/permission tests, all opt-in risk checks and frontend build.
5. Upgrade a new canonical clone and rehearse complete student/advisor/admin journeys before promoting any candidate or publishing changes.

No branch publication or shared database changes are authorized by this review result. Existing instructions not to merge/publish remain in force.


## Compatibility implementation checkpoint - December 10, 2026

The working files now reconcile the versioned knowledge API with the authored Sprint 3 AI safeguards. Git has no unresolved merge entries. This remains a detached, unpublished candidate; the stable worktree and existing demo services have not been promoted or replaced.

### Implemented

- Kept the team's versioned documents, advisor assistant, role-scoped retrieval and numbered source panels.
- Adapted explicit guidance approval, preview, revocation and verified excerpts to the current document version. The guidance form now uses X-Knowledge-Meta and the versioned upload response.
- Bound approval to both source-file and passage checksums. Drafts, changed files/passages, replacement versions and revoked sources cannot silently retain validity. Existing approved versions without seals require explicit reapproval; no automatic approval backfill was introduced.
- Rechecked retrieved passages after provider execution. Revocation during a request removes the citation and produces the existing handoff response.
- Preserved bounded manual Gemini tool dispatch, strict argument validation, scoped records, usage accounting, approved-source checks, timeout fallback and advisor review of plans/actions. Gemini remains the default; an explicitly configured Claude transport remains optional.
- Preserved old excerpt citations and new numbered citations, including the camelCase response fields expected by the interface.
- Retained both AI test suites, updated their provider/API adapters, isolated test conversations and attendance-import state, and retained the quota and permission assertions.
- Limited the academic profile's enrollment/course SELECTs to response-required columns so newer unrelated ORM columns do not break the older local risk demo.
- Matched the backend NumPy dependency to the frozen ML dependency (2.5.4); did not change frozen model/configuration/artifacts.

### Evidence available so far

- Targeted provider/settings/workflow run: 100 passed, 2 subtests passed.
- Latest knowledge, current-version integrity, RAG and retained guidance run: 63 passed. Evidence: ml/outputs/sprint3-postgres/20261210233624/.
- Foundation/student record run after narrowing the profile query: 26 passed. Evidence: ml/outputs/sprint3-postgres/20261210233446/.
- ML unit tests: 41 passed; ml/outputs/ml-candidate-tests.log.
- Real-artifact risk release checks: 13 risk MVP + 5 schema compatibility tests passed. Evidence: ml/outputs/risk-release-checks/20261210233322/report.json. Source academic fingerprint preserved (105 users, 100 students, 800 enrollments).
- Frontend: 13 tests passed, including raw upload metadata, approval/revocation and escaped source text. Production build passed; Vite reported a bundle-size warning. A test Vite instance also reported an occupied HMR port, without failing tests.
- Full regression rerun is tracked separately below after completion. Earlier full run: 663 passed, 1 failed, 11 skipped, 17 subtests passed. Its sole failure was a new integrity test leaving its conversation behind; cleanup was corrected.
- Python syntax and git diff whitespace checks passed. Dataset CSVs, ML source/configuration/reports have no changes relative to the team candidate. Model artifacts, virtual environment, node_modules, dist and test outputs are ignored; temporary installation logs were moved under ignored ml/outputs.

### Still required before promotion/handoff

1. Prove the additive upgrade from the existing canonical demo schema into the team's latest schema on a new clone, with backup/rollback and academic-record fingerprint checks. Passing fresh-schema tests does not prove that upgrade.
2. Implement/test the legacy knowledge-document-to-version backfill. Preserve original bytes, IDs, passages and historical citations. Preserve approved evidence only where its old checksums can be verified; otherwise require review. Do not auto-approve uploaded/processed records.
3. Rehearse student/advisor/admin journeys in an isolated candidate UI after that upgrade, including advisor AI, attendance alerts and imports. Keep rule alerts distinct from the frozen ML probability.
4. Verify actual configured Gemini calls separately from mocked-provider regression tests. No live provider call was made during this checkpoint.

No commits, pushes, branch merges, PRs or shared database changes were made. Generated/model binaries are not staged. Git author remains Tafadzwa Terrence Nhesvure <nhesvuretafadzwa@gmail.com>; this checkpoint creates no new contributor record by itself.


### Completed full regression gate

The fresh-database full run completed successfully: **664 passed, 11 skipped, 17 subtests passed** in 171.80 seconds. Evidence: `ml/outputs/sprint3-postgres/20261210233545/backend-regression.xml` and `backend-regression.log`. The separate opt-in risk run passed all 18 checks as recorded above. The subsequently added explicit reapproval regression and final knowledge changes are covered by the 63-pass targeted run (`20261210233624`); the full suite collected before that extra test was added.

The working tree intentionally remains uncommitted with tracked and untracked authored files. Conflict entries are resolved; this is not a claim of a clean working tree or deployment readiness. Next work is the disposable-clone database upgrade/backfill rehearsal, followed by candidate visual checks.


## Upgrade rehearsal completed

See backend/CANDIDATE_UPGRADE_REHEARSAL.md for the verified additive clone upgrade, preserved records, idempotence, rollback restore, 923 HTTP checks, 100 student/four advisor logins, and 179 real frozen-model inference responses. Visual review and specifically authorized live Gemini verification remain pending. No shared database or published branch was changed.
