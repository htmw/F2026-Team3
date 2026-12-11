# Advisor-reviewed support drafts

On an advisor's student record, select **Draft support action** in Support actions. Gemini prepares a title, next steps and a short rationale. The advisor can edit the title/description, choose a due date, discard the draft, or select **Review and share**. Review shows exactly what the student will see. Only **Share support action** calls the existing action-creation API and notifies the student. A manual action can still be written without Gemini.

## API and boundaries

`POST /api/v1/advisor/advisees/{student_id}/interventions/draft`

Requires a signed-in advisor assigned to that student. Permission is checked before gathering context or invoking Gemini. The response contains `title`, `description`, `rationale`, `sources`, `requiresReview: true`, and `provider: "Gemini"`. No intervention ID, status change, automatic due date or saved action is returned. No schema migration is required.

The service reads the effective AI source settings. It supplies the assigned student's degree audit, permitted transcript and shared support history through existing read tools. It excludes private advisor notes, messages, other students' records and live LMS data. Missing/disabled sources are not invented. It does not call or modify the risk model, and it does not send SHAP coefficients or probabilities. This version drafts from academic and support records; it does not claim to explain a specific frozen-model prediction.

One Gemini request uses the existing client timeout/retry bounds and a 1024-token output cap. The JSON Schema response is validated again using Pydantic, with evidence IDs checked against the supplied source list. This checks structure and source references, not the truth of every generated sentence: human review remains required. Provider errors, incomplete output and invalid evidence references return the existing error envelope with HTTP 503, without leaking raw provider details. Disabled AI returns 403; no permitted context returns 409. No automatic rules-generated draft is presented as Gemini output.

Sharing uses the existing `POST /api/v1/advisor/advisees/{student_id}/interventions` endpoint, preserving advisor authorship, assignment checks, audit and notification behavior. Drafts remain in the page's memory only; navigating away discards them. Generation disables editing until its response arrives, and student-record keys prevent drafts carrying across students. Existing support progress and outcome recording remain unchanged.

## Verification

Backend tests cover unauthenticated/student/unassigned access, no persistence or notifications during drafting, private-note exclusion, explicit edited sharing, disabled AI, missing sources, provider failure, malformed/invalid/truncated responses and JSON Schema transport. Frontend tests cover private drafting, edited preview, keep editing, explicit sharing, discard and provider failure.

Real Gemini smoke test:

```powershell
.\.venv\Scripts\python.exe -B tools/verify_support_draft.py --live
```

The helper is restricted to the reviewed synthetic local clone and enforces a PostgreSQL READ ONLY transaction. It confirmed unchanged action/message/audit counts. The real generated draft suggested discussing the remaining elective and capstone requirements; its rationale cited the degree audit. Ignored evidence: `ml/outputs/sprint3-gemini/20261118231509/support-draft.json`.

The first live attempt exposed a schema transport incompatibility (`response_schema` mapped additionalProperties incorrectly). The implementation now uses `response_json_schema`, following [Google's structured-output guidance](https://ai.google.dev/gemini-api/docs/structured-output), while retaining strict server validation. The smoke test passed after that correction.

Local demo: `http://localhost:5173`, isolated API on port 8011. No shared database, dataset, frozen model, commit, push or merge changes were made. A final native-browser visual check of the new controls remains separate from the automated rendered-component tests and live provider smoke test.


Final regression: **452 passed, 11 skipped, 17 subtests passed**, 93.37 seconds, exit 0. Fresh local database: acadmate_sprint3_regression_20261118231551_test. Evidence: ignored ml/outputs/sprint3-postgres/20261118231551/. Frontend: **9 passed**, zero failures; production build passed with the existing >500 kB bundle warning. Live Gemini draft smoke test passed with no persistent changes. Existing skipped gates remain unverified.


## Selected course concerns

Academic Risk now provides follow-up links for declining activity, missed submissions and unavailable course data. Links carry only the enrollment ID, concern kind and UTC review cutoff. The draft API accepts an optional `concern` object (`enrollmentId`, `kind`, `cutoff`). It verifies advisor assignment and enrollment ownership, then re-reads the snapshot in a read-only repeatable-read transaction. It rejects future or non-end-of-day cutoffs and browser-supplied extra facts.

For a supported concern, Gemini receives the selected course evidence and permitted shared support history. It must cite the selected concern. These are observed facts, not explanations of model causality. Incomplete coverage returns 409 before any Gemini call; a changed or unsupported concern also stops drafting. Advisors can still write an action manually. Editing, preview and explicit sharing remain required.

Final validation: **461 backend tests passed, 11 skipped, 17 subtests passed**; **10 frontend tests passed**; production build passed with the existing bundle-size warning. Skipped gates remain unverified. Real Gemini checks passed for declining activity and missed submissions on enrollment 303 at the existing 2027-02-16 snapshot. An existing pre-course snapshot (2027-01-01) returned `SUPPORT_CONCERN_INCOMPLETE` without invoking Gemini. The current snapshot did not contain an incomplete-coverage case. No synthetic records were generated for these checks, and action/message/audit counts were unchanged.

Run `.\.venv\Scripts\python.exe -B tools/verify_concern_drafts.py --live` for the guarded local read-only smoke test. Ignored evidence: `ml/outputs/sprint3-gemini/20261119135552/concern-drafts.json`. Automated rendered-component checks passed; a browser visual review of the concern links remains pending.


## December 9 visual follow-up and clean local clone

Verified in Chrome: actual course assessment, declining-activity selection for student 101/enrollment 303, real Gemini draft, advisor editing, exact preview, explicit sharing, and student visibility. Then verified Open to In progress to Completed in the clean clone; completion was disabled without an outcome and the student saw the exact saved demo outcome. These are synthetic workflow checks, not evidence of intervention effectiveness.

Internal evidence IDs remain validated for grounding but are replaced with verified human-readable source labels in title, description and rationale. A provider-output regression covers all three fields. Backend regression: **465 passed, 11 skipped, 17 subtests passed**, exit 0; evidence `ml/outputs/sprint3-postgres/20261209234048/`. Final frontend: **11 passed**, production build passed with existing bundle warning. Preview components now remount on student identity changes; cross-student filtering tests and Chrome confirmed record/message/meeting links match the displayed student.

The active ignored local configuration now points to `acadmate_sprint3_clean_demo_20261209234133` on 127.0.0.1:55439. `tools/prepare_clean_support_demo.py` created it from the existing verification database and removed only six exact ID/title/description fixture matches from the clone's support list. Academic fingerprints matched all eight base tables (100 students, 800 enrollments). The source `acadmate_sprint3_followup_20261118183805_test` is preserved, as is a full dump under ignored `ml/outputs/clean-support-demo/20261209234133/`. Historical messages and audit records are retained unchanged; this is support-list cleanup, not an assertion that all demo content is presentation-ready.

Local API startup must include `PYTHONPATH` pointing to `backend` and `ml/src` before launching uvicorn with `--app-dir backend` on port 8011. Omitting the ML source path caused a 503 during visual review and was corrected in the running local process. Guarded verification helpers that require the original database should continue to use that preserved database explicitly; do not broaden their guards to arbitrary databases. No shared Neon, frozen model, CSV, commit or push changes.
