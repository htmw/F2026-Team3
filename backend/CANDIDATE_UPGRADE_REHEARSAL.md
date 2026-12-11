# Local candidate upgrade rehearsal

Verified December 10, 2026 (America/New_York). This is an isolated local rehearsal, not a shared-database deployment.

## Results

- Backed up the canonical local demo and restored a new disposable database.
- Preserved all original columns/records and their fingerprints: 105 users, 100 students, 4 advisors, 800 enrollments, and all existing academic records, messages and knowledge passages. Verified the original source again after acceptance testing.
- Added the missing knowledge-version, alert/sync and AI conversation ownership schema. Kept legacy file columns/bytes and passage IDs; did not seed or regenerate academic data.
- Backfilled two legacy documents into versions. Both require admin review because their legacy approval evidence did not pass verification. Uploading/processing never grants approval.
- Verified synthetic migration fixtures: valid approval survives, tampered bytes do not gain approval, unapproved material stays draft, and future-dated approval is excluded.
- A repeat migration adds no versions or records and makes no sequence repairs.
- Restored the pre-upgrade backup into another new database; every original table fingerprint matches. That restore is the tested rollback mechanism.
- Repaired seven lagging risk-data sequences on the disposable clone only. Original source sequences were not changed.
- Real HTTP checks: 100 student logins, 4 advisor logins, 923 GET requests. Each advisor sees exactly 25 assigned students. Student/advisor access restrictions hold.
- Frozen inference: all 179 active enrollments returned scored results and three SHAP factors at their course-day-28 cutoff. No model retraining or calibration changes. This is integration evidence, not predictive-accuracy evidence.
- Authentication regression: 33 tests passed, including demo-only reserved-domain login, malformed-address rejection, production/signup validation, and wrong-password rejection.

## Fixes discovered during rehearsal

The dataset's 102 reserved `example.invalid` addresses were rejected by strict login email validation. Login now supports that exact domain only when DEMO_MODE is true, validates the local part, and still requires normal authentication. CSVs and stored addresses were not changed. Production login and signup retain strict validation.

The isolated launcher initially omitted ml/src from PYTHONPATH, causing real risk requests to return 503. The launcher now supplies backend and ml/src and actual HTTP inference has passed for all 179 active enrollments.

The upgrade refuses unmapped conversation owners rather than deleting historical conversations. Legacy source bytes and IDs remain available; old knowledge columns become nullable so new versioned uploads can work. Approval integrity seals bind a version's bytes and passages.

## Local services

- Frontend: http://127.0.0.1:5175
- Backend: http://127.0.0.1:8013
- Separate cookie: acadmate_candidate_8013
- Candidate demo clock: February 16, 2027. This is an explicit test clock, not a claim of current data.
- External Gemini and Claude keys are blank in the candidate process. Existing demo services were left running unchanged.

From the candidate repository root, the reproducible commands are:

```powershell
.\.venv\Scripts\python.exe tools/rehearse_candidate_upgrade.py
# Use the report path printed by that command for these arguments:
.\.venv\Scripts\python.exe tools/serve_final_candidate.py backend --report ml/outputs/candidate-upgrade/20261211011117/report.json
.\.venv\Scripts\python.exe tools/serve_final_candidate.py frontend --report ml/outputs/candidate-upgrade/20261211011117/report.json
.\.venv\Scripts\python.exe tools/check_upgraded_candidate.py --report ml/outputs/candidate-upgrade/20261211011117/report.json
.\.venv\Scripts\python.exe tools/check_upgraded_inference.py --report ml/outputs/candidate-upgrade/20261211011117/report.json
```

Run the servers in separate terminals. If they are already running, use the acceptance commands without starting duplicate servers. The checker and server must use the same report. Every rehearsal creates new databases; it never upgrades the canonical or shared database.

## Evidence

Ignored local evidence: ml/outputs/candidate-upgrade/20261211011117/ contains report.json, before.dump, http-acceptance.json and inference-acceptance.json. The backup contains synthetic application records and stays out of Git. Authentication test evidence: ml/outputs/sprint3-postgres/20261211011508/.

## Remaining checks

Representative student, advisor and admin workflows were visually reviewed in Chrome. The candidate snapshot clock is explicitly pinned to 2027-02-16 (synthetic course day 28 in UTC). This is a demonstration clock, not the actual date.

Corrections: accurate zero-document context and live-passage labels; advisor-directed check-in wording; historical approval checks identified as submission-time checks with availability caveat; unconfigured email status now Off. Admin email status and knowledge summary were visually rechecked after the fixes. Student/advisor wording changes passed the frontend build but still need a final visual spot-check.

Repeat validation: all 179 active enrollments scored through the frozen model with an explicit as_of_day == 28 assertion; 13 frontend tests passed and production build succeeded; 27 focused backend tests passed. The build retains a non-blocking bundle-size warning. The first focused run caught the old test expecting Healthy for unconfigured SMTP; that assertion was corrected and the repeat passed.

These checks validate software behavior, not predictive accuracy on synthetic students. External email/calendar delivery and live Gemini remain unverified. No approval decisions or policy approvals were submitted during visual review.

A live Gemini check is also pending. Automatic approval review rejected enabling it because candidate academic context could be sent to Google without dataset-specific authorization. No external AI calls were made during this rehearsal. An explicit decision is required before that test.

No commits, pushes, merges, PRs or shared database changes were made. The migration is guarded for local disposable candidate databases and is not yet a general production migration tool.


Final repeat after the February 16 clock restart: 923 HTTP GETs passed, covering 100 student sign-ins, four advisors with 25 distinct advisees each, 100 student records and 800 enrollments, including assignment/role isolation. Evidence: http-acceptance.json. Chrome became minimized before the final student/advisor wording spot-check; that visual check remains pending. No records were regenerated.


Final Chrome spot-check completed: advisor approval history labels, advisor assistant empty-document context, actual Santos course inference and check-in guidance, student dashboard credit/graduation estimate, and student assistant context. A punctuation encoding issue in the advisor check-in sentence was corrected to plain ASCII wording. No approval decisions, document approvals or external AI calls were submitted. This is representative visual coverage; population coverage is supplied by the separate 923 HTTP checks.


## Authorized live Gemini verification

The user explicitly authorized Santos's synthetic academic context to Google Gemini. The scoped service check ran with a read-only PostgreSQL transaction and the existing private key loaded in memory from the Sprint 3 workspace; no key was copied into this checkout or printed. No conversation history was sent. Schedule access was disabled for this check.

Three initial service-path checks returned Gemini answers: degree progress, missing CS999 grade (acknowledged missing), and missing repeat-grade policy (advisor handoff without invented policy). The first progress answer ambiguously described nine unearned credits without clearly identifying six additional credits after the current three. The degree-audit tool now exposes both credit gaps explicitly and its prompt distinguishes them. A repeated live progress answer correctly stated 21 earned, 3 current, 9 not yet earned including current courses, and 6 additional after current courses are passed. Graduation remained December 2027 with its credit-pace assumptions. These are observed outputs, not a guarantee of every future generative response.

Evidence: ml/outputs/candidate-gemini/20261211030112/report.json and 20261211030221/report.json (ignored). Focused AI regression: 15 passed, ml/outputs/sprint3-postgres/20261211030152/. The scoped checker tools/check_candidate_gemini.py defaults to no external call and requires --live. It is a local-machine verification helper with fixed reviewed checkout/database paths, not a portable deployment tool.

The browser candidate server still blanks provider keys. This check verifies the actual Gemini answer service, not an HTTP/browser conversation with Gemini. Email, Google Calendar and Outlook remain disabled and unconfigured; external delivery is not verified. No database writes, model retraining, commits or pushes were performed by this check.


Authorized browser/API Gemini test completed: Santos submitted a degree-progress question and missing-CS999 follow-up through Chrome. Both persisted assistant messages have engine Gemini. The response correctly distinguished 21 earned credits, 3 current credits and 6 additional after passing current courses; CS999 was acknowledged missing. Refresh and reopening the conversation preserved both replies. Quota changed from 17 to 15. Only the disposable clone gained the four conversation messages. Evidence: ml/outputs/candidate-gemini/browser-acceptance.json. The candidate backend was then restarted without provider keys and authenticated context confirmed Rules. No plan approval, email or calendar operation was submitted.
