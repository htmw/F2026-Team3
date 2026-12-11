# Gemini integration reconciliation

Reviewed Lyno's `origin/Adding_GeminiAI` at `00a3330` (four commits dated November 20) against the isolated Sprint 3 workspace based on `554883a`. No merge, cherry-pick, commit or push was performed.

## Combined design

Adopted Lyno's shared `services.ai.tools` interface: `Toolbox`, `build`, `instructions`, `question`, and `payload`. The canonical implementation delegates to the enhanced Sprint 3 `advisor_tools.build_tools`, preserving source switches, approved guidance citations, shared support history, student-scoped tools, graduation assumptions and validated course proposals. Both adapters use the shared payload. The retained Claude adapter now uses the same builder and prompt instead of duplicated nested tools; Gemini remains the active configured provider.

Kept the Sprint 3 Gemini transport: explicit server-side dispatch, strict argument schemas, four model rounds, twelve total tool calls, bounded output, timeout and retry limits, thought signatures, finish-status checks and refusal of ungrounded answers. Lyno's SDK automatic-call loop was not substituted for these tested boundaries. His engine-options/UI changes overlap with our existing Gemini settings; they were reviewed rather than blindly copied. Our existing legacy Claude-to-Gemini setting normalization remains intentional for the selected provider.

Advisor concern drafts, private editing, preview and explicit sharing remain unchanged. No database migration, source dataset or frozen model changes are part of this reconciliation.

## Validation

Cross-provider tests verify preservation of sources, citations and course-plan payloads; shared grounding and human-review instructions; and the retained Claude adapter through a fake provider. Existing Gemini tests cover actual dispatch, argument injection, signatures, usage, round limits and safe fallback. Frontend: 10 tests passed and production build passed (existing 500 kB bundle warning). Isolated shared-tool/Gemini tests: 10 passed, 2 subtests passed. Full backend regression results are recorded below when complete.

Original edited adapters/builders are preserved under ignored `ml/outputs/reconciliation-backups/20261201192601/`. No credentials are included. Live Claude behavior is not claimed as validated; the configured product provider remains Gemini. Browser visual review remains separate from automated checks.


Final regression: **461 passed, 11 skipped, 17 subtests passed**, exit 0, 349.42 seconds. Fresh isolated database: `acadmate_sprint3_regression_20261201192604_test`; ignored evidence under `ml/outputs/sprint3-postgres/20261201192604/`. Three new shared-interface tests were added after that run collected its tests; all three passed in the separate final adapter run (10 passed, 2 subtests passed, including the existing Gemini cases). Skipped gates remain unverified.

Live Gemini checks passed for degree requirements and validated course proposals (`ml/outputs/sprint3-gemini/20261201193015/usefulness-evaluation.json`) and the two supported concern drafts (`ml/outputs/sprint3-gemini/20261201192929/concern-drafts.json`). The incomplete-coverage case returned 409 without invoking Gemini. These helpers enforced read-only transactions against the existing isolated synthetic clone; they did not modify shared records or retrain models.
