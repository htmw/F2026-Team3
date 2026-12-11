> November 18 provider update: the active assistant now uses Gemini. Follow GEMINI_SETUP.md for current key, setup and live-test commands. Claude-specific steps below are retained as historical implementation context.

# Support follow-up and Claude setup

Sprint 3 implementation, November 18, 2026. Branch: `feature/sprint3-risk-integration`.

## Database rollout prerequisite

The updated `AcademicIntervention` mapping adds five nullable fields: outcome, closed_at, reminded_due_date, reminded_at and reminded_advisor_id. Review `migrations/proposed/002_support_followup.sql` before deploying this backend to an existing database. The migration has been tested only in a disposable local PostgreSQL copy. It has **not** been applied to Neon, shared infrastructure or the working demo. See POSTGRES_FOLLOWUP_VALIDATION.md. Running the new ORM against an old intervention table without the migration will fail. Do not run the shared reset/seed scripts to add these columns.

Use a separate disposable local database to verify the migration and rollback/recovery process first. Existing completed actions stay valid with a null outcome; no historical outcome or timestamp is invented. New completion requests must contain a nonblank outcome. Migration rollback/repetition, reminder locking and full backend regression now have isolated PostgreSQL evidence; shared rollout and deployment acceptance remain pending.

## Advisor and student workflow

An assigned advisor starts a support action, follows up, then selects Mark completed. The advisor records what happened in a field explicitly visible to the student. The outcome is saved with a closure timestamp and displayed in both views. Completion is an activity record, not proof of improved grades or a causal intervention benefit.

PATCH `/api/v1/advisor/interventions/{id}` accepts `status: done` plus `outcome`, limited to 2,000 characters. The existing transition open → in_progress → done remains. Outcomes can be corrected after closure, with an audit entry. Private notes remain a separate model and are never supplied to the student's AI tool.

## Daily reminders

The existing reminder runner now includes support actions due tomorrow, today or overdue, in the configured school time zone:

```powershell
python backend/scripts/send_reminders.py
```

Run only against an explicitly selected, reviewed environment. This command reads and writes the configured database and posts internal Acadmate notices. It was run twice only in the disposable verification clone; the second run produced no new notices. It was not run against a working or shared application database. The code does not call SMTP or calendars.

It notifies the student and current assigned advisor, skips completed/undated/future/inactive/unassigned records, and stores delivery markers in the same transaction as the notices. Repeated runs for the same due-date/advisor context do not duplicate notices. Rescheduling or reassignment establishes a new context. Concurrent workers use PostgreSQL row locks with SKIP LOCKED; actual concurrency and partial-delivery rollback checks passed in the disposable PostgreSQL copy. A daily scheduler must invoke this command in deployment. No scheduled task/cron job was registered in this checkpoint.

## Claude integration

The existing Anthropic client, conversation API, topic guard and rules fallback are preserved. The implementation follows the existing Python tool-runner pattern documented at https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-runner.

Configure these values **locally** in `backend/.env`; never put the API key in Git, chat, screenshots or a handoff archive:

```dotenv
ANTHROPIC_API_KEY=<your locally managed key>
ACADMATE_AI_SUPPORT_ENABLED=true
ACADMATE_AI_GUIDANCE_ENABLED=true
```

The new tools default to off. Support access also requires the effective degree-audit source to remain enabled. Existing catalog/audit/grade/schedule tools now respect their effective source flags, and course-plan proposals require their feature to be enabled. The tools receive no student-ID argument: the server closes over the authenticated student's identity.

- `get_support_actions`: returns only that student's shared actions, next steps, due dates, statuses and recorded outcomes. It cannot create/edit actions, approve plans, modify grades or generate probabilities.
- `search_approved_guidance`: searches a small, explicitly approved student guidance corpus and returns bounded source excerpts with document/version/hash/chunk provenance. The model cannot approve, revoke or select a different audience.

Sensitive topics still hand off before calling Claude. Provider exceptions preserve the rules fallback. Explicit policy/handbook/regulation questions with no matching approved evidence receive a deterministic unavailable-guidance response without a provider call. This is a bounded lexical retrieval implementation, not a claim of semantic search or that every generated statement has been independently verified.

The frozen OULAD prediction and SHAP pipelines are separate and unchanged. Claude does not replace their calculations or invent missing observations.

## Approved guidance

Uploading and processing a document does **not** approve it. The admin-only approval endpoint is:

POST `/api/v1/admin/knowledge/{document_id}/approval`

Example request structure (use the actual reviewed document hash, not a fabricated value):

```json
{"version":"reviewed-version","sha256":"<64 lowercase hex characters>","effectiveFrom":"2026-11-18","effectiveUntil":null}
```

Compute the hash of the reviewed original with `Get-FileHash -Algorithm SHA256 -LiteralPath <path>`. Store actual institution-approved material only after the responsible owner reviews its scope. Approval is admin workflow metadata in existing system_settings, not a digital signature or proof of institutional authorization.

DELETE the same approval endpoint to revoke a source. Each retrieval rechecks approval dates, audience, original-file checksum and chunk checksum. Unapproved, expired, future-dated, changed or revoked sources are excluded. Test-only guide text has not been installed as institutional policy. The current parser supports UTF-8 text/plain; PDF/Word ingestion and an admin approval screen remain separate work.

Source excerpts are stored with the reply and shown as escaped plain text in a collapsible Source excerpts section. They identify retrieved evidence, not a guarantee that an LLM's full answer is entailed. No arbitrary document links or HTML are generated. Historical reply excerpts remain historical after revocation; new retrieval excludes the revoked source.

## Configuration and live smoke commands

From the checkout root with the established backend dependencies:

```powershell
python tools/check_claude_setup.py
# Only after configuring a permitted key locally:
python tools/check_claude_setup.py --live
```

The first command is offline and reports only configuration presence. The second explicitly sends a short synthetic greeting, without database or student data, to verify provider connectivity. It does not prove end-to-end tool execution. Follow with a synthetic student conversation in the isolated app to verify actual tool use and fallback. The live command was not run here: the new checkout has no configured Claude key.

## Verification boundaries

The isolated backend tests cover closure validation, persistence, student isolation, internal notices/audits, reminder deduplication/reassignment, approved/revoked/tampered/dated sources, admin authorization, scoped Claude tools, serialized source evidence, topic guard and fallback. Provider responses are mocked; no API key, LLM request, shared database connection or model retraining was used.

Frontend tests cover required outcome entry, both roles' displayed result and escaped source excerpts, in addition to the earlier support workflow checks. The production build passes with the existing large-bundle warning. See POSTGRES_FOLLOWUP_VALIDATION.md for completed PostgreSQL regression and daily-job checks. Real-browser visual review, deployment scheduling, live Claude tool execution and release acceptance remain outstanding.
