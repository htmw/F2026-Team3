# AcadMate Remaining Testing Results

Tester: Pragnan Chintu
Branch: test/acadmate-remaining-testing
Baseline commit: 554883a
Testing period: December 2026
Environment: Local Mac, Safari, PostgreSQL, Mailpit

## Verified manual checks

- Created student, advisor and admin accounts.
- Confirmed advisor/admin roles and access to their respective screens.
- Duplicate email rejected with an existing-account message.
- Temporary-password sign-in required a password change.
- Reusing the temporary password as the new password was rejected.
- New password worked; temporary password failed afterward.
- Admin password reset generated a new temporary password.
- Existing student session lost access after admin password reset.
- Advisor assignment persisted after refresh and appeared in the assigned advisor's list.
- Intervention creation and Open -> In progress -> Done status changes persisted.
- Blank intervention title did not create a record.
- Unassigned advisor could neither read nor update the student's interventions: HTTP 403.
- Amara's degree progress matched database records: 21/36 credits, 15 remaining, 58%.
- Requirement groups matched: Foundation 6/6, Core 12/12, Electives 3/15, Capstone 0/3.
- In-progress courses were excluded from earned credits.
- New student showed 0/36 credits, 36 remaining and 0% completion.
- Knowledge upload: empty body rejected with 422; over 5 MB rejected with 400.
- Unsupported content type created a failed document with zero chunks and an error.
- Valid text upload created a ready document with one chunk; retrieval persisted.
- Student/advisor knowledge-list and upload access denied with 403.
- Signed-out knowledge upload denied with 401.
- After enabling SMTP, Mailpit captured test, password-reset and account-creation emails.
- Reset and account-creation emails had matching temporary passwords and expected login links.

## Automated verification

- Degree progress: 9 passed in 1.83 seconds.
- Authentication and admin users: 66 passed in 21.73 seconds.
- Knowledge document workflow: 1 passed in 1.14 seconds.
  This test uses DATABASE_URL and overrides admin authentication.
  It attempts to remove its test document afterward.
- Frontend production build passed.
- Loader syntax compilation and git diff --check passed.
  These checks do not establish that the loader works.

## Observations requiring review

- Blank/invalid account inputs produced no visible validation feedback.
  Button-disabled behavior was not confirmed.
- Blank intervention title produced no visible validation feedback.
- Revoked student session showed "Sign in to continue" within the student layout.
- Frontend JavaScript bundle was 576.33 kB, triggering the 500 kB warning.

## Blocked and pending

- Academic Risk prediction testing is blocked.
- Demo initially disabled; separate acadmate_risk_demo_sprint2 database created.
- Loader exposed schema/default and missing-CSV compatibility problems.
- Local loader changes remain unverified: latest load failed because advisor 201
  references user 2, absent from synthetic users.csv.
- Referenced dataset integration/reference files were absent from this checkout.
- Do not describe the loader changes as a completed fix.
- Full current backend regression suite has not been run in this session.
- Successful Google OAuth and external SMTP authentication/TLS remain untested.

## Test data and configuration

- Local test accounts created for student, advisor, admin and mail-delivery checks.
- Local intervention ID 1 completed for test student ID 107.
- Knowledge document ID 1: unsupported test, failed.
- Knowledge document ID 2: valid text test, ready.
- SMTP connected to local Mailpit at 127.0.0.1:1025 with TLS disabled.
- No passwords or credentials are included in this report.
