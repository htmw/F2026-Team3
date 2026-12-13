# Manual UI verification on Mac Safari

Testing dates: December 11–12, 2026
Code includes AI credit fix commit 41bbd2e.
Results combine screenshots and tester confirmations.

## Environments

Initial portal: frontend 5174, backend 8010, local acadmate database.
Knowledge migration and AI retest: frontend 5175, backend 8011,
local acadmate_candidate_upgrade_mac_test database.

These are different databases; results must not be treated as verification
of one fully upgraded application environment.

## Student checks passed

- Dashboard and My courses loaded after the alert-schema migration.
- Completed courses: 7 courses, 21 credits, cumulative GPA 3.73.
- Dashboard matched GPA 3.73 and 21 earned credits, with 9 in progress.
- Degree plan totals: 21/36 credits, 58% completion, 15 remaining.
- Current and planned courses displayed; roadmap horizontal scrolling worked.
- Assignment status filters and search, including empty results and reset.
- Schedule navigation and Today.
- Event title/time validation and Cancel.
- Event creation, persistence after refresh, and deletion.
- Existing messages loaded after refresh.
- Logout, unauthenticated protected-page redirect, and login.
- AI credit question returned 21 earned credits and 9 in progress,
  sourced from the degree audit after the classifier fix.

## Advisor checks passed

- Advisee list, selection, filters and search.
- Selected student's record opened.
- Support actions loaded after applying 002_support_followup.sql.
- Manual support action creation and persistence.
- In progress and Done status changes persisted.
- Approval request selection and status tabs.
- Meetings page, date-range control, booking form/student list and Cancel.
- Reports loaded; Fall totals matched 4 advisees and 3 needing attention.
- CSV download contained 4 students and 2 pending requests.
- Existing messages, conversation search and refresh.

Meeting creation and meeting-detail checks remain unverified.
Approval/reopen actions were visible in the audit log, but their full
workflow persistence was not independently established in this session.

## Admin checks passed

- Users loaded: 17 total, 9 students, 5 advisors, 3 admins.
- Role filters and search.
- Add user fix: blank name and invalid email produced messages;
  no account was created and total remained 17.
- Advisor selection and displayed details matched the selected row.
- Course catalog loading and search.
- Integrations page/status display and refresh; no live sync verified.
- Audit log loading, filters and refresh confirmed by tester;
  event details and historical actions visible in screenshot.
- AI settings loaded; Gemini selected but not configured, using Rules fallback.

## Knowledge migration and retest

Original acadmate database was not upgraded for knowledge versioning.
Upgrade was rehearsed on a restored local copy.

- Fixed migration abort caused by an existing failed unsupported .bin file.
- First upgrade created 2 versions; repeat created 0.
- Original table-value fingerprints were unchanged.
- Document bytes and the existing passage were preserved.
- Unsupported file remained failed, with zero passages.
- Text file remained ready for processing status and draft for approval.
- Both documents required review; no approvals were granted.
- UI document details, versions, Draft/Failed filters and refresh passed.
- UI showed zero live documents and zero live passages.

## Fix validation

- Add user validation: 13 frontend tests passed; production build passed;
  manual invalid submissions showed feedback without creating accounts.
- Knowledge upgrade: preservation and repeat-run checks passed on clone.
- AI credit classifier: 39 AI/grounding tests passed;
  browser response matched the student's academic records.
- Fixes were pushed on separate branches and submitted for review.
  Merge status is not established by this report.

## Outstanding findings

1. Degree roadmap status badges overlap course names.
2. Assignments "Due in next 10 days" showed 5 while visible unfinished
   items had October due dates and were marked overdue. Investigate date logic.
3. Approval cards showed "Pre-check passed" while details showed zero
   credits, below full-time status, and no attached plan details.
4. Advisor CSV expected_graduation was blank for all rows, while Diego's
   record displayed an estimated December 2028 graduation. Investigate
   whether export should include the calculated estimate.
5. Browser Academic risk blocked: demo flag disabled and no risk tables
   in application database. Separate automated risk/schema tests passed.
6. npm audit reported 3 high-severity package findings involving
   react-router, react-router-dom and vite; updates remain unverified.
7. Node engine compatibility and frontend bundle-size warnings remain.

## Scope limits

This report does not establish live Gemini/Claude operation, external
SMTP/calendar delivery, live integrations, or complete end-to-end coverage.
Earlier regression evidence: 673 passed, 11 skipped, 17 subtests passed;
separate risk/schema checks: 18 passed, no skips.
