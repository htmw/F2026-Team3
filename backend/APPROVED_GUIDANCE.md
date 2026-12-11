# Approved academic guidance

Administrators can manage guidance under AI settings, in Academic guidance sources. Paste authorized plain text, supply a document title, and upload for review. Plain UTF-8 text only is currently supported; PDF, Word and vector retrieval are outside this implementation. Uploading and processing do not approve a source.

Select the document and inspect its full processed preview. Enter the version and effective date range, confirm authorization, and select Approve reviewed version. Approval records the reviewed file checksum and processed-chunk checksum using the existing SystemSetting table. Revoke approval removes it from subsequent retrieval. A saved approval is not necessarily active: effective dates, processing status and content checks are evaluated for each search. No new institutional policies or schema migrations were introduced.

## API and access

Existing upload/list/detail and approval/revocation endpoints remain. New GET `/api/v1/admin/knowledge/{document_id}/review` provides document title/status, checksum, processed chunks and approval metadata to authenticated admins only. Students and advisors receive 403; anonymous users receive 401. Original document content is not exposed through this route to students. Browser preview treats uploaded text as plain escaped text.

`ACADMATE_AI_GUIDANCE_ENABLED=true` enables the approved-guidance tool. Current policy questions require an approved-source preflight; no source means advisor referral without an LLM call. Gemini must actually return retrieved citations matching current approved excerpts. Absent, fabricated or altered citations cause safe fallback. Retrieval uses bounded keyword overlap, not semantic/vector search. A relevant source may be missed and safely referred; some relevant chunks from a different query may be rejected by the conservative current-question check. Existing conversations retain historical citations; revocation affects new answers and does not rewrite past messages.

This verifies source provenance, not the truth of every generated sentence. Lexical retrieval and validated citations cannot establish semantic entailment or eliminate prompt injection. The prompt treats source text as untrusted evidence. Institutional correctness still requires authorized source selection/review and human judgment; do not approve synthetic demonstration material as actual university policy.

## Validation

Full backend regression: **467 passed, 11 skipped, 17 subtests passed**, exit 0, 97.33 seconds. Evidence under ignored `ml/outputs/sprint3-postgres/20261209234910/`. A final upload-to-revocation test was added after full-run collection and passed in the separate final isolated suite: **13 tests passed** via unittest discovery of `test_followup_llm.py`. It uses ephemeral SQLite and a fake Gemini transport, exercising actual API upload, processing, preview, checksum approval, retrieval, citation payload and revocation. No external provider call or real policy was used for that fixture.

Frontend: **12 tests passed** and production build passed, retaining the existing >500 kB bundle warning. The new rendered-source test checks explicit review confirmation, version/date requirements, server checksum transport, escaped source text and revocation. Admin browser visual review and an authorized real-source/live-provider acceptance test remain pending. No Neon changes, commits, pushes, model changes or shared policy approvals.


## December 10 browser and live-provider acceptance

Verified the admin AI settings guidance panel in Chrome against the isolated clean local clone. Uploaded the explicitly fictional document "Fictional demo tutoring guide - NOT university policy" as document 2; it remained unapproved until its text was previewed, version demo-v1 and effective-from 2027-02-01 were entered, and review confirmation was selected. The demo calendar remains pinned to 2027-02-16.

Using the admin's unsaved test box, real Gemini answered the fictional tutoring question with the exact title/version and exact source excerpt, explicitly stating that it was not university policy. Revoking document 2 changed its status to not approved. Repeating the same question returned a rule-based advisor referral without a citation. The fictional source remains uploaded but its approval was revoked after testing. This tests software behavior only; no actual institutional policy was approved.

The existing demo admin email admin@example.invalid failed the EmailStr sign-in validator. Changed that one account email to acadmate.admin@example.com in the clean local clone only; its password, role and permissions remain unchanged. Original CSV/source verification database untouched. Admin browser layout was readable; approval and revocation messages, disabled approval before confirmation, preview and citations were visible. No commits, pushes or Neon changes.
