# Gemini setup for Sprint 3

Gemini is now the active conversational provider. This guide supersedes the Claude setup steps in earlier checkpoint documents. The frozen OULAD risk model, feature hashes, calibration and SHAP calculations are unchanged.

## Local configuration

Create a Gemini API key in https://aistudio.google.com/apikey and check the project's free-tier model access/quota. Save the key privately in `backend/.env`:

```dotenv
GEMINI_API_KEY=<your locally managed key>
GEMINI_MODEL=gemini-3.5-flash-lite
ACADMATE_AI_SUPPORT_ENABLED=true
ACADMATE_AI_GUIDANCE_ENABLED=true
```

Do not reuse an Anthropic key, put the key in frontend variables, commit it or paste it into chat. The local environment file is ignored. Google currently lists Flash-Lite free-tier input/output pricing, but account eligibility, quotas and model availability still need verification in the actual project. Free-tier content may be used for product improvement: this MVP uses synthetic records and explicitly reviewed demonstration guidance only.

Official sources checked November 18, 2026:

- https://ai.google.dev/gemini-api/docs/pricing
- https://googleapis.github.io/python-genai/

## Python environment

An isolated `.venv` now exists in this Sprint 3 checkout, leaving the Sprint 2 environment unchanged. The official `google-genai==3.5.0` SDK is pinned. Install/reproduce with:

```powershell
cd C:\Users\nhesv\Documents\AcadMate-Team-Sprint3
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-research-demo.txt
.\.venv\Scripts\python.exe -m pip check
```

Conflicting duplicate SQLAlchemy/psycopg/tzdata pins in the older demo requirements were removed in favor of the main backend pins; frozen ML/SHAP requirements remain aligned. The legacy Claude adapter/dependency is retained for historical reference, but serving does not import or call it. No Anthropic account or key is needed for the active app.

## Verification

```powershell
.\.venv\Scripts\python.exe -B tools/check_gemini_setup.py
# Explicitly sends a synthetic greeting, without database data:
.\.venv\Scripts\python.exe -B tools/check_gemini_setup.py --live
# Explicitly tests synthetic student conversations in the guarded local test clone:
.\.venv\Scripts\python.exe -B tools/verify_gemini_conversations.py --live
```

The conversation verifier rejects non-loopback or unapproved database names. Its live mode creates only labeled synthetic guide/support fixtures, verifies real cookie login, requires actual Gemini tool use and persisted conversation/source evidence, checks sensitive-topic handoff and injects a provider failure to check fallback. It restores AI settings afterward. It may initialize missing guidance tables only inside that disposable clone. It does not approve real institutional policy or access shared/Neon data.

## Application startup

The current local backend configuration points to the previously verified disposable PostgreSQL clone. Keep its migration prerequisite in mind before selecting another database.

```powershell
# Terminal 1, repository root:
.\.venv\Scripts\python.exe -m uvicorn main:app --app-dir backend --port 8011
# Terminal 2, repository root:
npm.cmd --prefix frontend run dev
```

The ignored `frontend/.env.local` should set `VITE_API_URL=/api/v1` and `API_PROXY_TARGET=http://localhost:8011`. Use the Vite URL it prints. Stop/restart the backend after changing the key. Never share the local environment files or turn a testing URL into a shared deployment implicitly.

## Preserved behavior

- The source/tool builder is provider-independent and still closes over the authenticated student's identity. Private notes and other students' records are excluded.
- Effective source flags and plan-suggestion settings restrict tools before they reach Gemini. Unknown tools and extra identity arguments are rejected server-side.
- Tool results retain normal course-plan validation and server-verified guidance citations. Original model contents, including function-call thought signatures, survive the round trip.
- Calls are bounded to four rounds, twelve total function calls and 1,024 output tokens per round, with a 15-second per-request timeout and no automatic retry loop. These are cost/latency bounds, not a guarantee of free quota availability.
- Quota errors, timeouts, refusals, incomplete output, unsupported no-tool answers and exhausted tool budgets fall back to existing deterministic rules. Sensitive topics bypass the provider.
- New settings/API/UI use Gemini and geminiAvailable. Saved engine=Claude configuration is normalized to Gemini when read, without rewriting old conversations or changing the database schema.
- The assistant has no tool that changes approvals, support status, grades or risk probabilities. A proposed plan remains a suggestion for review.

## Actual verification checkpoint

- New isolated environment installed successfully; pip check passed and the aligned demo requirements resolved successfully in dry-run.
- Full backend pytest in a new guarded local database: **424 passed, 11 skipped, 17 subtests passed**, 139.40 seconds. The eleven skips remain older opt-in risk-database scenarios. Real frozen-artifact smoke is included.
- Gemini-specific transport tests: seven passed, including validated function dispatch, identity injection rejection, signature retention, bounded loops, no-evidence fallback, quota/timeout handling and legacy-setting normalization.
- Support/approved-guidance suite: ten passed with Gemini transport responses substituted and real server tools executed.
- These overlapping test scopes are not additive. Frontend workflow/source-display tests and production build are reported in SPRINT3_PROGRESS.md.

Live verification update (November 18): the private key is now configured. The standalone synthetic connectivity request and both live conversation cases passed with gemini-3.5-flash-lite. Actual support-tool invocation, persisted messages and a verified citation to the labeled synthetic guide were checked. Sensitive-topic handoff bypassed the provider; an injected provider failure used the existing Rules fallback. Generated answers were reviewed and accurately described the observed support workflow without claiming grade improvement.

Evidence: ml/outputs/sprint3-gemini/20261118211744/live-conversations.json (ignored). The test used only acadmate_sprint3_followup_20261118183805_test, initialized missing guidance tables there, and restored the clone's prior AI settings afterward. Synthetic verification actions and conversations remain in that test clone and can appear in its UI. No real academic policy, external delivery, shared deployment or institutional predictive accuracy is established by these checks. No commit, push or merge was performed.
