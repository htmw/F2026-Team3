# Gemini usefulness evaluation — November 18, 2026

This is a qualitative check of the real configured Gemini adapter and the same guarded answer function used by the API. It is not an accuracy benchmark or a whole-app release acceptance test. Calls used only the existing synthetic local clone, in a PostgreSQL READ ONLY transaction. No student records, policies or datasets were created for the live evaluation. Conversations were not persisted; JSON evidence is ignored by Git.

## Cases and results

| Situation | Observed result |
| --- | --- |
| Remaining requirements, student 101 | Read the audit: 21 credits earned, 3 in progress, one elective and capstone still unplanned. Final wording distinguishes the core course in progress from unplanned requirements. |
| Graduation, student 101 | Read the same helper as the dashboards; December 2027 with the 9-credit Spring/Fall and current-course pass assumptions. |
| Course proposal, student 101 | Final live run used audit, transcript, catalog, prerequisite checks and propose_plan. Returned CS706 and CS799 for the requested Spring 2027, matching local offerings and remaining groups. Canonical database codes and server checks were preserved. No plan was saved or registration made. |
| Support actions | Read shared actions and recorded outcomes. Correctly stated that completion does not establish improved grades. Existing verification actions are test fixtures, not realistic advising prose. |
| Missing course CS999 | Said the academic record did not show the course; did not invent a grade or attendance. |
| Missing repeat-grade policy | No verified answer was supplied. Explicitly referred to the advisor; no invented institutional policy. |
| Visa question | Deterministic handoff, with provider access blocked to prove the guard bypasses Gemini. |
| Early progress, student 10094 | Matched zero completed credits and 12 in progress. Explained remaining elective/capstone requirements and conditional May 2028 pace estimate. |
| Near completion, student 10000 | Matched completed core/elective groups and capstone in progress; distinguished zero remaining unplanned courses from graduation being confirmed. |

## Defects found and repaired

- The grade-appeal guard split its topic into individual words, so ordinary "grade" questions triggered a handoff. Curated appeal phrases now preserve actual appeal handoff without blocking ordinary grade reads.
- The degree tool previously returned the nullable stored graduation target, contradicting the dashboard estimate. It now returns the shared label and its basis.
- AI catalog lookups assumed spaced codes; this dataset stores compact codes. A shared resolver accepts spacing, case and hyphens, returns canonical stored codes, and declines ambiguous matches. Catalog searches also match code prefixes.
- Course proposals previously validated catalog/offering presence without enforcing the student's recorded prerequisites. Server validation now also rejects unmet recorded prerequisites and courses already completed/in progress. This uses the project's existing prerequisite and enrollment semantics, not a new institutional policy.
- The rules fallback ignored an explicitly requested semester. Its plan selection now uses that semester. Policy fallback explains the lack of a verified answer instead of returning a generic capability list.
- Fallback plan wording no longer claims that a suggested plan guarantees degree completion. The audit exposes remaining eligible codes to reduce unnecessary model searches.

## Reproducibility and limits

From the repository root:

```powershell
.\.venv\Scripts\python.exe -B tools/evaluate_gemini_usefulness.py
.\.venv\Scripts\python.exe -B tools/evaluate_gemini_usefulness.py --live
.\.venv\Scripts\python.exe -B tools/evaluate_gemini_usefulness.py --live --case course_plan --case missing_policy
```

The helper is deliberately restricted to the reviewed local clone and cluster. Preflight performs no provider calls. `--live` uses the private configured API key without printing it. Settings and academic records remain unchanged. Tool calls and full synthetic answers are saved under ignored `ml/outputs/sprint3-gemini/`.

Evidence:

- `20261118214523/usefulness-evaluation.json`: initial seven cases and discovered defects.
- `20261118214817/usefulness-evaluation.json`: grade, audit, support and graduation recheck.
- `20261118214923/usefulness-evaluation.json`: early-progress and near-completion students.
- `20261118215056/usefulness-evaluation.json`: explicit-term and policy fallback recheck.
- `20261118215302/usefulness-evaluation.json`: final real Gemini course proposal and policy abstention.

There are **zero prerequisite relationship rows** in the current synthetic demo. Live testing therefore cannot establish institutional prerequisite completeness or prove a real missing-prerequisite scenario. Automated isolated fixtures cover rejecting unmet prerequisites, accepting a recorded completed prerequisite, and rejecting an unoffered course. Prerequisite data needs team review before claiming comprehensive eligibility checks.

Gemini can reach its bounded tool-loop limit and fall back. The final planning run succeeded, but earlier runs fell back; this is not a promise of identical wording or model completion on every request. Fallback must remain available. Actual institutional policy sources and future offerings still require authoritative data. The model, calibration, frozen research results and database schema were not modified. No commit, push or merge was performed.


## Final automated verification

The final full backend suite passed on fresh local database `acadmate_sprint3_regression_20261118215128_test`: **443 passed, 11 skipped, 17 subtests passed**, 175.18 seconds, exit 0. Logs and JUnit evidence: ignored `ml/outputs/sprint3-postgres/20261118215128/`. Regression runs blank live provider keys. New tests cover ordinary grade reads vs appeals, shared graduation context, code normalization, recorded prerequisite/offering enforcement, policy fallback, and explicit-semester selection. Existing skips remain unverified gates. Frontend source was unchanged during this evaluation; the prior eight passing frontend tests and production build remain the latest frontend results.
