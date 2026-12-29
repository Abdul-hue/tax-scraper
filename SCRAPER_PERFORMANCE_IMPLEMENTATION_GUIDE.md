# Scraper Tool: Performance & Concurrency Master Implementation Guide

Status (**updated 2026-12-25**): **consolidated into 7 phases; see Part C (§C) for the plan, the current status and the open decisions. The remaining work is executed in implementation batches: §C.15.**
- Phases 2 and 3 and Phase 4 checkpoints 1–7 are implemented and tested on Windows, and accepted by the user (§C.2, §C.7). Batch 1a and batch 2 (Phase 5's approved items, with Q35) are done on Windows and accepted by the user (§C.15.7, §C.15.8). Batch 3 is done on Windows: its non-Gateway part is accepted by the user, and its three Business Gateway items were implemented afterwards the same day, once the user approved the safe response, and Gateway findings F8 and F9 in a third session (§C.15.9). Nothing is committed or deployed, and nothing has been run on Linux yet.
- **Batch V, Linux verification (2026-12-25): done in WSL2 (Ubuntu 24.04, Python 3.12.3); the Linux verification gate passed (§C.15.10).** Full Linux suite: 1030 passed, 2 skipped (Windows-only), 666 subtests, 0 failed; the same 1032 test IDs as Windows. Three test-only fixes were approved and applied; one uvicorn/Python limitation is recorded (D27).
- Open: Phase 1 steps 3 and 5, Phase 4's deferred items, Q29, Q23, batches 4 and 6 (§C.15). **Batch 3 (2026-12-24): done on Windows. The non-Gateway part is accepted; Business Gateway 3b-S, 3b-3, 3b-2, F8, F9 and F10 (stored-result failures) are implemented with `transport`/`unknown` and were accepted by the user on 2026-12-25 (§C.15.9). Batch 3 is accepted in full. The Gateway safety work is closed: reopen it only on new evidence or a regression.**
- Full Windows suite (latest, 2026-12-25, re-run after batch V's three test fixes): 1028 passed, 4 skipped (Linux-only), 666 subtests. Full Linux suite (2026-12-25): 1030 passed, 2 skipped (Windows-only), 666 subtests.
- **Batch LR-1 (2026-12-25), the user's "Batch 1": F7 fixed on Windows.** The LR portal no longer orders the first of several titles; it stops before the order with an error (§C.15.11). Full Windows suite after it: 1040 passed, 4 skipped (Linux-only), 681 subtests, 0 failed. Linux not re-run. **nginx access log: query strings removed in `nginx.conf` (approved 2026-12-25; not deployed), verified with nginx 1.24 in WSL; the error log still writes them on upstream errors: S2, an open security issue** (§C.15.11).
- **Release-readiness review and LR-1 reconciliation (2026-12-25), the user's "Batch 2" and the next stage** (§C.15.12):
  - Changes, tested on Windows and Linux:
    - `LOG_LEVEL` no longer stops the app;
    - `.env.example` matches the code;
    - README and `API_DOCUMENTATION.md` corrected (HTTP 200 with `error`; EIIR, Mouseprice, child maintenance and `/landregistry/result` added);
    - new `tests/test_release_readiness.py`, which includes an `nginx.conf` access-log check.
  - LR-1 and Batch 2 reconcile with no conflict.
  - **RR1 verified:** `python:3.12-slim` is trixie and the Dockerfile's apt steps resolve there. **Do not pin bookworm**: it would lose `libgbm1`.
  - **Full suites on the reconciled tree:** Windows 1055 passed, 4 skipped (Linux-only), 702 subtests; Linux (WSL2) 1057 passed, 2 skipped (Windows-only), 702 subtests; 0 failed; the same 1059 tests.
  - No code blocker. The operator's read-only pre-deploy checks and the open security items are listed in §C.15.12 section 6.
- **Batch 3 (2026-12-25), the user's "Batch 3": RR3, RR4, RR6 and RR7 done on Windows, verified on Linux** (§C.15.13):
  - RR3: `.dockerignore` leaves out `backend/static/`, every `.env.*` except `backend/.env.example`, `frontend/node_modules/` and `frontend/dist/` (the proxy list is deliberately kept);
  - RR4: no customer inputs or page text in INFO/WARNING/ERROR lines; a random `request_id` on every line of a request (job threads included); the request's inputs masked as `***` (`app/core/log_privacy.py`);
  - RR6: the five IDU whole-number settings are validated in one place; an invalid value gives the default and one error naming the variable, never the value; the IDU modules always import;
  - RR7: `deploy.sh` is marked obsolete and unsafe and stops at its first command (never run); README documents the manual deployment;
  - **Full suites:** Windows 1096 passed, 4 skipped (Linux-only); Linux (WSL2) 1098 passed, 2 skipped (Windows-only); 909 subtests each; 0 failed; the same 1100 tests. Not committed, pushed or deployed.
- **Batch 4 (2026-12-25), the user's "Batch 4": Q17 decided against (CAT reads no `truncated`), Q29 shadow measurement added off by default, `job_stats.py` Q17/Q29 reports** (§C.15.14). Built in a separate worktree, integrated into the shared tree in Batch 5.
- **Batch 5 (2026-12-25), the user's "Batch 5": Batch 4 integrated (clean patch, no conflict) and the combined tree verified** (§C.15.15):
  - **Full suites on the integrated tree:** Windows 1128 passed, 4 skipped (Linux-only), 909 subtests, 162 s; Linux (WSL2, pinned venv) 1130 passed, 2 skipped (Windows-only), 909 subtests, 123 s; Linux with today's fresh PyPI resolution (uvicorn 0.58.0) 1130 passed, 2 skipped, 118.6 s; 0 failed; the same 1132 test IDs in all three.
  - A network-guarded Windows run recorded **0** external connection or DNS attempts; no Chromium or uvicorn process left after any run.
  - G1 fixed afterwards (the LR portal error path logs only through the masked logger; §C.15.15 section 10). The Batch 4 worktree was then removed with the user's approval (`git worktree remove --force`, after the archive check; section 10).
  - **Decision: ready with documented operational risks** (§C.15.15 section 8). No code blocker; the operator's pre-deploy checks and the open security items remain. Not committed, pushed or deployed.
- **Server assessment of `192.168.80.52` (2026-12-25; read-only, run by the user)** (§C.15.16): CAT production calls the Scraper Tool on `.52`, a shared host (4 CPUs, 32 GB with swap full, 77 containers), so the existing container stays up and no candidate is built or tested there. The server runs `cef7eae` (image built 2026-12-09); its `Dockerfile`, Compose file, `supervisord.conf` and `requirements.txt` equal the repository; nothing found blocks the candidate. Open: Docker log without rotation (S3), memory headroom (S2), no proxy file (S6). The off-host build environment awaits the user's approval; G5 awaits separate approval.
- **Candidate `scraper-tool:rc-20261225` built and verified on the laptop (WSL2 Docker, 2026-12-25)** (§C.15.17): on the server's exact base image; code identical to the release archive; full suite in the image's runtime **1136 passed, 2 skipped, 909 subtests, 0 failed**; interleaved A/B against a `cef7eae` baseline with identical packages: **CPU the same** (browser path, API, idle, start-up), about +30 MiB RAM, about +1 ms API p50 (RR4), no leak, no orphaned Chromium; sentinel inputs and query strings gone from both logs. Saved as `~/rc-build/artifacts/scraper-tool_rc-20261225.tar.gz` in WSL (SHA-256 `511c6d3d…a659`). No code change. G5 plan written; not executed (needs separate approval).

The history of this document follows.

*Earlier status:* **agreed plan, not yet implemented**. Written 2026-12-23, against `master` at `cef7eae` plus the uncommitted working tree listed in §0.2. **Revised the same day after two technical reviews**: see §11 *Technical Review Changes* for what changed and why (§11.1 first review; §11.4 second review, with the user's decisions Q8–Q11 in §11.3). Where §11 and an older sentence seem to disagree, the revised section text (which §11 points to) is authoritative. **Revised a third time (2026-12-23) after a consistency review against the repository**: see §11.5 for the findings (H1–H4, M1–M8, L1–L10), the user's decisions on them, and where each was applied. Stage 0 was completed the same day (§0.5). **Stage 1 was implemented and tested on Windows the same day** (status block at the end of Stage 1; Linux run pending, §11.6); it is not committed or deployed. **Stage 2 was implemented and tested on Windows the same day** (status block at the end of Stage 2; IDU and Rightmove deferred); it is not committed or deployed. **Stage 3 was implemented and tested on Windows the same day** (status block at the end of Stage 3; Linux pending); it is not committed or deployed. **Stage 4 was implemented and tested on Windows the same day** (status block at the end of Stage 4; Linux pending); it is not committed or deployed. **Section 12 was added on 2026-12-24 at the user's request**: resource management and code optimisation (spend spare RAM to save CPU, and clean the code so it uses less of both), as Stages 15–21 with open questions Q18–Q22. It is a plan only and is not implemented.

This is the **single source of truth** for the performance, concurrency and hardening work on the Scraper Tool. A Claude Code session (or a developer) implementing any part of it must follow this document. Do not reconstruct earlier discussions. Everything needed is here.

**How this document is organised (since 2026-12-24).** **Part C, directly below, is the plan to execute**: 7 consolidated phases, current status, decisions still needed and the final checklist. **§C.15 says how the remaining work is executed (implementation batches).** Sections §0–§12 and Appendix A are the **detailed technical specification and history**: the architecture (§2), the original stage specifications with their completion records (§4, §12), the testing strategy (§6), risks (§8), deferred items (§9) and the review history (§11). A phase step that says "spec: Stage 8" means: implement what §4 Stage 8 specifies, in the order and with the corrections Part C gives.

---

## C. Consolidated implementation plan (2026-12-24): read this first

### C.1 Why the stages were consolidated

- The plan had grown to **22 numbered stages (0–21)**, plus 15 lettered sub-stages (11a–11g, 12b, 16a–16g) and Stage 13 split one scraper at a time. About **40 implementation sessions** remained after Stage 5, at roughly 30 minutes each. Each session also ran the full suite, which now takes about **106 s** on the laptop (it took 5 s at the baseline), and wrote its own status block.
- Many of those stages apply **one mechanism to different routes**. Stages 6, 7, 9 and the admission part of 10 all replace `run_in_executor(None, …)` with `run_api_job`/`run_browser_job` and turn `CapacityBusy` into the route's busy result. They share one test harness and one response-compatibility matrix. Doing them separately repeated the same setup four times.
- **Partial wiring protects nothing.** The global browser cap protects CAT and the neighbouring containers only once **every** browser route is under it. With stage-by-stage deployment the server would run for weeks with some routes capped and others not.
- The work is now **7 phases** (§C.4 maps old stages to phases). Work is grouped when it touches the same files, uses the same mechanism and test harness, or needs the same approval. Three things are deliberately **kept apart**:
  - the IDU path (OTP and session risk, and feature A's uncommitted files): Phase 3;
  - the paid LR Business Gateway ordering change (11g): its own step inside Phase 4, skippable on its own;
  - everything that needs live runs or measurements (Stage 13, and Stages 16b, 16f and 17–20): Phase 6, opt-in per item, each with a go/no-go test.
- **Estimated effort:** about 9 core sessions (Phase 1: 1, including the WSL2 run once a distribution is approved; Phases 2–4: about 2 each; Phase 5: 1; Phase 7: 1), plus one session for each Phase 6 item that passes its gate. **7 phases does not mean 7 mandatory sessions**, and Phase 6 may end with no session at all if no item passes its gate.
- **Unchanged by the consolidation:**
  - the agreed architecture (§2);
  - every design decision recorded in §11 (Q8–Q11, H1–H4, M1–M8, L1–L10);
  - the constraints in §C.3;
  - the detailed specifications in §4 and §12, except where §C.8 corrects them.

### C.2 Current status (verified 2026-12-24 against the working tree, not copied from older notes)

| Old stage | Work | State | Tested on Windows | Linux | Committed / deployed |
|---|---|---|---|---|---|
| 0 | Baseline | **Done** (§0.5) | 310 passed, 19 subtests | – | – |
| 1 | Secrets out of logs and image; access-log filter; redaction | **Implemented** | 21 tests | **Passed** (WSL2, 2026-12-25, §C.15.10) | No / No |
| 2 | Unique evidence filenames | **Implemented**, except IDU and Rightmove (deferred by the user) | 29 tests | Not run (pure Python) | No / No |
| 3 | IMAP socket timeout | **Implemented** | 29 tests | **Passed** (WSL2, 2026-12-25, §C.15.10) | No / No |
| 4 | Request timing line; `tools/job_stats.py` | **Implemented** | 61 tests | **Passed** (WSL2, 2026-12-25, §C.15.10) | No / No |
| 5 | `concurrency.py`, `locks.py`, `atomic.py` | **Built; wired in Phase 2** (every route except the IDU browser paths). Linux stop-signal integration test **written** (Phase 1, `tests/test_stop_signal_linux.py`). Phase 2 added a `log_fields` hook to `run_browser_job` (EIIR job line) | 121 tests (+2 Linux-only skipped); stop-signal file: 1 smoke test passed (+2 Linux-only skipped) | **Passed: the M4 gate closed 2026-12-25** (WSL2; `flock`, `/proc` key, SIGKILL release, stop-signal tests; two test-only fixes approved; D27 recorded; §C.15.10) | No / No |
| 6, 7, 9, 10 (steps 1, 5) | **Phase 2**: lifespan, API and provider pools, PropertyData split, quick browser routes, Parkers limiter, LR portal limiter, EIIR admission and job-line fields | **Implemented on Windows 2026-12-24** (checkpoints P2.1–P2.3, not committed). See the Phase 2 status block in §C.7 | 38 tests, 107 subtests (`tests/test_phase2_routes.py`), including the 45-case M1 baseline matrix and 4 spawn-based cross-process tests | **Pending** (deferred by the user to final testing) | No / No |
| 8, 11b (IDU), 11f (IDU), Stage 2 (IDU names) | **Phase 3**: IDU limiter (option A), sync route and `/idu/start` on the pools, guarded result writer, safe cleanup and orphans, shutdown step 3, IDU state-file hardening, `IDUScraper.__init__` cleanup, unique IDU screenshot names | **Implemented on Windows 2026-12-24** (checkpoints P3a–P3d, not committed). See the Phase 3 status block in §C.7 | 56 tests (`tests/test_phase3_idu.py` 36, `scrapers/idu/tests/test_phase3_files.py` 20), incl. 2 spawn-based cross-process tests and 1 real-Chromium thread-reuse test | **Pending** (deferred by the user to final testing) | No / No |
| 11f (taxman), Q28 | **Phase 4 checkpoint 1 (4b-1)**: `ListenToTaxmanScraper.__init__` cleans up a partial start; `close()` stops Playwright even when closing the browser fails; `taxman_{salary}.json` gets the Stage 2 unique stamp | **Implemented on Windows 2026-12-24, accepted by the user** (not committed). See the Phase 4 status block in §C.7 | 19 tests (`tests/test_phase4_taxman.py`), incl. 1 real-Chromium thread-reuse test; 1 test in `tests/test_naming.py` updated for Q28 | Not run (no platform-specific code; runs with the final Linux suite) | No / No |
| 11f (4b-2) | **Phase 4 checkpoint 2 (4b-2)**: browser cleanup for council tax, LPS, EIIR, Nationwide, PropertyData evidence and child maintenance; new helper `scrapers/common/cleanup.py` | **Implemented on Windows 2026-12-24, accepted by the user** (not committed). See the Phase 4 status block in §C.7 | 49 tests (`tests/test_phase4_browser_cleanup.py`), incl. 6 real-Chromium thread-reuse tests | Not run (no platform-specific code; runs with the final Linux suite) | No / No |
| 11a, 11b, 11c (non-feature) | **Phase 4 checkpoint 3 (4a)**: child-maintenance run profiles removed by their own run; LR BG stored results written atomically under the striped per-path lock (nothing written if the lock cannot be taken); PropertyData cache written with unique temp names; EIIR and council tax debug files documented as best effort (unchanged) | **Implemented on Windows 2026-12-24, accepted by the user** (not committed). See the Phase 4 status block in §C.7 | 28 tests (`tests/test_phase4_file_safety.py`), incl. 1 spawn-based cross-process test and 1 real-Chromium profile test; `backend/conftest.py` (Q36) | **Pending:** the LR BG two-process lock test runs on Linux with the final suite | No / No |
| 10 (rest), 11–14 | EIIR budget, remaining hygiene, clients, waits, limits | **Phase 4 checkpoints 1–7 done on Windows and accepted** (see the rows above and the Phase 4 status in §C.7). Stage 10 steps 2–4 deferred (Q17). Q31, Q34(b) deferred; Q12 open. 12–14 not started (§C.15 batches 2 and 6) | Full suite after checkpoints 1–7: 859 passed, 4 skipped, 542 subtests | **Pending** (batch V) | No / No |
| 16a, 16c, 16e, 16g, S1, Q35 (batch 2) | **Phase 5 (batch 2)**: EIIR parses each page once; Mouseprice unused page read removed; one S3 client per process; proxy lines no longer logged (S1, incl. feature C's line); unique IDU PDF fallback name (Q35, feature A); LR portal `print` → logging; `SCRAPER_DEBUG_ARTIFACTS` (default on); screenshot audit. **16d (shared user agent) implemented, then not kept** (raised RAM) | **Implemented on Windows 2026-12-24, accepted by the user** (not committed). Record: §C.15.8 | 25 tests (`tests/test_batch2_phase5.py`, 24 subtests); 2 tests in `tests/test_stage1_secrets.py` updated (approved) | Not run (no platform-specific code; runs with the final Linux suite) | No / No |
| Q31, Q32, Q34(b) (batch 3) | **Batch 3, response correctness**: LR portal displaced session and documents after payment (3b-1a/b/c); child maintenance, Mouseprice, Parkers, Nationwide, council tax, taxman rows, LPS (3a-1 … 3a-7, not 3a-6(ii)); IDU API report with no checks (3c-2, feature B); Business Gateway 3b-S, 3b-3, 3b-2, F8, F9 as `transport`/`unknown` (approved after the first CAT check failed); F10, stored-result failures (no order without its marker; no record is never proof nothing was ordered) | **Implemented on Windows 2026-12-24** (not committed); accepted by the user: the non-Gateway part on 2026-12-24, the Gateway items (3b-S, 3b-3, 3b-2, F8, F9, F10) on 2026-12-25. Record: §C.15.9 | 124 tests (`tests/test_batch3_response_correctness.py` 49 with 26 subtests, `tests/test_batch3_gateway.py` 72 with 75 subtests, +2 in `tests/test_landregistry_bg_service.py`, +1 in `tests/test_phase4_lr_bg_poll.py`); fakes and gap-recording tests updated in 8 test files | Not run (no platform-specific code) | No / No |
| 15 | Sampler tool `tools/resource_sample.py` (Phase 1 step 2) | **Implemented** for offline use; never run against a real cgroup, a real browser or the server (Q30) | 17 tests (`tests/test_resource_sample.py`, fixtures and a fake Playwright) | Not run. Its `/proc` and cgroup parsing is tested on fixture files only | No / No |
| 16–21 | Measurement and optimisation (§12) | 16a, 16c, 16e, 16g done in batch 2 (row above); 16d not kept; 16b, 16f, 17–21 **not started** (batch 6) | – | – | – |

Facts checked for this revision (read-only):

- **After Phase 2 (2026-12-24):** `main.py` has a lifespan that starts and shuts down `app/core/concurrency.py`. `service.py` admits every route through it, except the IDU browser paths. `grep -n "run_in_executor(None" backend/app/scrapers/service.py` shows only `run_idu_scraper` (line 890). The per-request `threading.Thread` in `run_idu_scraper_start` is unchanged (P3). `urls.py` is unchanged by Phase 2.
- **After Phase 3 (2026-12-24):** `service.py` has no `run_in_executor(None` and no per-request `threading.Thread`. The only `threading.Thread` is the unchanged import-time keeper starter, whose start call stays commented out. The IDU sync route and `/idu/start` run under `IDU_BROWSER_SLOTS` (option A). `main.py` passes shutdown step 3 (`idu_start_shutdown_step`) to `concurrency.shutdown()`.
- *(Before Phase 2: nothing imported `concurrency.py`; `service.py` had all 13 `run_in_executor(None, …)` calls; `main.py` had no lifespan.)*
- `atomic_write_json` is used only by `concurrency.py`; no existing writer has been converted. *(Out of date since Phases 3–4. Checked 2026-12-24: it is used by `app/core/concurrency.py`, `app/scrapers/service.py`, `scrapers/idu/otp_guard.py`, `scrapers/idu/session.py`, `scrapers/landregistry_bg/service.py`, `scrapers/propertydata/client.py` and `scrapers/rightmove/scraper.py`.)*
- The Stage 2 naming helper is used in 11 scraper files. `scrapers/idu/scraper.py` and `scrapers/rightmove/` do not use it. *(Out of date. Checked 2026-12-24: 13 files use it, including `scrapers/idu/scraper.py` (Phase 3) and `scrapers/rightmove/scraper.py` (Phase 4 checkpoint 6), plus `landregistry_bg/service.py`.)*
- `backend/tools/resource_sample.py` (Stage 15) was **written in Phase 1** (2026-12-24). Before that it did not exist.
- WSL has **no Linux distribution installed** (`wsl -l -v`, checked again today). No Linux run has happened for any stage. *(Superseded 2026-12-25: Ubuntu 24.04 installed in WSL2 and batch V run, §C.15.10.)*
- **Full suite after the Phase 1 work** (`venv/Scripts/python.exe -m pytest -q -p no:cacheprovider -rfEs scrapers tests` from `backend/`): **589 passed, 4 skipped, 305 subtests, 86 s.** All four skips are Linux-only: the `fcntl.flock` path, the real `/proc` key, and the two stop-signal integration tests.
- **Full suite after the Phase 2 work** (same command): **627 passed, 4 skipped, 412 subtests, 88 s** (after the Q33 test-only fix, approved 2026-12-24, and the `test_concurrency.py` stop-flag isolation fix). The 4 skips are the Linux-only tests, kept in the suite and pending Linux verification at final testing.
- **Full suite after the Phase 3 work** (same command): **683 passed, 4 skipped, 418 subtests, 152 s.** The 4 skips are the same Linux-only tests, kept in the suite and pending Linux verification at final testing.
- **Full suite after Phase 4 checkpoint 1** (same command): **702 passed, 4 skipped, 422 subtests, 164 s.** Same 4 Linux-only skips.
- **Full suite after Phase 4 checkpoint 2** (same command): **751 passed, 4 skipped, 445 subtests, 168 s.** Same 4 Linux-only skips.
- **Full suite after Phase 4 checkpoint 3** (same command): **775 passed, 4 skipped, 449 subtests, 209 s.** Same 4 Linux-only skips.
- **Full suite after Phase 4 checkpoints 1–7** (same command, 2026-12-24, authorised): **859 passed, 4 skipped, 542 subtests, 0 failed, 156 s.** Same 4 Linux-only skips; one existing `datetime.utcnow()` deprecation warning (`scrapers/listentotaxman.py`).
- **Full suite after batch 2** (same command, 2026-12-24, on the final code): **903 passed, 4 skipped, 566 subtests, 0 failed, 166 s.** Same 4 Linux-only skips and the same single warning (§C.15.8).
- **Full suite after batch 3** (same command, 2026-12-24, on the final code): **953 passed, 4 skipped, 592 subtests, 0 failed, 204 s.** Same 4 Linux-only skips and the same single warning (§C.15.9).
- **Full suite after the batch 3 Gateway items** (same command, 2026-12-24, on the final code): **994 passed, 4 skipped, 601 subtests, 0 failed, 207 s.** Same 4 Linux-only skips and the same single warning (§C.15.9).
- **Full suite after F8 and F9** (same command, 2026-12-24, on the final code): **1010 passed, 4 skipped, 655 subtests, 0 failed, 203 s.** Same 4 Linux-only skips and the same single warning (§C.15.9).
- **Full suite after F10** (same command, 2026-12-24, on the final code): **1028 passed, 4 skipped, 666 subtests, 0 failed, 216 s.** Same 4 Linux-only skips and the same single warning (§C.15.9).
- **Batch V (2026-12-25), after its three approved test fixes:** Linux (WSL2, same command from the copy's `backend/`): **1030 passed, 2 skipped (Windows-only), 666 subtests, 0 failed, 129 s**; Windows: **1028 passed, 4 skipped, 666 subtests, 0 failed, 170 s**; the same 1032 test IDs (§C.15.10).
- **Test-count history:** 310 → 331 (Stage 1) → 360 (Stage 2) → 389 (Stage 3) → 450 (Stage 4) → 571 + 2 skipped (Stage 5) → 589 + 4 skipped (Phase 1: +17 tool tests, +1 stop-signal smoke test, +2 Linux-only) → 627 + 4 skipped (Phase 2: +38 tests) → 683 + 4 skipped (Phase 3: +56 tests) → 702 + 4 skipped (Phase 4 checkpoint 1: +19 tests) → 751 + 4 skipped (Phase 4 checkpoint 2: +49 tests) → 775 + 4 skipped (Phase 4 checkpoint 3: +24 tests) → 859 + 4 skipped (Phase 4 checkpoints 1–7) → 878 + 4 skipped (batch 1a: +19) → 903 + 4 skipped (batch 2: +25) → 953 + 4 skipped (batch 3: +50) → 994 + 4 skipped (batch 3 Gateway: +41) → 1010 + 4 skipped (F8/F9: +16) → 1028 + 4 skipped (F10: +18) → Linux 1030 + 2 skipped / Windows 1028 + 4 skipped (batch V: same 1032 tests). The per-stage status blocks in §4 hold the detail.

**Outstanding user actions from completed stages (not Claude's).** Item 1 is an **urgent security issue, separate from the performance work**: it does not wait for any phase, and deploying Stage 1 goes through the user's normal approval and deployment process (§C.9, A1–A3).

1. Rotate `OTP_EMAIL_PASS`, and review the historical logs that contain it. It has been printed in the LR portal logs since 97bf50b, and **production still prints it on every LR portal request until Stage 1 is deployed**.
2. After the next deploy, prune old images and the build cache that contain `backend/.env`, then rotate what they held.
3. Decide what to do with historical container and supervisord logs.
4. nginx still logs query strings, which carry personal data from CAT (D20, Q13). *(2026-12-25: the access log is fixed in `nginx.conf`, not deployed; the error log still writes them on upstream errors, S2, open; §C.15.11.)*
5. Decide whether to commit features A, B and C, Stages 1–5 and the Phase 2 and Phase 3 work (the Stage 0 question, still open).

### C.3 Constraints that hold in every phase (binding)

The §0.1 rules and the standing project rules apply. In particular:

- **Architecture:**
  - Keep one container, with nginx, supervisord and two Uvicorn workers.
  - No Redis, Celery, broker, microservice or additional container.
  - Do not change nginx configuration without explicit approval.
- **Operations:**
  - Claude does not deploy, restart or recreate containers.
  - Claude does not commit or push unless asked.
  - Do not change dependencies or Docker/Compose files unless a phase step says so and the user has approved it.
- **External calls:**
  - No live paid search, Land Registry order, IDU report, IDU login or OTP, and no other real external operation.
  - Tests use mocks, fakes and offline fixtures only.
  - Run pytest only as `pytest scrapers tests` from `backend/`. Never run it from the repository root (Stage 2 incident).
- **Secrets and personal data:**
  - Never print or log secrets, in code, logs or test output.
  - Keep personal and personal-financial data out of caches, logs and fixtures.
- **Callers:**
  - Keep routes, parameters, response keys and types, and HTTP status codes exactly as they are today, including today's HTTP 500 for unexpected exceptions (M1).
  - **Never return an incomplete result as a successful or clear one.** The only documented exception is EIIR's existing truncated contract (H3, D23).
- **Other work:**
  - Keep the uncommitted features A (IDU login guard), B (IDU REST API) and C (Rightmove) intact.
  - Editing one of their files needs the user's explicit approval, as in Stage 3, with proof that only the approved lines changed.
  - Do not change CAT or any other tool.
- **Resources:**
  - No Docker CPU or memory limits until usage has been measured and the user has approved the values.
  - No warm browsers, tmpfs, result cache or new optional dependency without a measured justification and approval.

### C.4 Old stages → new phases

| Old stage | Status | New phase | Notes |
|---|---|---|---|
| 0 | Done | – | Record in §0.5 |
| 1 | Windows done | **P1** (Linux run) | User actions: §C.2 |
| 2 | Windows done; IDU names done (P3); Rightmove names done (P4 checkpoint 6) | **P1** (Linux run); IDU names → **P3**; Rightmove names → **P4** | |
| 3, 4 | Windows done | **P1** (Linux run) | |
| 5 | Built, not wired | **P1** (M4 gate: Linux tests, plus writing the stop-signal integration test) | |
| 6 | Done on Windows (P2) | **P2** | Lifespan, API pool, provider pools, PropertyData split |
| 7 | Done on Windows (P2) | **P2** | Quick browser routes, Parkers limiter |
| 8 | Done on Windows (P3) | **P3** | IDU browser and `/idu/start` |
| 9 | LR pool done on Windows (P2). P2 found no auth failure returned as a result (a failed login gives an error); the displaced-session case is Q34(b), deferred | **P2** (LR pool); **P4** (auth-failure fix, only if P2 finds one) | |
| 10 | Steps 1 and 5 done on Windows (P2); steps 2–4 deferred (Q17) | **P2** (EIIR admission, `truncated`/`pages_read` logging); **P4** (budget from arrival, gated on Q17) | Logging first, so Q17 can be answered with data |
| 11a, 11c, 11e | 11a and 11c done in Phase 4 checkpoint 3; **11e done 2026-12-24 (checkpoint 7, guide only): inventory in §C.14** | **P4** | 11e is documentation only |
| 11b | Done on Windows: IDU writers (P3); LR BG, PropertyData (P4 checkpoint 3); Rightmove session (checkpoint 6) | IDU writers → **P3**; the others → **P4** | |
| 11d | Not done: Q27 decided no | **P3** | Decided (Q27) |
| 11f | Done on Windows: IDU (P3); taxman and every Appendix A scraper (P4 checkpoints 1, 2, 5, 6) | IDU constructor → **P3**; the others → **P4** | |
| 11g | `poll()` part done on Windows 2026-12-24 (Phase 4 checkpoint 4, accepted); `order()` part not done (Q14: no) | **P4**, own step | Paid workflow |
| 12, 12b | Not started | **P5** | |
| 13 | Not started | **P6** | Live runs, approved per scraper |
| 14 | Not started, needs approval | **P7** | Recommendation from measurements |
| 15 | Tool written (P1); launch benchmark, host picture and production figures not run | Tool, launch benchmark, effective flags and host picture → **P1**; per-job production data → after the P2 deploy; "after" figures → **P7** | |
| 16a, 16c, 16d, 16g | Not started | **P5** | |
| 16e | Not started | **P5**, only if Q19 allows | Reclassified as log hygiene (§C.8 R5) |
| 16b, 16f, 17, 18, 19, 20 | Not started | **P6**, each gated | Corrections in §C.8 |
| 21 | Not started | **Deferred (D24)** | §C.8 R8 |

### C.5 Execution order and gates

```
P1 Linux verification (WSL2) + measurement tooling + decisions
  │   (gate M4: Linux checks pass in WSL2. Commit, push and deployment of Stages 1–5
  │    are separate user decisions A1–A3, never implied by the gate)
  ▼
P2 Concurrency integration (all non-IDU routes)        ← deploy only after M4
  │
  ├──► P3 IDU path and IDU file safety                 ← needs Q1, Q3, Q4, Q5b, Q7
  ├──► P4 Reliability, deadlines, file safety          ← 4c needs Q14 only for the order() part, 4d needs Q17
  └──► P5 Code-level resource optimisation             ← independent of P3/P4
        (P3, P4 and P5 may run in any order once their decisions are in;
         recommended P3 → P4 → P5. If P3 is blocked on decisions, do P4 or P5 first)
  ▼
P6 Measured / live-validated optimisation (opt-in per item; needs production data from P2 onwards)
  ▼
P7 Final verification and resource-control recommendations
```

- **Implementation may start before a deploy gate closes.** Code can be written and tested on Windows while the Linux checks wait. **Deployment** of any phase that runs file locks in production (P2 onwards) waits for the M4 gate.
- Each phase is deployable on its own. **Commit, push and deployment are separate explicit approvals by the user**; the user deploys. The cross-process tests of P2 and P3 must pass on Linux (WSL2) before their deploy.
- **First control how much work runs at once (P2, P3), then reduce what each job costs (P5, P6).** No optional optimisation is started before the concurrency architecture works.
- **Interim gap, accepted until P3:** after P2, IDU browser jobs (at most one per worker, today's behaviour) still run outside the global browser cap. Up to 4 + 2 Chromium can therefore run at once.

### C.6 Working method for every phase

**For the remaining work, §C.15.3 (batches) replaces items 1, 4, 5 and 6 below** (one batch per session; full Windows suite once per batch; Linux only in batch V). Items 2, 3 and 7 still apply.

1. **One phase per session (two for P2–P4 if needed).** Do the steps in the order given. Do not add work from another phase.
2. **Inspect first.** Do the read-only checks named in the step before editing. Re-locate code by symbol, not by line number (§0.3).
3. **Targeted tests while you work:** the step's new tests, plus the existing tests of the files it touches (for example `scrapers/idu/tests` for IDU, `tests/test_landregistry_bg_service.py` for LR BG).
4. **Full suite at the end of each phase**, and again before anything is handed over for deployment. The count must not drop, apart from replacements that are explained.
5. **Linux at the end of each phase that changes lock, signal, process or file-write code** (P2, P3, P4). Use the WSL2 environment set up in P1: pytest, pinned versions, repository copied into the Linux filesystem. Never run tests on the shared server without the user's explicit approval. Never substitute unittest discovery for pytest.
6. **A checkpoint per step**, so each step can be reverted on its own. If the user wants commits, one commit per step (the per-step labels are given in each phase). If not, save the step's diff (`git diff -- <files>`) in the scratchpad and name it in the report.
7. **Report at the end of the phase:** changed files per step; tests with counts (targeted and full, Windows and Linux); measurements taken; remaining risks; anything not completed; decisions needed. Update this guide's status (§C.2) and the phase's status line.

---

### C.7 The phases

#### Phase 1: Linux verification, measurement baseline and decision gate

**Status (2026-12-24): the steps that need no pending approval are done. The rest is blocked.**
- **Done (Windows; nothing committed, pushed or deployed; no production code changed):**
  - step 1: the stop-signal test is written (`backend/tests/test_stop_signal_linux.py`, with its app `backend/tests/_stop_signal_app.py`);
  - step 2: the tool `backend/tools/resource_sample.py` and `backend/tests/test_resource_sample.py`;
  - step 6: the PR9 table (§C.12);
  - step 7: the CAT check (§C.13).
  - Tests: the 2 new files give 18 passed and 2 Linux-only skipped. Full suite: 589 passed, 4 Linux-only skipped.
- **Blocked:**
  - step 3 needs Q23 (`conftest.py` not added);
  - step 4 needs Q6a (no WSL distribution installed). **So no Linux verification has happened, and the M4 gate is still open.** *(Done 2026-12-25 in batch V: the M4 gate passed, §C.15.10.)* The stop-signal integration tests (SIGTERM to a 2-worker master; double SIGINT) have never run.
  - step 5 needs Q30 (nothing run on the server);
  - PR14 is optional and with the user.
- **What the Windows smoke test proves, and what it does not.**
  - It proves: the test app starts under real Uvicorn with the real lifespan; the hook is installed for SIGTERM and SIGINT; a held slot gives `timeout`; and the release works.
  - It does not prove anything about Linux signal delivery.

**Combines:**
- the Linux runs of Stages 1–5 (§11.6; the Stage 5 "Not verified" list), which make up the M4 gate;
- PR6 (orphan Chromium), PR12 and PR13; PR14 (the server's Uvicorn version) only as an optional read-only check by the user, see step 4;
- Stage 15 steps 1, 2 and 4 (sampler tool, launch benchmark, host picture);
- the read-only first step of 16f (the effective Chromium command line);
- read-only preparation for P2 (the PR9 definitions, and the CAT `code` check for the busy results);
- one batch of decisions (§C.9).

These are combined because **one WSL2 environment on the laptop** covers every Linux check, the orphan check, the effective flags and the launch benchmark. **No Linux testing runs on the shared server** (Q6, decided 2026-12-24: WSL2). The server throwaway-container route of §11.6 and of the Stage 15 notes is **not used** unless the user explicitly approves it later. *(Corrected 2026-12-24; the first version of Part C recommended the server.)*

**What changes (no production code):**

1. Write the **Linux stop-signal integration test** (§Stage 5 tests, H1). A minimal app with the real lifespan runs under `uvicorn --workers 2` on 127.0.0.1, with one request waiting for a held slot.
   - SIGTERM to the master returns the busy "Service restarting" result within about 1 s, and the process exits.
   - Two SIGINTs still force an exit.
   - The test is skipped on Windows, like the two existing Linux-only tests.
2. Write `backend/tools/resource_sample.py`, the Stage 15 sampler, with the R3 and R11 corrections from §C.8:
   - **Host-side mode:** reads the container's cgroup v2 files from the host (`/sys/fs/cgroup/system.slice/docker-<id>.scope/`), so nothing is executed inside the production container.
   - Samples `memory.current` and the `anon` line of `memory.stat`, and reports their **maximum over a window**. It does not use `memory.peak`, which keeps the container's lifetime peak and cannot give a per-job figure.
   - **CPU split by process type:** `python` (Uvicorn workers), `chrome`/`chromium` and `node` (Playwright driver), from `/proc/<pid>/stat` utime+stime. This split decides the P6 gates.
   - **`launch-bench` subcommand**, offline on `about:blank`:
     - 20 cycles of starting Playwright, launching Chromium with `get_browser_args()` and closing it;
     - one launch, then 20 context create/close cycles;
     - it prints the effective browser command line from `/proc/<pid>/cmdline`, which answers 16f step 1.
3. **Optional, if approved (Q23):** add `backend/conftest.py` with `collect_ignore = ["scratch"]`. This closes the remaining gap where a bare `pytest` from the repository root runs the live scratch scripts (Stage 2 incident).
4. **Linux verification in WSL2 on the laptop** (Q6). WSL 2.6.3 is installed but has **no distribution**, so installing one (e.g. `wsl --install Ubuntu-24.04`) needs the user's approval first (§C.9, Q6a).
   - **Where the code lives:** copy the repository (source and tests only; no `.env`, data folders, certificates or `scratch/`) into the distribution's **own Linux filesystem** (e.g. `~/tax-scraper`), never `/mnt/c/...`. The Windows drive mounted under `/mnt/c` may not give the same `flock` behaviour as a local Linux filesystem, and §2.3 requires a local filesystem for the lock directory.
   - **Environment:** an isolated Python 3.12 venv with `backend/requirements.txt` **plus pytest**, pinned to the versions the Windows suite runs with (Python 3.12, pytest 9.2.0, uvicorn 0.54.0, fastapi 0.162.5, starlette 1.10.0, filelock 4.2.10). Use the Windows venv's `pip freeze` as a constraints file, minus Windows-only packages. Without pins, pip would resolve whatever is newest, which is not what was verified. `pip` may hit the laptop's TLS interception (Avast); fix the certificate trust in WSL, never disable verification.
   - **(a) The existing suite runs with pytest, exactly as on Windows:** `python -m pytest -q -p no:cacheprovider -rfEs scrapers tests` from `backend/`. It includes the two Linux-only tests, the SIGKILL crash-release variant and the new stop-signal test. **Do not substitute `python -m unittest` discovery.** §0.2's note that the tests are "unittest-style" is only partly true. `scrapers/idu_api/tests/test_idu_api.py` uses `@pytest.fixture` and `@pytest.mark.parametrize`, and `scrapers/propertydata/tests/test_propertydata.py`, `scrapers/rightmove/tests/test_parser.py` and `test_reveal.py` contain module-level pytest test functions. unittest discovery would skip them silently and give a false pass.
   - **(b) PR6 orphan check:** install Playwright 1.44.0's Chromium in the venv (`playwright install chromium`; its system libraries need `sudo` inside WSL, and the download needs the same TLS fix). Start a child process that launches headless Chromium on `about:blank`, SIGKILL the parent, and count `chrome` processes left after 5 s.
   - **(c) `--launch-bench`** and the effective Chromium command line (16f step 1). Playwright 1.44.0 bundles the same Chromium build as the production image, so the **effective flags** answer is valid for production. The **CPU figures are laptop figures**: record them as *Measured (WSL2 laptop)*, use them only to compare launch cost with context cost, and never as production figures.
   - **PR14 / Q16 (server library versions):** not answerable from WSL. Optional and read-only, if the user chooses: `docker exec <container> pip show uvicorn fastapi starlette` on the server. If it is not run, the stop-signal hook stays verified for 0.54.0 only, and it fails safe (a WARNING, today's behaviour) on any other version.
5. **Host picture and production baseline: only with the user's explicit approval (Q30).** This is measurement, not testing. The user runs the read-only host-side sampler, `free -m`, `uptime` and `docker stats --no-stream` on the server, once at a busy time and once at a quiet time. Nothing runs inside the production container. Without this approval, the Phase 6 gates and Phase 7 comparisons that need production figures stay closed and are reported as "not measured".
6. **PR9 table (read-only):** for each scraper, write into this guide what a *complete* result is (required fields and when they are valid). P2–P4 tests depend on it. **Done: §C.12** (it also lists pre-existing gaps, Q31, and policy questions, Q32).
7. **Read-only CAT check** (local checkout; CAT is not modified): how CAT reads `code` for LR BG and IDU API, so the busy codes (Stage 6, §2.6) can be proposed to the user. **Done: §C.13** (LR BG `unreachable` with `stage ""`; IDU API `busy`; `transport` is unsafe).
8. **Commit, push and deployment are not part of this phase.** They are three **separate, explicit decisions by the user** (§C.9, A1–A3). Claude commits or pushes only when asked, and never deploys. Two facts for those decisions, nothing more:
   - **Urgent and separate from the performance work:** production still prints `OTP_EMAIL_PASS` on every LR portal request until Stage 1 is deployed. Rotating the credential and reviewing historical logs (§C.2, user actions 1 and 3) do not wait for any phase.
   - The Stage 4 timing lines are the "before" figures for Phase 2. They exist in production only once Stages 1–4 are deployed. If they are not deployed before Phase 2, the before/after comparison uses whatever production data exists, and the gaps are reported.

**Files likely affected:**
- a new Linux-only test (in `backend/tests/test_concurrency.py`, or a new `backend/tests/test_stop_signal_linux.py`);
- `backend/tools/resource_sample.py` and a new `backend/tests/test_resource_sample.py`;
- optionally `backend/conftest.py`;
- this guide.

**Dependencies:** none for steps 1–3 and 6–7. Step 4 needs the approval to install a WSL distribution (Q6a). Step 5 needs Q30.

**Tests:**
- Windows: the new tool tests (parser on fixture cgroup files in a temp dir; nothing read outside the given cgroup and `/proc` paths; `--launch-bench` against a fake Playwright), then the full suite with pytest.
- Linux (WSL2): the **same pytest command and the same test IDs** as on Windows, with **0 Linux-only skips**, plus the orphan check. The collected count must equal the Windows count, which proves nothing was silently skipped.

**Acceptance:**
- **The M4 gate closes:** `fcntl.flock` path, `/proc` generation key (PR13), SIGKILL crash release and the stop-signal integration test all pass under pytest in WSL2, on the Linux filesystem.
- Stage 1–4 tests pass on Linux, closing PR12.
- The pinned library versions used in WSL2 are recorded. The server's versions are recorded if the user ran the optional check (PR14, Q16); otherwise they are reported as unknown, with the hook's fail-safe noted.
- The PR6 orphan result is recorded. If orphans remain, report it: it changes what P2's shutdown can promise, and it affects P6 item 19.
- Launch CPU-seconds per browser and per context are recorded as *Measured (WSL2 laptop)*, with the date. The effective Chromium flags are recorded. The host picture is recorded if Q30 was approved.
- The PR9 table is written.
- The decisions for P2 are recorded in §C.9.
- The Windows full suite is green.

**Risks and rollback:**
- Nothing runs on the shared server, except the optional read-only commands the user chooses to run (step 4 PR14, step 5 with Q30). The production container is never touched.
- **WSL2 is not the production image.** It verifies the Linux kernel behaviour (`flock`, `/proc`, signals, process cleanup) with pinned library versions, not the server's exact libraries. This difference is accepted and recorded.
- There is nothing to roll back: this phase adds tests and tools only.

**Must remain unchanged:** all production code, configuration and deployment, and features A, B and C.

---

#### Phase 2: Concurrency integration for every non-IDU route

**Status (2026-12-24): implemented and tested on Windows. Linux verification is deferred (the user's instruction). Nothing is committed, pushed or deployed.** Approved before implementation: Q2/Q24, Q25, Q26, PR9 (§C.9 B).

- **Step 0 (read-only), done:**
  - Appendix A grep re-run: no new Chromium launch sites, only line shifts.
  - PR5: the Nationwide and Rightmove async methods only hand the sync function to their own executors. Calling `_sync_scrape`, `scrape_sync` and `find_addresses_sync` inside `run_browser_job` is equivalent. No public wrapper was added, so `nationwide/scraper.py` and feature C are not edited.
  - Two-browser check:
    - Parkers, taxman, council tax and Mouseprice never keep two browsers alive at once.
    - **LR portal: one narrow path does.** If `launch` succeeds and `new_context` then fails, the retry launches a second browser without closing the first. Both stay alive until the `with` block exits. This is within one admitted job, so it does not break the cap count. It does mean up to two Chromium processes for one slot. **Reported; the fix belongs to 11f / P4 (Q34).**
  - M1 baseline captured **before any Phase 2 edit**: `backend/tests/fixtures/phase2_baseline.json`, 15 routes × (success, error result, unexpected exception) = 45 cases. Its `_meta` records the sha1 of the pre-edit `git diff HEAD -- app/scrapers/service.py main.py`.
- **P2.1 lifespan + API pool, done:**
  - `main.py` lifespan: `concurrency.start()` and `concurrency.shutdown(SCRAPER_SHUTDOWN_GRACE_SECONDS)`.
  - `run_idu_api_search` uses `run_api_job(provider_pool=IDU_API_SLOTS)`. LR BG order and poll use `LR_BG_SLOTS`; `in_progress` is not touched.
  - PropertyData runs as an API job (`PROPERTYDATA_SLOTS`). The API slot is released first, then the evidence browser job runs with `PROPERTYDATA_EVIDENCE_QUEUE_TIMEOUT`. A busy or failed evidence step keeps the valuation, with `screenshot_url` null.
- **P2.2 browser routes, done:** taxman, council tax, Parkers (`extra_pool=PARKERS_SLOTS`), Mouseprice (whole job), Nationwide, Rightmove valuation and addresses, LPS, child maintenance.
- **P2.3 LR portal + EIIR admission, done:**
  - The LR portal uses `extra_pool=LR_PORTAL_SLOTS`.
  - EIIR uses `arrival`, `queue_timeout_s=EIIR_QUEUE_TIMEOUT` and a new `log_fields` hook. Its successful job line ends `truncated=true|false pages_read=N`; no names are logged. `tools/job_stats.py` already parses it.
  - The EIIR budget is still measured from thread start (Q17, P4).
- **Busy results (the only deviation from the baseline):**
  - Every route returns its existing error shape with `error` set to the busy text and HTTP 200, for each reason: `timeout`, `waiting_room_full`, `stopping` and `lock_dir_unusable`.
  - **CAT-facing busy results (Q26):**
    - LR BG order and poll: `code: "unreachable"`, `stage: ""`, the baseline key set, nothing ordered or stored.
    - IDU API: `code: "busy"`, `source: "idu_api"`.
    - No busy text contains a CAT permanent-failure phrase (§C.13).
    - The fail-closed text equals the Q25 text exactly.
  - LR BG busy is documented in the `landregistry_bg/service.py` code contract (docstring only).
- **LR portal behaviour recorded in tests** (real `LandRegistryScraper.scrape` over a scripted fake page):
  - a failed login returns an error starting "Login failed";
  - a portal error page returns an error starting "OCForm not found";
  - **a session displaced after the search returns `error: "no_results"`, which reads like "no title found". Reported for P4 (Q34).**
  - When the portal shows "signed in elsewhere", this scraper clicks `pkmsdisplace` and displaces the other session. `LR_PORTAL_SLOTS = 1` stops our own jobs displacing each other. It does not protect a person or another system signed in with the same account.
- **LR portal timeout tension (reported, as required):**
  - an LR portal job can wait up to `SCRAPER_BROWSER_QUEUE_TIMEOUT` (60 s) for a slot, and then run for as long as the portal takes;
  - the frontend gives up at 120 s (`frontend/src/App.jsx`);
  - so under load a request can be abandoned by the caller while its job still runs and holds the LR slot. That is correct for slot safety, but the caller sees a timeout instead of a result. Relief: a lower LR queue timeout, or a longer caller timeout. **Not changed in this phase.**
- **Tests (Windows):**
  - `tests/test_phase2_routes.py`: 38 passed, 107 subtests, about 25 s. It covers:
    - the 45-case baseline matrix;
    - executor isolation (`browser_` / `api_` thread names);
    - busy results for every route and reason;
    - the CAT-facing busy regressions;
    - global, Parkers, LR portal and provider caps (in process, and across 2 spawned processes);
    - a full browser pool not delaying API jobs;
    - a cancelled request keeping its slot until the job ends (Nationwide, Rightmove, Rightmove addresses, taxman, LR portal, LR BG);
    - lifespan start and shutdown, and settings validation;
    - PropertyData evidence busy, failure and slot release;
    - EIIR admission and the job-line fields.
  - Existing tests changed so they run under the now-required concurrency module (test code only):
    - `tests/test_stage1_secrets.py`: the LR service tests start and stop the module; the real-Uvicorn test uses a temp `SCRAPER_LOCK_DIR`;
    - `tests/test_stage4_request_timing.py`: the real-Uvicorn test uses a temp `SCRAPER_LOCK_DIR`;
    - **feature B, approved by the user 2026-12-24 (Q33):** `scrapers/idu_api/tests/test_idu_api.py::test_run_idu_api_search_builds_config_and_runs` starts the module (pytest `tmp_path` as the lock dir) and shuts it down after the call. Proof that nothing else in the file changed: undoing that one block reproduces the pre-edit blob hash `9a1ad5d05f320330d7dabc8a96aa3282bc1caa09`;
    - `tests/test_concurrency.py`: the pool tests now clear the worker stop flag in `setUp` (`fresh_stop_state()`). The flag correctly stays set after any `shutdown()`. Once the feature B test (which runs earlier, in `scrapers/`) started and shut down the module, 6 pool tests read a leftover "stopping". That was a test-isolation gap in this file, not a production bug.
  - Full suite: **627 passed, 4 skipped, 412 subtests, 88 s.** The 4 skips are the Linux-only tests, kept in the suite and **pending Linux verification**.
- **Acceptance status:**
  - Met on Windows:
    - the grep;
    - every other route admitted through its pool;
    - caps across processes (spawn);
    - the baseline matrix;
    - the EIIR job line;
    - the timeout tension reported;
    - the full suite green.
  - **Not met yet:** the cross-process, lifespan and stop-signal tests have not run on Linux. The user deferred this to the final testing phase (M4 gate, Q6a). **Phase 2 must not be deployed before then.**

**Combines:**
- Stage 6: lifespan, API pool, provider pools, PropertyData split;
- Stage 7: the quick browser routes and the Parkers limiter;
- Stage 9: the LR portal pool, plus recording the auth-failure behaviour in tests;
- Stage 10 step 1 (EIIR admission with `EIIR_QUEUE_TIMEOUT`, arrival passed) and step 5 (`truncated` and `pages_read` in the EIIR job line).

One mechanism, one harness, one compatibility matrix. **The EIIR budget stays measured from thread start in this phase** (its change is P4, gated on Q17).

**Prerequisites:**
- Implementation needs the decisions in §C.9 marked P2: Q2, valid ranges, the fail-closed busy text, the LR BG and IDU API busy codes, and the PR9 table.
- **Deployment** also needs the M4 gate (P1).

**Steps and what changes:**

0. **Read-only, before any edit:**
   - re-run the Appendix A grep (PR1) and reconcile it;
   - re-check PR5 (the Nationwide and Rightmove async wrappers);
   - verify that Parkers, Mouseprice, LR portal, taxman and council tax never keep two browsers alive at once. If one does, stop and report;
   - **capture today's responses** for every route in scope as test fixtures: success, error-result and unexpected-exception (status and body). This is the M1 baseline.
1. **Lifespan and API routes** (spec: Stage 6):
   - `main.py` lifespan: `await concurrency.start()` and `await concurrency.shutdown(...)`, which also installs the stop-signal hook;
   - `run_idu_api_search` → `run_api_job(..., provider_pool=IDU_API_SLOTS)`;
   - LR BG order and poll → `LR_BG_SLOTS`. **The `in_progress` logic is not touched;**
   - PropertyData: split into an API job, then a browser job for the evidence, with `PROPERTYDATA_EVIDENCE_QUEUE_TIMEOUT`. A busy or failed evidence step keeps the valuation with `screenshot_url` null.
   - *Checkpoint label: "P2.1 lifespan + API pool".*
2. **Quick browser routes** (spec: Stage 7):
   - taxman, council tax, Parkers (`extra_pool=PARKERS_SLOTS`), Mouseprice (whole job), LPS, child maintenance;
   - Nationwide (`_sync_scrape`, or a new public sync wrapper);
   - Rightmove valuation and addresses (`scrape_sync` / `find_addresses_sync`; feature C's files are not edited).
   - *Checkpoint: "P2.2 browser routes".*
3. **LR portal and EIIR** (spec: Stage 9 and Stage 10 steps 1 and 5):
   - LR portal: `extra_pool=LR_PORTAL_SLOTS`;
   - EIIR: `queue_timeout_s=EIIR_QUEUE_TIMEOUT`, `arrival` passed, `truncated` and `pages_read` added to its job line (no names);
   - record the LR portal's auth-failure, displacement and error-page behaviour in tests. **If today's code returns any of them as a property result, report it; the fix is a P4 step;**
   - report the LR portal timeout tension (Stage 9).
   - *Checkpoint: "P2.3 LR portal + EIIR admission".*

Everywhere: catch `CapacityBusy` **only** and return the §2.6 busy result. Every other exception propagates exactly as today (M1). No new `except Exception` branches.

**Files likely affected:**
- `backend/main.py`;
- `backend/app/scrapers/service.py`;
- `backend/app/core/concurrency.py`, only for a small hook that lets EIIR add fields to its job line, or for bug fixes, each covered by a test;
- `backend/scrapers/nationwide/scraper.py`, only if a public sync wrapper is chosen;
- `backend/.env.example` (comments);
- new tests: `backend/tests/test_phase2_routes.py` (proposed), with cross-process helpers in `backend/tests/_concurrency_child.py`.

**Not touched:** `urls.py`, scraping logic, feature A/B/C files (B's `scrapers/idu_api` is called, not edited), and the IDU browser paths.

**Tests:**
- **Targeted per step:** the Stage 6, 7 and 9 test lists, plus EIIR admission.
- **Response-compatibility matrix for every route in scope.** Each case is compared with the **step-0 baseline for that route**, not with a generic "HTTP 200":
  - **success and error results:** exactly the baseline HTTP status, and the same key set, types and body structure;
  - **unexpected exception:** exactly the baseline status and body, whatever it is today (HTTP 500 for routes without an `except` branch; the existing error result for LPS, Rightmove addresses and the LR portal; M1);
  - **a partial result** returns `error` (PR9), with the baseline status for that route;
  - **the only agreed deviation:** the busy result for each reason (timeout, waiting room full, stopping, lock directory unusable). It uses the route's existing shape from §2.6 with `error` set and HTTP 200, as decided in §2.6.
  - *(Corrected 2026-12-24: the first version said "HTTP 200 unchanged". The requirement is to preserve each route's existing status, whatever it is.)*
- **Cross-process caps** (spawn): browser cap 2, Parkers 1, LR portal 1, one provider pool at 2.
- **Isolation:** a full browser pool does not delay API jobs; a full provider pool does not use up the API permits.
- **Lifespan:** start and shutdown under the app context.
- **PropertyData evidence:** busy after 0.3 s still returns the valuation.
- **Nationwide and Rightmove:** a cancelled request still holds its slot until the job ends.
- **Phase end:** the full suite on Windows, then the new cross-process, lifespan and stop-signal tests on Linux.

**Acceptance:**
- `grep -n "run_in_executor(None" backend/app/scrapers/service.py` shows **only** `run_idu_scraper`. The `/idu/start` thread remains until P3.
- Every other route is admitted through its pool, and the caps hold across processes.
- Every route's HTTP status and response body structure equal its step-0 baseline for success, error and unexpected-exception cases. The only deviation is the agreed busy result (§2.6).
- The EIIR job line carries `truncated` and `pages_read`.
- The LR portal timeout tension has been reported.
- The suite is green on Windows, and the cross-process tests pass on Linux.

**Risks:**
- Callers now get "busy" under load. This is intended; CAT reads `error`.
- A long queue wait plus a long run can pass the caller's timeout (LR portal: up to 60 s queue against the frontend's 120 s). This is reported, not hidden.
- Interim IDU gap until P3 (§C.5).
- The stop-signal hook is verified only for the Uvicorn version found in P1. It fails safe on other versions.

**Rollback:**
- Revert the P2 checkpoints in `main.py` and `service.py`. `concurrency.py` then becomes inert again.
- **Operational relief without a code change:** raise `SCRAPER_BROWSER_MAX_GLOBAL`, the waiting rooms or the queue timeouts in `.env` (within the validated ranges), then restart. The user does both.

**Must remain unchanged:**
- routes, parameters, keys, types and HTTP codes;
- scraper internals, retries and timeouts;
- LR BG `in_progress`;
- paid-call retry rules;
- the IDU browser paths;
- nginx, supervisord and Compose.

---

#### Phase 3: IDU browser path and IDU file safety

**Status (2026-12-24): complete on Windows; the Windows implementation was accepted by the user (683 passed, 4 Linux-only skipped). Linux verification is deferred (the user's instruction). Nothing is committed, pushed or deployed.** Approved before implementation: Q1 option A, Q4 60 s, Q5b waiting + running, Q7 yes, Q27 no, and four feature A edits (§C.9 C). Q3 was answered by a read-only CAT check: CAT never calls `/idu/start`. **Deployment stays blocked until the final Linux verification.**

- **P3a, state files (11b IDU part), done:**
  - `session.py`:
    - `save_session` writes atomically (Stage 5 `atomic_write_json`, same format);
    - `load_session` re-reads a partial or momentarily locked file up to 2 more times, 0.2 s apart. A torn read no longer starts a full login and another OTP email.
  - **Feature A edit 1:** `otp_guard._write_state` writes atomically (same content).
  - **Feature A edit 2:** the expired session is no longer deleted outside the login lock.
    - The run remembers the file's identity (inode, mtime, size). Under the lock it deletes that file only if it is still the same one, with no second validity check, so the login path is no slower than before.
    - If another worker saved a fresh session meanwhile, that session is loaded and checked as before.
  - The OTP cooldown, the login-failure cooldown and the login lock are unchanged.
- **P3b, IDU limiter and the sync route, done:**
  - `run_idu_scraper` runs `run_browser_job("idu_browser", …, extra_pool=IDU_BROWSER_SLOTS, queue_timeout_s=IDU_QUEUE_TIMEOUT, arrival=…)`.
  - The IDU slot (1, container-wide) is taken before the global browser slot. A waiting IDU request never holds a global slot, and other scrapers keep getting slots (tested).
  - Busy result: exactly `{"status": "error", "error": <busy text>, "traceback": ""}`. CAT reads it as an error and retries; no busy text contains a permanent-failure phrase.
  - `_run_idu_task` and `_idu_operation_lock` stay as an inner safety net.
- **P3c, `/idu/start`, done:**
  - `processing` is written (guarded, `create` mode) before replying. The reply is unchanged: `{"session_id", "status": "processing"}`.
  - Pending cap: waiting + running tasks in this worker (Q5b). When full, the reply is unchanged, the poll gives the waiting-room-full busy error, and no task is created.
  - An `asyncio` task in a module-level task set replaces the per-request thread. Its done-callback removes the task and logs an unexpected exception once (session id, job name, exception type only).
  - The job writes its own `complete` or `error` result in its browser thread, so the result is written even if the awaiting task is gone.
  - The task writes the error only for failures before the job ran: busy, the stop signal ("Service restarting") or an internal failure.
  - **Guarded writer** (`_write_idu_result`):
    - a striped cross-process lock (`locks.path_lock`, stable `crc32` stripe);
    - re-read, then refuse: `create` over an existing file, `update` of a missing file (no resurrection), or any write over `complete`/`error` (first terminal write wins);
    - an atomic write;
    - an `_owner` record (generation key, PID, PID start time) in every write. The poll strips it, so the poll keys are unchanged for `processing`, `complete` and `error`.
  - Loop-side writes and cleanup run on a new one-thread `FILE_EXECUTOR` (`concurrency.py`). The poll reads without the lock (writes are atomic).
  - **Cleanup:**
    - at most once per 60 s per worker, never waited for;
    - a non-terminal file is never deleted;
    - a terminal file is deleted `IDU_RESULT_RETENTION_SECONDS` (3600) after its terminal write;
    - an orphan is rewritten as "Service restarting. Please retry.". An orphan is a `processing` file whose owner is provably gone: another generation, or a dead or reused PID on Linux. Where liveness cannot be told (Windows dev, or a file from before Phase 3 with no `_owner`), the fallback is `IDU_RESULT_ORPHAN_SECONDS` (1800).
  - **Shutdown step 3** (`idu_start_shutdown_step`, passed by `main.py` to `concurrency.shutdown(before_executors=…)`): every pending session gets "Service restarting" through the guarded writer (refused if the job already finished), then its task is cancelled. A job thread still running keeps its slot, and its later completion write is refused and logged.
  - **The three known result-file races are fixed:**
    - the in-place rewrite read as empty (writes are atomic);
    - `processing` written after the reply (now written before it);
    - `stat()` outside `try` in cleanup (now inside, under the file lock).
- **P3d, done:**
  - **Feature A edit 3:** `IDUScraper.__init__` closes what it opened and stops Playwright when `launch`, `new_context` or `new_page` fails.
    - L9 test with real local Chromium (headless, `about:blank` only): the same thread starts an `IDUScraper` again after a failed start.
    - A scratch check confirmed that without the fix that second start fails ("Sync API inside the asyncio loop").
  - **Feature A edit 4:** the IDU screenshot and failure-screenshot names come from the Stage 2 helper, e.g. `idu_YYYYmmdd_HHMMSS_xxxxxxxx.png`.
    - **Consumers checked:** the S3 helper puts the name into the URL path, and it needs no escaping. CAT (read-only check, `a971f3ed`, `assessments/core/aml/report_files.py`) takes only the extension from the URL (`.png` still matches) and names its copy from `search_id` / `scraped_at`. The frontend only shows the link. The response key `screenshot_url` is unchanged.
  - 11d (anchoring `SESSION_RESULT_DIR`): not done, as Q27 decided.
- **Feature A proof:**
  - Pre-edit hashes matched the ones recorded at the planning step: `scraper.py` `0b21b0a4…`, `otp_guard.py` `c4f846be…`.
  - Their diffs against the saved pre-edit copies contain only the four approved edits.
  - Post-edit hashes: `scraper.py` `fa206e3b…`, `otp_guard.py` `5dd01c49…`.
  - Feature B (`scrapers/idu_api/`) and feature C (`scrapers/rightmove/`) have no file modified in Phase 3.
- **CAT's 300 s timeout (the user's condition on Q4): not provable from the code. Decided 2026-12-24: option (a).**
  - **What Phase 3 bounds:** the queue wait, at most `IDU_QUEUE_TIMEOUT` (60 s) from arrival for both slots. Before Phase 3, a second IDU request in the same worker waited without limit on `_idu_operation_lock`, and one in the other worker could wait up to 180 s for the login lock. Under option A only one IDU browser job runs at a time, so the login lock is no longer contended by another IDU job.
  - **What it cannot bound:** the search itself, which Phase 3 does not change.
    - With a valid session, a run is a session check (≤ 55 s of timeouts) plus the search.
    - With a re-login it adds the login page (≤ ~50 s), the OTP send interval (≤ 90 s if an OTP was sent recently), the OTP email wait (≤ 120 s) and the dashboard wait.
    - The search has up to 3 attempts with page timeouts of 10–20 s each.
    - So a run with a re-login can exceed 240 s, and with up to 60 s of queueing the total could pass 300 s. Without a re-login a run is normally far shorter, but no run times have been measured (Q30).
  - **Options considered** (the user chose (a) on 2026-12-24):
    - (a) **Recommended:** keep 60 s. After deployment, read the `idu_browser` job lines (`queue_wait`, `run`, `total`; `tools/job_stats.py`). If `total` approaches 300 s, lower `IDU_QUEUE_TIMEOUT` in `.env` (no code change).
    - (b) Lower `IDU_QUEUE_TIMEOUT` now, for example to 30 s: more busy replies under load, which CAT retries after 300 s.
    - (c) A hard reply deadline measured from arrival. This is new behaviour not in this guide, and needs its own approval.
  - **Decision (user, 2026-12-24): option (a).** Conditions:
    1. Keep `IDU_QUEUE_TIMEOUT=60`.
    2. **Never claim that a whole IDU request is guaranteed to finish within CAT's 300 s.** The search and the OTP process remain unbounded; only the queue wait is bounded.
    3. Once deployment is separately approved, monitor the `idu_browser` job lines (`queue_wait`, `run`, `total`; `tools/job_stats.py`).
    4. If total request times approach 300 s, reduce `IDU_QUEUE_TIMEOUT` through `.env` and verify the effect.
    5. Do not change CAT's timeout.
    6. Do not add new deadline or cancellation behaviour (option (c) or similar) without separate approval.
- **Recorded for later phases (not fixed here, as instructed):**
  - **Open feature A issue (recorded at the user's request, 2026-12-24; Q35):** the PDF fallback name `IDU-{_ts}.pdf`, used only when TraceSmart gives no search id, can still collide when two runs finish in the same second. Not fixed in Phase 3; a fix needs the user's approval to edit `scrapers/idu/scraper.py`;
  - `SESSION_RESULT_DIR` is relative to the working directory: `/app/backend/output/…` in the container, `backend/backend/output/…` when run from `backend/` (pre-existing; Q27 kept it);
  - a pre-Phase-3 partial result file still makes the poll fail with HTTP 500, as before. Cleanup removes such files after the retention period;
  - the poll takes `session_id` from the path unchecked (pre-existing; FastAPI path parameters cannot contain `/`).
- **Tests (Windows):**
  - `tests/test_phase3_idu.py`: 36 tests. It covers:
    - option A in process and across 2 spawned processes;
    - other jobs still admitted while IDU queues;
    - the busy shape for all 4 reasons;
    - admission arguments;
    - immediate poll `processing`;
    - error and busy results;
    - the pending cap;
    - duplicates;
    - no per-request thread;
    - the task set;
    - an unexpected task failure;
    - a cancelled task;
    - shutdown and stop-signal restarting;
    - the shutdown/completion races (a), (b), and (c) across 2 processes;
    - the writer modes and no resurrection;
    - `_owner` stripped;
    - concurrent writers and readers;
    - the poll not blocked by a held lock;
    - cleanup retention and orphans;
    - legacy files;
    - the cleanup throttle;
    - `owner_alive` with a simulated `/proc`.
  - `scrapers/idu/tests/test_phase3_files.py`: 20 tests. It covers:
    - the atomic session save under concurrent readers;
    - the torn-read retry;
    - the OTP state write;
    - delete only under the lock (3 cases plus a source check);
    - constructor cleanup (3 failure points, plus the real-Chromium thread-reuse test);
    - screenshot names and consumers.
  - Both files repeated 8 times: all passed.
  - **Stage 1 `IduStartTests`: 20 consecutive passes of `tests/test_stage1_secrets.py`.**
  - Existing tests adjusted (test code only):
    - the Stage 1 IDU tests run inside a started module, with start and polls in one event loop (the job is now an asyncio task);
    - the Stage 4 poll test patches the throttled `_maybe_cleanup_sessions`;
    - the Phase 2 grep test now asserts no `run_in_executor(None` at all.
  - Feature B and the IDU module tests: 218 passed.
  - Full suite: **683 passed, 4 Linux-only skipped**.
- **Acceptance status:**
  - Met on Windows:
    - the grep (no `run_in_executor(None`, no per-request thread, the keeper starter unchanged and still commented out);
    - the Stage 8 items;
    - an immediate poll answers `processing`;
    - a completed result is never replaced by a shutdown error;
    - cleanup never deletes an active job's result;
    - response keys are unchanged;
    - the existing IDU tests pass;
    - the suite is green.
  - **Not met yet:**
    - (a) the IDU cross-process tests and the stop-signal tests on Linux (deferred to final testing);
    - (b) the 300 s condition cannot be shown without measurement. Decided: option (a), monitor after deployment (conditions above).
  - **Phase 3 must not be deployed before (a).**

**Combines:**
- Stage 8 (IDU limiter, sync route, `/idu/start` rewrite, guarded writer, safe cleanup, orphans, shutdown step 3);
- the IDU writers of 11b: atomic `save_session`, atomic `otp_guard._write_state` (P18), the torn-read retry in `load_session`, and `delete_session` moved under the login lock (Q7);
- 11d (`SESSION_RESULT_DIR` anchoring);
- the IDU part of 11f (`IDUScraper.__init__` cleanup);
- Stage 2's deferred IDU filenames;
- the three known `/idu/start` result-file races (Stage 5 status block): the in-place rewrite read as empty, `processing` written after the reply, and `stat()` outside `try`.

All of it is IDU code with one test harness (fake `IDUScraper`, no login), isolated from everything else.

**Prerequisites:**
- P2 (lifespan and `run_browser_job` wired);
- Q1 (option A or B), Q3, Q4, Q5b, Q7, and the 11d decision;
- **the user's approval to edit feature A files** (`scrapers/idu/scraper.py`, `otp_guard.py`), as in Stage 3, with a blob-hash proof that only the approved changes were made.

**Steps:**
- **3a** State-file hardening (11b IDU part). *Checkpoint "P3a".*
- **3b** IDU limiter (`IDU_BROWSER_SLOTS` for option A, or the local pool for option B) and the sync route on `run_browser_job`, with the busy result `{"status","error","traceback": ""}`. *Checkpoint "P3b".*
- **3c** `/idu/start`:
  - write `processing` before replying;
  - check the pending cap;
  - use `asyncio` tasks with a task set;
  - the job writes its own completion;
  - a guarded writer: striped lock, `create`/`update` modes, first terminal write wins, no resurrection;
  - an `_owner` record, stripped from poll replies;
  - cleanup off the event loop, at most once per 60 s;
  - orphans found by owner liveness;
  - shutdown step 3, and the restart error when the stop signal reaches a waiting task.
  - *Checkpoint "P3c".*
- **3d** `IDUScraper.__init__` cleanup on failure (with the L9 thread-reuse test), IDU evidence filenames, and the 11d anchoring if it was approved. *Checkpoint "P3d".*

**Files likely affected:**
- `backend/app/scrapers/service.py` (IDU parts);
- `backend/app/core/concurrency.py` (IDU pool selection, shutdown step 3);
- `backend/scrapers/idu/session.py`, `otp_guard.py`, `scraper.py`;
- tests in `backend/tests/` and `backend/scrapers/idu/tests/`.

**Tests:**
- the Stage 8 test list;
- the 11b IDU tests: torn read retried, delete only under the lock, concurrent writers never seen partial;
- the 11f constructor tests;
- `scrapers/idu/tests`, unchanged and green;
- the Stage 1 `IduStartTests`, which were flaky because of the in-place rewrite: **20 consecutive passes** of that file;
- the cross-process IDU tests on Linux at the end of the phase;
- no real login and no OTP email.

**Acceptance:**
- No `run_in_executor(None` and no per-request `threading.Thread` remain in `service.py`. The import-time keeper starter is unchanged, and its start call stays commented out.
- Every Stage 8 acceptance item holds.
- An immediate poll answers `processing`.
- A completed result is never replaced by a shutdown error.
- Cleanup never deletes an active job's result.
- The suite is green on Windows; the IDU cross-process tests pass on Linux.

**Risks:**
- OTP storms. The login lock and both cooldowns are kept exactly as they are, and nothing logs in during tests.
- Option A halves IDU browser throughput (`method=api` is not affected).
- Edits to feature A files.

**Rollback:** revert the P3 checkpoints. IDU goes back to today's paths, and P2 is unaffected.

**Must remain unchanged:**
- OTP fetch logic, the cooldowns and the login lock;
- the `/idu/submit-otp` deprecation reply and the `active_idu_sessions` bookkeeping;
- `method=api` and `resolve_idu_method`;
- response keys;
- no deduplication (Q10).

---

#### Phase 4: Reliability, deadlines and file safety (non-IDU)

**Combines:**
- 11a (child-maintenance per-run profile cleanup);
- 11b for the remaining writers: LR BG temp-file naming plus the per-path lock, PropertyData client temp naming, and the Rightmove session writer if it is written during requests;
- 11c (debug artefacts: unique names or "best effort", **no deletion**);
- 11e (artifact inventory, documentation only);
- 11f for the non-IDU scrapers (taxman constructor first, then each Appendix A scraper; L9 test);
- **11g** (LR BG atomic check-and-mark, separately approved);
- Stage 10 steps 2–4 (EIIR budget from arrival, **only if Q17 says deploy**);
- the LR portal auth-failure fix (only if P2 found one);
- Stage 2's deferred Rightmove filenames;
- `taxman_{salary}.json` (only if the user approves a change);
- any partial-reported-as-complete defect found in P2, each as its own step.

**Steps (each its own checkpoint, so it can be reverted or skipped on its own):**
- **4a** File writes and names: 11a, 11b, 11c, the Rightmove names, `taxman_{salary}.json`.
- **4b** Browser cleanup on failure, **grouped by risk** *(corrected 2026-12-24; was one scraper per checkpoint)*:
  - **4b-1 "P4b-taxman":** the confirmed constructor leak (`ListenToTaxmanScraper.__init__`, P20). Its own checkpoint, because it is a known defect with a specific fix.
  - **4b-2 "P4b-simple":** one checkpoint for the single-launch scrapers with a plain launch, use and close: council tax, LPS, EIIR, Nationwide, PropertyData evidence and child maintenance. The changes are the same `try/finally` (or `ExitStack`) pattern, so they are done together.
  - **4b-3, one checkpoint each,** because their launch handling is unusual: Parkers (shared persistent profile, Singleton-lock cleanup), Mouseprice (three launch blocks between HTTP phases), LR portal (two launch sites, single HMLR account) and Rightmove (one browser per proxy route; feature C, approval required).
  - **What stays individual inside a group:**
    - **tests:** each scraper has its own fault-injection test class, so a failure points to one scraper;
    - **rollback:** each scraper is a separate file, so any one scraper can be reverted from the group's saved diff (or with `git checkout -- <file>` against the checkpoint) without touching the others.
  - A scraper whose inspection shows it already closes everything correctly gets the test only, and no code change.
- **4c** LR BG duplicate-order protection (11g). It holds the lock only for the check-and-mark, never across the HMLR call. The `order()` part is added only if Q14 is answered yes. **This step is independent: deferring it does not block the rest of the phase.**
- **4d** EIIR pagination budget from arrival (Q17). An exhausted budget before the first search returns the error shape. The truncated contract stays exactly as it is.
- **4e** The 11e inventory table, presented with proposed retention periods for Q12. No code, no deletion.

**Prerequisites:**
- P2 (for 4d, and for the executor-thread test in 4b);
- Q14 (only the `order()` part of 4c), Q17 (4d);
- the user's approval to edit feature C's `scrapers/rightmove/scraper.py`;
- the `taxman_{salary}.json` decision.

**Files likely affected:**
- `scrapers/child_maintenance/scraper.py`, `scrapers/landregistry_bg/service.py`, `scrapers/propertydata/client.py`;
- `scrapers/rightmove/scraper.py` (with approval);
- `scrapers/eiir/scraper.py`, `scrapers/counciltax/scraper.py`, `scrapers/listentotaxman.py`;
- the other Appendix A scrapers (4b only, init and cleanup code only);
- `app/scrapers/service.py` (EIIR `arrival`);
- tests.

**Tests:**
- the Stage 11 lists (11a–d, f, g) and the Stage 10 list;
- for 4c: 8 threads and 2 processes poll one `<base>` → exactly one order; a read during the fake HMLR call answers within 0.2 s;
- the existing LR BG tests unchanged, including `test_polling_the_same_search_AGAIN_never_orders_twice`;
- the existing EIIR tests unchanged, including `test_pagination.py`;
- the full suite at the end of the phase, and the 4a and 4c cross-process tests on Linux.

**Acceptance:**
- Each step is green on its own.
- No response shape has changed.
- 4c: exactly one order per `<base>` under concurrency, and sequential results are byte-identical.
- 4d (if approved): the budget is measured from arrival, an exhausted budget gives an error and never a verdict, and `truncated` is present and accurate.
- 4b: nothing is left open after a failure at any initialisation step.
- 4e: the inventory is delivered, with no deletion implemented.

**Risks:**
- 4c touches a paid workflow. It has its own checkpoint, uses fakes only and makes no live order.
- 4d makes truncated "clears" more frequent (H3). That is why it waits for Q17, which uses the P2 `truncated` data.
- 4b touches the initialisation code of many scrapers. It adds `try/finally` only, with no logic, retry or timeout change. The grouping keeps one test class and one file per scraper, so a regression can still be isolated and reverted per scraper.

**Rollback:** per checkpoint.

**Must remain unchanged:**
- the EIIR verdict and error contract (D23);
- the LR BG `in_progress` semantics, apart from making the check atomic;
- no deletion beyond a job's own temporary profile (11a).

**Phase 4 decisions (the user, 2026-12-24):**
- **Q14:** leave LR BG `order()` unchanged; 4c does only the approved `poll()` check-and-mark. Basis: the read-only CAT check (PR17): CAT gives every order a fresh `message_id`, sends it once from a task that is never redelivered, and never orders from the collect path; the scraper's frontend sends no `message_id`.
- **Q17: deferred.** 4d is not part of Phase 4. The EIIR budget stays measured from search start; revisit with production timing data.
- **Q28: approved.** Unique suffix with the Stage 2 helper (done in checkpoint 1).
- **Q34(a): approved**, in 4b-3. **Q31 and Q34(b): deferred** to separate later work; each needs an exact response decision and a CAT compatibility check. They are not fixed as part of the reliability work.
- **Feature C: approved** for the Rightmove session-file atomic writes, unique screenshot names, debug-file handling and browser cleanup, done after checkpoint 5.
- **Q35: left open.** Feature A is not modified in Phase 4.
- **Q12:** after the 4e inventory. No automatic deletion or retention policy is introduced in Phase 4.

**Testing policy (the user, 2026-12-24, from checkpoint 3 on):** run targeted suites only: the directly affected tests and the relevant regression tests. The full Windows suite (`pytest scrapers tests` from `backend/`) runs only in the final verification phase. Each report states which tests were run and which were not.

**Approved order (one checkpoint at a time; each reported before the next starts):** 1. 4b-1 taxman (with Q28); 2. 4b-2 council tax, LPS, EIIR, Nationwide, PropertyData evidence, child maintenance; 3. 4a file safety (child-maintenance profiles, LR BG temp files and lock, PropertyData temp files, debug files); 4. 4c LR BG `poll()` check-and-mark; 5. 4b-3 Parkers, Mouseprice, LR portal (with Q34a); 6. Rightmove (feature C); 7. 4e disk inventory (no deletion). Conditions: hashes and copies before each checkpoint; fakes and temporary files only; targeted tests and the full Windows suite after each checkpoint; Linux deferred to final testing; no commit, push, deployment, restart or infrastructure change.

**Phase 4 status:**

| Checkpoint | State | Tests (Windows) |
|---|---|---|
| 1. 4b-1 taxman + Q28 | **Complete on Windows 2026-12-24, accepted by the user.** Not committed | 19 new (`tests/test_phase4_taxman.py`); 11 of them fail on the pre-edit code. Full suite 702 passed, 4 skipped |
| 2. 4b-2 | **Complete on Windows 2026-12-24, accepted by the user.** Not committed | 49 new (`tests/test_phase4_browser_cleanup.py`); 18 checks fail on the pre-edit code. Full suite 751 passed, 4 skipped |
| 3. 4a file safety | **Complete on Windows 2026-12-24 with both LR BG corrections (no write without the lock; every write locked, also without capacity control) and the Q36 `conftest.py`; formally accepted by the user 2026-12-24.** Not committed. Accepted parts: debug files as best effort, child-maintenance profiles, PropertyData temp files | 28 new (`tests/test_phase4_file_safety.py`). Targeted suites only (testing policy below): LR BG + file safety 52 passed; feature B + Phase 2 routes + LR BG in one run 164 passed; capacity control, atomic, Phase 3, Stage 1, Stage 4, stop-signal 216 passed + 4 Linux-only skipped; Phase 4 cp1–2, naming, PropertyData, EIIR 151 passed. Full suite not run (final verification) |
| 4. 4c LR BG `poll()` check-and-mark | **Complete on Windows 2026-12-24, accepted by the user 2026-12-24, including the fail-closed reply when the lock cannot be established.** Not committed. `poll()` only; `order()` unchanged. The two-process test still has to run on Linux (final testing) | 11 new (`tests/test_phase4_lr_bg_poll.py`, 63 subtests); 5 fail on the pre-edit code. Targeted suites only: the poll tests 5 runs in a row, 11 passed each; existing LR BG tests + poll + file safety 63 passed; capacity control, atomic, Phase 2 routes, Phase 3 IDU 195 passed + 2 Linux-only skipped. Full suite not run (final verification); Linux not run |
| 5. 4b-3 Parkers, Mouseprice, LR portal + Q34(a) | **Complete on Windows 2026-12-24, accepted by the user 2026-12-24 on its targeted tests.** Not committed. Still pending (not part of the acceptance): the full Windows suite, Linux verification, the LR portal paid-order / PDF download path, Q34(b) and the other deferred decisions, credential rotation and log review | 47 new (`tests/test_phase4_browser_cleanup_b3.py`, 19 subtests); 30 checks fail on the pre-edit code. Targeted suites only: new tests + Phase 4 cp1–3 tests, naming, Stage 1 secrets 193 passed; Phase 2 routes (LR portal) 38 passed. Full suite not run (final verification); Linux not run |
| 6. Rightmove (feature C) | **Plan approved 2026-12-24; complete on Windows 2026-12-24, accepted by the user 2026-12-24 on its targeted tests.** Not committed. Still pending: full Windows suite, Linux verification, the LR portal paid-order / PDF path; Rightmove live sign-in not tested (no live access authorised); debug-folder disk inventory (checkpoint 7). Only `scrapers/rightmove/scraper.py` (feature C) and `tests/test_naming.py` changed, as approved | 22 new (`tests/test_phase4_rightmove.py`, 11 subtests); 10 checks fail on the pre-edit code. Targeted suites only: new tests 3 runs, 22 passed each; feature C's own tests 20 passed; Phase 2 routes 38 passed; naming 29 passed. Full suite not run (final verification); Linux not run |
| 7. 4e disk inventory (no deletion) | **Inspection report approved 2026-12-24 (guide-only update); done 2026-12-24, accepted by the user 2026-12-24.** Checkpoint 8 not started (not authorised). The inventory is §C.14. Only this guide changed: no code, test, Docker or infrastructure file; nothing deleted, moved or renamed; no sensitive file opened | None needed (no executable change). Verified by hashes: 145 code, test and infrastructure files and all feature A, B and C files unchanged |
| Full Windows suite after checkpoints 1–7 | **Run 2026-12-24 (authorised): 859 passed, 4 skipped, 542 subtests, 0 failed, 0 errors** (156 s; `pytest scrapers tests -p no:cacheprovider -rfEs` from `backend/`; no live services). The 4 skips are the Linux-only tests (flock path, real `/proc`, two stop-signal integration tests), pending Linux verification. One warning: an existing `datetime.utcnow()` deprecation in `scrapers/listentotaxman.py` (unchanged code). Linux verification not run (final verification) | – |

**Checkpoint 1 record (4b-1, `scrapers/listentotaxman.py`):**
- `__init__`: `_pw`, `_browser`, `_context`, `_page` start as `None`; after `sync_playwright().start()`, the launch, `new_context` and `new_page` run in a `try` whose `except BaseException` calls `close()` and re-raises the original error. Log messages unchanged.
- `close()`: closes the browser (which closes its context and page), then stops Playwright, each in its own `try`; a close error is logged as before (`Error during close: …`) and never raised; `Browser closed.` is logged only when both succeed; a second call does nothing. Before, a browser close error skipped `pw.stop()`.
- `_save_json`: `evidence_name(f"taxman_{salary}", ".json")`, so the file is `output/taxman_{salary}_{YYYYmmdd_HHMMSS}_{8 hex}.json`. The file is still not returned to callers; responses are unchanged.
- Unchanged: scraping, retries, timeouts, the error result, the screenshot path.
- Tests: a reusable fake Playwright (`tests/_fake_playwright.py`, fail points `start`, `launch`, `launch_persistent_context`, `new_context`, `new_page`, `goto`, `screenshot`, and failing closes); a failure at each start step; close errors never replace the original error; navigation and screenshot failures; 50 failed starts on one reused executor thread, then a successful job; a real-Chromium L9 test (headless, `about:blank` only); unique JSON names under 8 threads. `tests/test_naming.py::TaxmanTests::test_json_name_unchanged` replaced by `test_json_names_for_one_salary_in_one_second_differ`.
- Checks: feature A, B and C files unchanged (hashes); no stray files in `output/`; CRLF kept. Pre-edit copies and hashes in the session scratchpad (`pre_phase4/cp1`).
- **For the 4e inventory:** taxman JSON files now accumulate (one file per job) instead of one file per salary being overwritten. They are recorded for 4e and Q12; no deletion is added.

**Checkpoint 2 record (4b-2):**
- **Inspection.** All six use `with sync_playwright() as p:`, so Playwright itself was always stopped (the L9 thread problem did not apply to them; the real-Chromium tests pass on the old code too and are kept as regression guards). The gaps found:
  - council tax and EIIR opened the context and page **before** the `try` whose `finally` closes the browser; child maintenance opened its first page before its `try`; a failure there skipped the explicit close;
  - LPS (the screenshot step) had no `finally`: any failure after launch skipped `browser.close()`;
  - in all six, an error raised by `close()` in the `finally` replaced the real error (e.g. EIIR reported `… close failed` instead of the navigation error);
  - Nationwide and PropertyData evidence already opened everything inside their `try`: only the close-error point applied.
- **Change.** New helper `scrapers/common/cleanup.py` `close_quietly_on_error(obj, what, log)`: when an error is already on its way out, a close error is logged (`Error closing the <what> after an earlier error …`) and the earlier error is kept; when nothing failed, a close error is raised exactly as a plain `close()` was. The start steps after launch (context, page) are wrapped in `try/except BaseException` that closes the browser (child maintenance: the context) and re-raises, so the error text callers see is unchanged. LPS's screenshot block gets a `try/finally`. Each `finally: browser.close()` / `context.close()` uses the helper.
- **Unchanged:** scraping logic, retries, timeouts, response shapes and error texts (verified per scraper), debug files, screenshot names, the child-maintenance per-run profile (its removal is 11a, checkpoint 3).
- **Tests.** One class per scraper with the same checks: a failure at each start step; a later failure (navigation; PropertyData: screenshot); a close error after an earlier error; a close error after a success (same result as before); a successful job; 50 failures then a success on one reused executor thread; a real-Chromium L9 check (headless, `about:blank` only). Helper tests. The fake Playwright gained an empty-page locator, `content()` and a fixed page URL. Debug files and profiles go to a temporary directory.
- **Checks:** feature A, B and C files and the checkpoint 1 file unchanged (hashes); line endings kept; no stray files. Pre-edit copies and hashes in the session scratchpad (`pre_phase4/cp2`).

**Checkpoint 3 record (4a: 11a, 11b, 11c for the non-feature scrapers):**
- **11a, child maintenance (`scrapers/child_maintenance/scraper.py`).** `_run_flow` now creates the run profile `run_{UTC %Y%m%d_%H%M%S_%f}_{8 hex}` (the random suffix keeps two runs started in the same microsecond apart; created without `exist_ok`, so the run owns it), runs the unchanged browser flow (moved as-is into `_run_flow_in_profile`), and in a `finally` calls `_remove_run_profile`, i.e. after `with sync_playwright()` has exited and the browser is closed. `_remove_run_profile` deletes only a `run_*` folder directly under `PROFILE_DIR` (`shutil.rmtree(ignore_errors=True)`); anything else is refused with an ERROR log; a folder that cannot be fully removed is left with a WARNING and never fails the job. Nothing else reads the profile (checked). Older `run_*` folders from before this change are **not** deleted (Q12). Results, errors and uploads are unchanged.
- **11b, LR BG (`scrapers/landregistry_bg/service.py`).** `_store_result` writes with `atomic_write_json` (unique temp name; was the fixed `<path>.tmp`) while holding `locks.path_lock` for the result file (the 16 striped lock files in `SCRAPER_LOCK_DIR`, shared with the IDU result writer; timeout `RESULT_LOCK_TIMEOUT_S` = 10 s). **Every write takes the lock (second correction, the user, 2026-12-24).** The lock dir is that of the running capacity control (`concurrency.settings()`, recorded at start-up before the lock directory is prepared); without capacity control (command line, standalone tests) it is the same `SCRAPER_LOCK_DIR` setting resolved as start-up does (`concurrency.resolve_lock_dir`) and created if missing. **Corrected at the user's review (2026-12-24): if the lock cannot be established (setting unresolvable, directory missing, uncreatable or unusable, or the lock not acquired within the timeout), nothing is written** — an unlocked write could replace a competing writer's result. `_result_lock` raises `ResultLockUnavailable` and `_store_result` handles it like any other failed store (the existing approach: a WARNING `Could not store the result for <message id>: result lock not acquired (<error type>); result not stored`, never raised). The message carries the error type only: no lock or results path and no result content. *(The first version wrote without the lock in that case; the user rejected it.)*
  - **Test-isolation issue found by the correction (Q36), resolved 2026-12-24 with the user's approval (option 1).** In the full suite, 4 existing LR BG tests (`tests/test_landregistry_bg_service.py`: two `OrderTests`, two `PollTests`) fail; alone they pass (24/24). Cause: earlier tests start capacity control with a temporary lock directory, shut it down and delete the directory, but `concurrency._state.settings` stays set (by design: settings persist after shutdown). One of them is feature B's test (Q33). The LR BG writer then finds a lock directory that no longer exists and, under the corrected rule, stores nothing. Production is unaffected (the lock directory exists while the app runs). Fix (verified first from a scratch plugin: full suite 778 passed, 4 skipped): new `backend/conftest.py`, test infrastructure only: (1) an autouse module-scoped fixture restores `concurrency._state.settings` and `stopping` after each test module; (2) an autouse session fixture points `SCRAPER_LOCK_DIR` at a temporary directory for the test session (removed afterwards), so the LR BG writer's standalone lock never uses `backend/output/locks`; every test that starts capacity control passes its own lock directory and is unaffected. The existing LR BG tests and feature B's files are unchanged; no production behaviour was changed for the tests. Unchanged: the bytes written (`json.dumps(res)`), the `in_progress` → final write order, `stored_result`, all `in_progress` logic (the atomic check-and-mark is checkpoint 4), "never raise" on a failed write. The lock is held only for the file write, never across an HMLR call (tested).
- **11b, PropertyData (`scrapers/propertydata/client.py`).** `_write_cache` uses `atomic_write_json` (unique temp per process, thread and call; was pid-only, shared by the threads of one worker). Two writers of one key: the last complete one wins (both hold the provider's answer for that key). Bytes, the `OSError` → WARNING behaviour and `cache_days = 0` are unchanged.
- **11c, debug files: documented as best effort, code unchanged (accepted by the user 2026-12-24).** `debug/eiir_last.html` and `debug/counciltax_last.html` stay plain overwrites of one fixed file: simultaneous jobs can overwrite (or, rarely, interleave) each other's debug output. They are diagnostic files, not the records used to prevent duplicate paid orders. They are debugging aids, never returned to callers. Not changed because (1) council tax quotes the file name in an error message (`No properties found - check debug/counciltax_last.html`), so a unique name would change a response and accumulate files; (2) an atomic replace was tried and reverted: the existing EIIR tests (`scrapers/eiir/tests/test_pagination.py`, `test_screenshot.py`), which this phase must keep unchanged, stub `builtins.open` for this write. Rightmove's `DEBUG_DIR` is checkpoint 6 (feature C).
- **Tests.** `tests/test_phase4_file_safety.py` (24): profile removal after success and after a failure at each step, only after Playwright stopped; other folders and older `run_*` untouched; 8 runs in one frozen microsecond get 8 folders; the deletion guard; an unremovable folder; real Chromium (persistent context, failed navigation, no network) leaves no folder. LR BG: same bytes; unique temps, none left; a failed write keeps the previous result; the striped lock is held; a writer waits for a held lock and then writes; locked without capacity control too (the setting resolved and the directory created); an uncreatable lock directory without capacity control writes nothing; a lock not acquired in time, an unusable lock directory and an unreadable lock setting each write nothing (a spy proves `atomic_write_json` is never called), keep the previous stored result and log safely; `order()` with a failing lock stores nothing and still returns its result; `order()` writes `in_progress` then the final result and the lock is free during the (fake) order; 8 threads × 50 writes with a reader (no failed or torn write); two spawn processes × 100 writes (valid final file). PropertyData: same bytes; 8 threads × 25 writes with a reader (no failed or torn write); a write error is logged; caching off. Debug files: names, content and the council tax message unchanged. On the pre-edit code 21 of these checks fail (including the thread tests: the old shared temp names made concurrent writes fail); the 4 lock-failure tests fail on the first (write-anyway) version. Two existing test lines updated: `tests/test_naming.py` now looks for the child-maintenance upload names in `_run_flow_in_profile`; `tests/test_phase4_browser_cleanup.py`'s profile test now expects the run profile to be removed.
- **Checks:** feature A, B and C files, the EIIR and council tax scrapers and the checkpoint 1–2 files unchanged since checkpoint 2 (hashes); line endings kept; no stray files (no lock directory created under `backend/output` by the tests). Pre-edit copies and hashes in the session scratchpad (`pre_phase4/cp3`).
- **For the 4e inventory (no deletion added):** older child-maintenance `run_*` profiles from before this change (still on disk); the debug "last" files (one each, overwritten); Mouseprice saved HTML (`evidence_name` per save, accumulates); the child-maintenance PDF download temp file in the system temp directory (left behind only if the download fails between create and delete); possible `*.json.tmp` leftovers in the LR BG results directory from the old fixed temp name; the PropertyData cache (expires by age on read, never deleted); the taxman JSON (checkpoint 1).

**Checkpoint 4 record (4c, Stage 11g `poll()` part, `scrapers/landregistry_bg/service.py`). Accepted by the user 2026-12-24, including the lock-failure decision: when `poll()` cannot obtain the shared lock it refuses and returns the existing busy reply (`code` `unreachable`, empty `stage`, the capacity-control-unavailable text), sends nothing to HMLR, writes nothing and logs only the error type; the lock is never bypassed (preventing duplicate paid orders takes priority).**
- **Change.** In `poll()`, for an EPD poll with a `<base>`, the check of the stored result and the `in_progress` mark now happen in one step, `_check_and_mark_epd`, under the same per-path lock as `_store_result` (checkpoint 3's `_result_lock`: the striped lock files in `SCRAPER_LOCK_DIR`, also without capacity control, 10 s timeout). Under the lock: read the stored result; if it shows the OC1 stage or `ok` / `no_document` / `in_progress` (the same conditions as before), return it unchanged; otherwise write the `in_progress` marker (`atomic_write_json`, same bytes as before) and release the lock. The HMLR call (`_poll`) then runs **without** the lock; the final result is stored by `_store_result`, which takes the lock again for that write only. A failed marker write is logged (`Could not store the result for <message id>: …`) and the poll goes on, as before.
- **Lock not established (new trigger, existing reply; for the user's confirmation).** If the lock cannot be established for the check-and-mark (lock directory unresolvable, missing, uncreatable or unusable, or not acquired within 10 s), `poll()` fails closed: nothing is read or written and HMLR is **not** called. It returns the approved Business Gateway busy reply (Q26: `code` `unreachable`, `stage` `""`) with the approved Q25 text for unavailable capacity control (`MSG_UNUSABLE`), identical to the route's reply when its lock directory is unusable (tested for equality). It logs a WARNING `LR BG poll for <message id> not started: result lock not acquired (<error type>); result not stored` (error type only, no paths or result content). Without this, a poll that could not take the lock would have to check and order unlocked, which is the double-order race this checkpoint removes. The response shape is existing and approved; what is new is that this situation produces it from `poll()`.
- **Unchanged:** `order()` (Q14); OC1-service polls and EPD polls without a `<base>` (same code paths as before; an OC1 poll with a `<base>` still writes `in_progress` without a check, through `_store_result`); `stored_result`; the response shapes and error texts of every other path; the D10 behaviour (a stuck `in_progress` still blocks re-ordering exactly as before); the final store; no retries added. The existing LR BG tests (`tests/test_landregistry_bg_service.py`, 24, including `test_polling_the_same_search_AGAIN_never_orders_twice`) are unchanged and pass.
- **Tests** (`tests/test_phase4_lr_bg_poll.py`, fake client, no network): 8 threads poll one EPD `<base>` at once with a fake `_poll` that sleeps and counts orders: exactly one order, every other caller gets the stored `in_progress` (or final) result; the same with 2 spawn processes; the lock is free during the fake HMLR call and a `stored_result` read then answers within 0.2 s with `in_progress`; the lock is taken twice per poll (check-and-mark, final store); a poll waits for a held lock and then decides on what it finds; lock failures (unusable directory, timeout) give no read, no write, no HMLR call and the busy reply, equal to the route's; sequential equivalence: 9 stored states × 7 calls compared field by field with a verbatim copy of the pre-11g logic (frozen clock); `order()`'s source unchanged. On the pre-edit code 5 of the 11 fail (the 8-thread race, the three lock-failure tests, the wait-for-held-lock test); the sequential tests pass on both, as intended. The 2-process test also passes on the old code on this laptop (the race window depends on timing); it is kept as the cross-process guard and still has to run on Linux. Helper `lr_bg_poll_same_epd` added to `tests/_phase4_child.py`.
- **Checks:** feature A, B and C files, `conftest.py` and the existing LR BG test file unchanged (hashes); line endings kept (LF); no stray files (no results under `downloads/landregistry/results`, no `backend/output/locks`). Pre-edit copy and hashes in the session scratchpad (`pre_phase4/cp4`).

**Checkpoint 5 record (4b-3, Stage 11f for Parkers, Mouseprice and the LR portal; Q34a). Accepted by the user 2026-12-24 on its targeted tests; overall Phase 4 completion still needs the full Windows suite, Linux verification and the LR portal paid-order / PDF download path check.**
- **Inspection.** All three use `with sync_playwright()`, so Playwright itself was always stopped. Gaps found:
  - **Parkers** (`scrapers/parkers/scraper.py`; one persistent context on the shared profile `chrome_profile/parkers/default`, serialised by the Parkers limiter): opening the page and applying stealth ran before the `try` whose `finally` closes the context; a close error in the `finally` replaced an escaping error.
  - **Mouseprice** (`scrapers/mouseprice_scraper.py`; three browser blocks): in the direct and proxy fetches the context, page and stealth ran before the `try`, and a close error replaced the real error (in the proxy fetch it could also replace the `ProxyFailedError` that drives the proxy retry); the screenshot block had no `finally`, so any failure skipped `browser.close()`.
  - **LR portal** (`scrapers/landregistry/scraper.py`): the browser was **never** closed explicitly on any path (only its context, on the success and no-results paths; on an error nothing was closed until Playwright stopped); **Q34(a):** if `launch` worked and `new_context` failed, the retry launched a second browser with the first still running.
- **Change.**
  - Parkers: the page and stealth steps are wrapped in `try/except BaseException` that closes the context (`close_quietly_on_error`) and re-raises; the `finally` uses the same helper. Unchanged: the profile path, the Singleton-lock cleanup, the launch retry, every result and message. Parkers' own `except Exception` still turns a flow failure into its error result **before** the `finally`, so a close error after such a handled error is still raised, exactly as before (Python clears the handled error before the `finally`); the helper keeps an error only when it escapes (e.g. a failed start step).
  - Mouseprice: in all three blocks everything after the launch is in one `try`; `except BaseException` closes the browser with the helper and re-raises; after a success the browser is closed with a plain `browser.close()`, as before. The `except` form (not `finally`) is used because `fetch_page` calls the direct fetch from inside its own `except` block (the fallback after all proxies failed), where a `finally`-based check would see that handled error and wrongly log a close error after a success. `fetch_page` is unchanged (its exception chaining is part of the `traceback` that `scrape_postcode` returns).
  - LR portal: a small context manager `_JobBrowser` is entered on the same `with` line as `sync_playwright()` (so the 450-line body is not re-indented). It holds the job's browser and closes it when the block ends, on every path, before Playwright stops. **Q34(a):** the launch retry calls `job_browser.close()` first, so the browser whose `new_context` failed is closed before the retry launches another; at most one browser per job at any time. Because the browser was never closed explicitly before, its close error is logged (`Error closing the LR portal browser (<type>: <message>)`) and never raised: it cannot turn a finished job into an error. The existing `context.close()` calls are unchanged (a context close error still gives `result.error`, as before). The retry, its log lines and all results are unchanged.
- **Unchanged:** scraping logic, retries, timeouts, response shapes and error texts; the stdout `[LR-DEBUG]` lines; screenshot and file names; Q34(b) (a displaced session still reads as `no_results`, deferred with Q31).
- **Tests** (`tests/test_phase4_browser_cleanup_b3.py`, 47 + 19 subtests): Parkers and the three Mouseprice blocks reuse the checkpoint 2 checks (each start step; a later failure; a close error after an earlier error; a close error after a success as before; a success; 50 failures then a success on one executor thread; real headless Chromium L9, no site opened). Extra: Parkers' handled error and its close-error behaviour as before, the launch retry, the shared profile path; Mouseprice's fallback path called from inside `fetch_page`'s `except` (close error after a successful fallback still raised; an earlier error kept), a non-fatal warm-up failure, proxy retries each closing their browser. LR portal (scripted portal page already signed in, search form shown, no documents offered, so no order step is reached): Q34(a) at most one browser, the first closed before the retry, also when the retry fails and when the first close fails; each start step; a later failure; a normal finish closes context, then browser, then Playwright; a context close error as before; a browser close error never changes the result; an interrupt still closes the browser; 50 failures then a success on one thread; real headless Chromium (bundled build, `new_context` injected to fail, no page opened): at the retry the first browser is already disconnected, and the same thread starts Playwright again. On the pre-edit code 30 checks fail (including the real-browser Q34(a) check); the behaviour-preservation checks pass on both. The shared fake (`tests/_fake_playwright.py`) gained `fail_times` (a step fails only so many times, so a retry can succeed); its default is unchanged.
- **Checks:** feature A, B and C files, `conftest.py`, the LR BG service and the existing naming and Phase 2 route tests unchanged (hashes); CRLF kept in the three scrapers; no stray files. Pre-edit copies and hashes in the session scratchpad (`pre_phase4/cp5`).
- **For the 4e inventory (no deletion added):** the Parkers shared profile (`chrome_profile/parkers/default`, kept by design for its cookies); the LR portal download directory (`downloads/landregistry`).

**Checkpoint 6 record (feature C, Rightmove: Stage 11f cleanup, 11b session writes, Stage 2 names, 11c debug files). Accepted by the user 2026-12-24 on its targeted tests.**
- **Approval and safeguards.** Separate approval of a pre-implementation plan (2026-12-24). `scrapers/rightmove/` is untracked feature C work, so git cannot restore it: a verified byte-identical copy and its hash were kept before editing (session scratchpad `pre_phase4/cp6`). Original SHA-256 of `scraper.py`: `1d03f9ac47553d966094c526da0bccc34ed8d1f3256c24d56a0e42935fe3d4c1` (unchanged through checkpoints 1–5); final: `ed77e4ed4a11c9105ea4af1659a35ee2b5ae421284f4a5dd888fa34396721695`. Targeted edits only (the file was not replaced); LF endings kept. `login.py`, `models.py`, `parser.py`, `__init__.py` and feature C's tests unchanged (hashes).
- **Changes in `scrapers/rightmove/scraper.py`:**
  - **`_run_in_browser` (11f).** Everything after the launch is in one `try`; `except BaseException` closes the browser with `close_quietly_on_error` and re-raises; after a success the browser is closed with a plain `browser.close()` (a close error raised, as before). Before, a close error in the `finally` replaced the real error, which (a) stopped `_with_retries` from trying the next proxy route after a `RightmoveBlockedError`/timeout, (b) lost `AddressNotFoundError`'s candidate list, (c) hid `LoginRequiredError`, so the sign-in run never started. The `except` form (not `finally`) is used because `_interactive_login_scrape` calls `_run_in_browser` from inside `scrape_sync`'s `except LoginRequiredError` block, where a `finally`-based check would read that handled error and log a close error after a success instead of raising it.
  - **Session writes (11b), both sites** (`_valuation_flow`'s refresh after an estimate; `save_session`, also used by `login.py`): `atomic_write_json(SESSION_FILE, page.context.storage_state())` instead of `storage_state(path=…)`. Same bytes (Playwright 1.44 writes `json.dumps(result)`, ASCII-only). Failure handling unchanged: the refresh logs `Rightmove: could not refresh saved session: …`; `save_session` raises. No lock: concurrent writers each hold a complete signed-in state (last complete write wins); readers only need a complete file.
  - **Screenshot names (Stage 2):** `evidence_name(f"rightmove_{postcode}", ".png")`, local clock as before.
  - **Debug files (11c):** one unique stem per save, `evidence_name(postcode_or_label, "")`; the `.html`, `.txt` and `.png` of a save share it. Still best effort (plain writes, failures logged); nothing deleted.
- **Unchanged:** proxy routes and retries, launch fallback, sign-in flow, valuation logic, response fields and error messages. Values that change: `screenshot_url` and `debug_html_path` carry the 8-hex suffix (local CAT checkout `a971f3ed` has no Rightmove reference; the frontend does not read `debug_html_path`; `API_DOCUMENTATION.md` not modified, as in Stage 2).
- **`tests/test_naming.py`:** the Rightmove exemption removed from `test_no_bare_second_resolution_names_left_in_scope` (approved); the scan now covers Rightmove and passes.
- **Tests** (`tests/test_phase4_rightmove.py`, 22 + 11 subtests; fake Playwright, temporary session file and debug folder, no network): each start step and a stealth failure close the browser with the same result as before; each flow error (blocked, address not found with candidates, sign-in required, other) gives the same result as before; a close error after an earlier error keeps it (candidates kept); a close error on a blocked route still lets the next route run; a close error after a success is raised as before, also on the sign-in run (`Sign-in window failed: browser close failed`, as before), and a close error no longer hides the headless run's sign-in error; an interrupt still closes the browser; 50 failures then a success on one thread; real headless Chromium (`new_context` injected to fail, no page opened) then the same thread starts again. Session: same bytes as Playwright's own write at both sites; a failure in Playwright's `storage_state` behaves as before at both sites; a failed write keeps the previous file and leaves no temp file; 8 threads × 25 writes with a concurrent reader never show a partial file. Names: screenshots and debug stems (postcode, `login_wall`, `auto_login_failed`) unique within one frozen second; each save's three files match; older debug files untouched; failures still non-fatal. On the pre-edit code 10 checks fail (the three close-error cases, the partial-session read and the two failure-injection tests that go through the atomic writer, and the same-second names).
- **Checks:** feature A and B and the other feature C files unchanged (hashes); `output/rightmove` untouched (30 files, nothing newer); no stray files.
- **For the 4e inventory (no deletion added):** `output/rightmove` debug files (about 19 MB; 30 files at inspection, of which 29 are debug files and 1 is `session.json`; accumulating one set per failed parse); `session.json` (auth cookies, kept by design).

---

#### Phase 5: Code-level resource optimisation (no RAM trade-off)

**Combines:**
- Stage 12 and 12b (thread-local `requests.Session` for the IDU API and PropertyData, closed at shutdown);
- 16a (parse each page once, with the R4 corrections);
- 16c (one S3 client per process);
- 16d (one `UserAgent` per process; proxy files cached by mtime; the `load_dotenv` part only if Q19a is yes);
- 16g (screenshot audit, documentation);
- 16e (only if Q19b allows; reclassified as log hygiene, §C.8 R5);
- optionally **5h**: shadow hit-rate logging for the two remaining result-cache candidates (§C.8 R1). It adds `cache_shadow=hit|miss` to the job line, using a per-worker in-memory set of key hashes with a TTL. It stores no result, logs no key and changes no behaviour, so data builds up before P6 decides on Stage 18.

**Prerequisites:**
- P2 (the lifespan, so sessions are closed at shutdown);
- P1 (the measurement method);
- Q19a and Q19b for their parts;
- feature B and C approval if `scrapers/idu_api` or `scrapers/rightmove` must be edited. The aim is to change only callers (`IDUApiClient(config, session=…)` already exists).

**Measurement:**
- Offline micro-benchmarks with `time.process_time()`: EIIR parse of its test fixtures before and after, the number of S3 client constructions, and how often the UA and proxy data are loaded.
- In production after deploy: the P1 method.
- **A change that does not lower CPU is reverted. A change that raises RAM is reverted.**

**Files likely affected:**
- `app/core/s3.py`, `app/scrapers/service.py`;
- `scrapers/propertydata/client.py`;
- `scrapers/eiir/parser.py`, `scrapers/counciltax/parser.py`, `scrapers/parkers/parser.py`, `scrapers/mouseprice_scraper.py`;
- `scrapers/landregistry/scraper.py` (UA; 16e);
- `scrapers/parkers/scraper.py` and `scrapers/rightmove/scraper.py` (proxy cache);
- `app/core/concurrency.py` (session-close registration).

**Tests:**
- the Stage 12 list: same-thread reuse, separate sessions per thread, `POST /reports` never retried, sessions closed at shutdown;
- 16a: each helper gives the same output from `html` and from the shared soup; a test that fails if a helper mutates a shared tree;
- 16c: one client for 8 concurrent uploads; the error path unchanged;
- 16d: one UA instance; one proxy read; exactly one re-read after the mtime changes;
- the full suite at the end of the phase.

**Acceptance:** identical outputs, lower CPU per operation (measured), RAM not higher, paid-call semantics unchanged, suite green.

**Risks:**
- A shared soup mutated by one helper (R4).
- A long-lived S3 client keeps credentials until restart. That is the same as today, because `s3.py` reads its env at import.
- `fake_useragent` thread safety (check it in the installed version; otherwise use one instance per thread).

**Rollback:** per item.

**Must remain unchanged:** scraping logic, timeouts, retries, evidence screenshots, response shapes, the IDU API token cache, and PropertyData's disk cache and 429/503 handling.

---

#### Phase 6: Measurement-gated and live-validated optimisation (opt-in per item)

**Combines:**
- Stage 13 (condition waits, one scraper at a time);
- 16b (`lxml`), 16f (Chromium flags);
- 17 (GC tuning);
- 18 (result cache, **narrowed**, §C.8 R1);
- 19 (warm browsers, **corrected**, §C.8 R2);
- 20 (RAM-backed scratch).

**Each item is decided by its gate.** "Not justified" is a valid and expected outcome, and is recorded here with the figures.

**Inputs:**
- the P1 launch benchmark and effective flags;
- **production data from P2 onwards, at least 2 weeks**: `job_stats.py` p50/p95 of `run_ms` and `queue_wait_ms` per scraper, busy rate, requests per scraper per day;
- the sampler's per-job CPU split (Python vs Chromium vs node) and per-job `anon` maximum;
- the shadow hit rate from 5h, if it was enabled.

| Item | Go/no-go (proposed thresholds; the user may change them) | Approval |
|---|---|---|
| 13 condition waits | Per scraper, in order of (p95 `run_ms` × requests per day); only scrapers with fixed waits on the success path | One approved live run per scraper (IDU and LR involve real accounts; ask each time) |
| 16f flags | P1 shows the effective flags differ from what the code intends | The user chooses the merged list. A change to the **effective** flags needs approved live runs comparing evidence |
| 16b `lxml` | Parsing is ≥ 10 % of that scraper's job CPU (measured), **and** real-shaped, PII-free fixtures exist | Equivalence tests; no live run |
| 17 GC | Python workers are ≥ 10 % of container CPU while jobs run | Env-gated, off by default |
| 18 result cache | Shadow hit rate ≥ 20 % over 2 weeks for that scraper, **and** Q20 approved for it | Q20 per scraper |
| 19 warm browsers | Launch CPU is ≥ 20 % of that scraper's job CPU, **and** measured `anon` headroom covers the warm browsers × 2 workers within Q18 | Q21, Q18 |
| 20 RAM-backed scratch | Measured `/tmp` write volume per job is material, **and** Q18 headroom exists | Q22 (deployment change; the user deploys) |

**Live-run batching:** an approved live session for one scraper validates **each** of that scraper's Phase 6 changes in sequence, each compared with the version before it (old → +13 → +19). Field values and evidence are compared at each step. A difference stops that change only. This cuts the number of approvals without mixing changes.

**Files likely affected:** per item, as specified in Stage 13 and §12.5–§12.6 with the §C.8 corrections. Item 20 changes `docker-compose.yml` and needs approval.

**Tests:** as specified per stage; live runs only as approved.

**Acceptance per item:**
- CPU per job lower by measurement;
- extracted values and evidence identical;
- RAM within the Q18 budget, set from measurements;
- the suite green.

**Risks:** see §C.8.

**Rollback:**
- 17, 18 and 19: env off switches (default off).
- 13 and 16b: revert per scraper.
- 20: Compose revert (by the user).

**Must remain unchanged:**
- the global browser cap;
- the evidence format;
- response contracts;
- no caching of personal or personal-financial data.

---

#### Phase 7: Final verification and resource controls

**Combines:**
- Stage 14 (as a recommendation; applying it needs approval);
- the "after" half of Stage 15;
- the final regression;
- a multi-process load test;
- Linux verification of everything changed since P1.

**What:**
1. **Full suite with pytest** on Windows and on Linux (the P1 WSL2 environment). The same test IDs must run on both. The soak below also runs in WSL2, bound to 127.0.0.1, not on the server.
2. **Load and concurrency soak with fake scrapers** under a real `uvicorn main:app --workers 2` in WSL2 (bound to 127.0.0.1, no external calls). The routes and pools are real; every scraper and client is a fake. Assert:
   - peak running jobs ≤ each pool's cap across both workers;
   - the waiting rooms are enforced;
   - API admission p95 is unaffected while the browser pool is full;
   - EIIR is admitted while IDU queues (the 2026-11-13 incident);
   - SIGTERM in the middle of a burst gives busy results within 1 s and a clean exit;
   - afterwards the free count equals the capacity in every pool, and no stray processes remain.
3. **Production "after" measurement** (the user runs it with the P1 method), compared with the P1 and P2 baselines:
   - CPU-seconds and peak `anon` per job, per scraper;
   - p95 `queue_wait_ms` and `run_ms`;
   - busy rate and truncated rate;
   - container CPU and RAM when idle and when busy.
4. **Resource-control recommendation (Stage 14, not applied):**
   - `mem_limit` = measured `anon` peak at full concurrency, plus headroom, plus tmpfs, `/dev/shm` use and warm browsers if adopted (§C.8 R6);
   - `cpus` from measured CPU-seconds per job × the target concurrency;
   - log rotation (`json-file`, `max-size`/`max-file`);
   - a healthcheck on `/core/health`.
   - **Additional host resources are recommended only if the measurements show the caps are routinely full while CPU or RAM is exhausted.**
5. Update this guide: final status, measured tables, closed prerequisites, remaining deferred items.

**Acceptance:** the §C.11 checklist.

**Risks and rollback:** no production change is made by Claude. Stage 14 values are the user's decision.

**Must remain unchanged:** everything in §C.3.

---

### C.8 Review of the existing proposals: corrections (binding; they override §4 and §12 where they differ)

- **R1. Result cache (Stage 18): narrowed because of personal data.**
  - **Taxman** (salary, pension, student loan), **Nationwide HPI** (a debtor's purchase price and date), **Parkers** (vehicle registration and value), **Mouseprice** and **Rightmove valuation** (the value of a debtor's home) are **removed** from the candidates. Their inputs and results are personal financial information about a case.
  - A SHA-256 of a low-entropy input (a salary, a postcode, a registration) can be reversed by trying every value, so hashing the key does **not** anonymise the file name or a log line.
  - Returning an earlier request's `scraped_at` and evidence screenshot for a new case is also an **evidence-integrity** problem.
  - **Remaining candidates:** only council tax by postcode and the Rightmove address list by postcode (postcode-level public data). They are subject to Q20, the 5h shadow hit rate, and a check that their inputs contain nothing person-level.
  - Their TTL must not exceed the retention of the evidence objects they point to, or cached answers would link to deleted screenshots.
  - Two identical requests at the same moment both running a job stays accepted.
- **R2. Warm browsers (Stage 19): design corrections.**
  - (a) "One close task per thread" at shutdown cannot work: a `ThreadPoolExecutor` cannot target a thread, so one idle thread may take two close tasks while another keeps its browser. Each browser must be closed **by its own thread**: either N close tasks that wait on a barrier of size N (with a timeout), so each lands on a different thread, submitted **before** `executor.shutdown`; or, if P1's PR6 check shows Chromium ends with its worker, rely on process exit.
  - (b) Idle warm browsers are Chromium processes **outside** the global cap. The container can hold the running jobs plus up to `SCRAPER_WARM_BROWSERS_PER_WORKER` × 2 idle browsers. State this, and size it within Q18.
  - (c) Each warm browser also keeps a Playwright **node driver** alive. Count it in RAM.
  - (d) `MAX_AGE` is checked only when the thread next runs a job (only the owning thread may touch its browser), so an idle browser can outlive `MAX_AGE` until its thread is used again. The count is bounded; the age is not, by design.
  - (e) Close the browser after **any** job exception, not only after "bad state" failures. This is simpler and safer.
  - (f) Go only if the P1 launch benchmark shows launch is a large share of job CPU (gate in P6).
- **R3. Memory figures are not measurements.**
  - Not measured: §3's 300–600 MB per job, §12.4's "idle Chromium 150–300 MB", "GC +5–15 %" and the "≈ 1–2.5 GB total at the defaults". None of them may be used for limits, budgets (Q18) or capacity decisions.
  - Method corrections:
    - `memory.peak` is the container's lifetime peak and cannot give a per-job figure. Use the sampled maximum of `memory.current` and `anon` over the job's window.
    - Page cache is reclaimable, so limits are sized from `anon`, not from `memory.peak` (the measured 4.5 GiB includes page cache).
    - Read the cgroup **from the host** rather than executing inside the production container.
- **R4. Parsing (16a, 16b).**
  - A shared soup is safe only if no helper **mutates** it (`decompose`, `extract`, `replace_with`, `clear`, `insert`/`append`, `wrap`/`unwrap`, attribute or `.string` assignment). Check each helper; a mutating one keeps its own parse.
  - Reuse `page.content()` only when no navigation, interaction or wait happens between the calls.
  - `lxml` equivalence shown on synthetic fixtures is weak evidence, because real pages are malformed in ways synthetic ones are not. That is why 16b moved to P6, behind a CPU-share gate. Keep passing `str` (not bytes), so encoding handling does not change.
- **R5. Debug output (16e) is log hygiene, not performance.**
  - 64 `print` calls per LR job and one small `*_last.html` write per run cost almost no CPU.
  - The LR portal step messages are used for troubleshooting, so they must stay visible at **INFO**. Only verbose lines, and any line that could carry a title number or address, go to DEBUG.
  - `SCRAPER_DEBUG_ARTIFACTS` defaults to **on** (today's behaviour) until Q19b.
  - Note for the 11e inventory: `debug/eiir_last.html` holds a real search result (personal data) on disk.
- **R6. Resource limits (Stage 14).**
  - Limits protect the neighbours by bounding the scraper. The risk falls on the scraper itself: an OOM kill of a Chromium or worker fails jobs, and an OOM kill of supervisord stops the container.
  - `mem_limit` must therefore include tmpfs, `/dev/shm` use and any warm browsers, and be sized from measured `anon` at full concurrency.
  - `cpus: 2.0` would throttle 4 concurrent browser jobs, lengthening them and raising the busy rate. Size it from measured CPU-seconds per job.
  - `memswap_limit = mem_limit` (no swap for the container) is right, given the host's full swap.
- **R7. Two workers.**
  - Everything kept in process memory is **per worker, × 2**: S3 client, UA, GC settings, the in-process LRU, warm browsers, thread-local sessions. Budgets must count both.
  - Anything that must hold container-wide (caps, cache entries) uses the file-based mechanisms of §2. No new per-process limit may stand in for a global one.
- **R8. Stage 21 (uvloop/httptools): deferred (D24).**
  - The event loop is idle almost all the time (few requests, long jobs), so the gain is negligible.
  - It adds dependencies and changes the loop under which the H1 signal hook was verified. It goes with D8 (dependency pinning), if ever.
- **R9. GC tuning (17).**
  - Workers are spawned, not forked, so `gc.freeze()` gives no copy-on-write benefit; the only gain is fewer collections.
  - Worth trying only if the Python workers' share of CPU is material (P6 gate).
- **R10. Testing cadence.**
  - "Full suite after every stage" (106 s now) is replaced by targeted tests per step and the full suite per phase (§C.6).
  - Linux runs are batched per phase for lock, signal, process and file code.
- **R11. Stage 15 step 3 (per-job cost in production).** "Single jobs with no other job running" cannot be arranged in production. Instead:
  - select the windows where the stats line shows exactly one browser job running, and attribute by time to that job's timing line;
  - report the sample count per scraper;
  - mark a scraper with too few clean samples "insufficient data", never an estimate.
- **R12. The live credential leak is a security issue, separate from this plan.** *(Corrected 2026-12-24: the first version recommended deploying Stages 1–5 right after the P1 Linux run.)*
  - Production still prints `OTP_EMAIL_PASS` on every LR portal request. Rotating it and reviewing historical logs are urgent user actions that do not wait for any phase (§C.2).
  - Committing, pushing and deploying Stage 1 (or Stages 1–5) are **three separate explicit approvals** (§C.9, A1–A3), handled through the user's normal deployment process. No phase gate implies any of them.
  - For information only: once deployed, Stage 1 stops the leak, and Stage 4 starts the timing data that P2–P6 use. Stage 5 is inert until P2.
- **R14. Linux verification runs in WSL2 with pytest** *(added 2026-12-24)*.
  - Not on the shared server (Q6), and never through `python -m unittest` discovery, which would silently skip the pytest-only tests (Phase 1 step 4).
  - WSL2 verifies kernel behaviour with pinned library versions, not the production image. That gap is recorded, not hidden.
- **R13. EIIR order.** The `truncated`/`pages_read` logging (P2) comes **before** the budget-from-arrival change (P4). Q17 asks how often truncation happens; it can only be answered with that data.

### C.9 Decisions and approvals required

**A. Before or during Phase 1**

| ID | Decision | Recommendation |
|---|---|---|
| Security (not a phase item) | Rotate `OTP_EMAIL_PASS` and review historical logs (§C.2) | Urgent; independent of every phase |
| A1 | **Commit** features A, B and C and Stages 1–5 (Stage 0 step 1) | The user's decision. Claude commits only when asked |
| A2 | **Push** | Separate explicit approval |
| A3 | **Deploy** (Stage 1 at least, to stop the leak) | The user's decision and action, through the normal process. Claude never deploys |
| Q6 | Where the Linux checks run | **Decided: WSL2 on the laptop.** No Linux testing on the shared server without explicit approval |
| Q6a (new) | Approve installing a WSL distribution (e.g. `wsl --install Ubuntu-24.04`) and, inside it, a pinned venv with pytest and Playwright 1.44.0's Chromium | Needed for Phase 1 step 4. **Approved and done 2026-12-25** (Ubuntu 24.04, §C.15.10) |
| Q16 | Server Uvicorn version | Optional read-only check by the user (`docker exec <container> pip show uvicorn fastapi starlette`). Otherwise it stays unknown, and the hook fails safe |
| Q23 (new) | Add `backend/conftest.py` with `collect_ignore = ["scratch"]` (closes the repo-root pytest gap) | Yes. *Note 2026-12-24:* `backend/conftest.py` now exists for Q36 (capacity-control test isolation only). It does **not** contain `collect_ignore`; Q23 itself is still open |
| Q30 (new) | May the user run the read-only measurement commands (host-side cgroup sampler, `free`, `uptime`, `docker stats`) on the server? This is measurement, not testing | Needed for production figures (Phase 1 step 5, Phase 6 gates, Phase 7). Without it, those stay "not measured" |

**B. Before Phase 2**

| ID | Decision | Recommendation |
|---|---|---|
| Q2 | Documented concurrency limits for IDU API, PropertyData, LR BG | **Resolved 2026-12-24 with Q24:** no documented provider limits were given, so the provider pools default to 8 (Q8) |
| Q24 (new; Stage 5 review item 1) | Approve the valid ranges for settings (`.env.example`) | **APPROVED by the user 2026-12-24:** all listed ranges. Provider pools default to 8. An invalid value logs an ERROR and uses the default |
| Q25 (new; Stage 5 review item 3) | Approve the fail-closed busy text | **APPROVED by the user 2026-12-24, exact text:** `Service busy: capacity control is unavailable on this server. Please retry later.` |
| Q26 (new; Stage 6, §2.6) | Busy `code` for LR BG (one that tells CAT nothing was sent to HMLR) and for IDU API | **APPROVED by the user 2026-12-24:** LR BG order and poll return `code: "unreachable"`, `stage: ""`. IDU API returns `code: "busy"`. (Basis: the P1 CAT check, §C.13. **Not `transport`**, which CAT can read as FAILED or UNKNOWN) |
| PR9 | Review the complete-result table (§C.12) | **APPROVED by the user 2026-12-24** as the Phase 2 test definition. The existing incomplete-result issues remain for Phase 4 / Q31 |
| Q31 (new) | Fix the pre-existing "complete-looking but incomplete" gaps in §C.12? Where, and in what order? Each fix changes a response body (an error where there was none) | Yes: a separate approved correctness step in P4, one group at a time, child maintenance first. Each fix is an approved exception to the exact-baseline rule. **Deferred by the user 2026-12-24** to separate later work; each fix needs an exact response decision and a CAT compatibility check. **Batch 3 (approved 2026-12-24): done on Windows, the Business Gateway items after the user approved `transport`/`unknown` (F8 and F9 in a third session, F10 in a fourth); 3a-6(ii) deferred; §C.15.9** |
| Q33 (new; raised in Phase 2) | Approve a test-only edit to feature B: `scrapers/idu_api/tests/test_idu_api.py::test_run_idu_api_search_builds_config_and_runs` must start the concurrency module (temp lock dir) before calling `run_idu_api_search`, and shut it down after. Today it calls the route outside the app's lifespan, so it gets the busy "stopping" result | **APPROVED by the user 2026-12-24 and done** (test code only; §C.7 Phase 2 status) |
| Q34 (new; raised in Phase 2) | LR portal fixes found in Phase 2 step 0: (a) a second browser can be launched when `new_context` fails after a successful `launch`; (b) a session displaced after the search returns `error: "no_results"`, which reads like "no title found" | Fix both in P4 (11f for (a); a Q31-style correctness step for (b), which changes a response body). Not changed in Phase 2. **Decided by the user 2026-12-24:** (a) approved, in 4b-3; (b) deferred with Q31. **(a) done on Windows 2026-12-24 (Phase 4 checkpoint 5). (b) approved and done on Windows 2026-12-24 in batch 3 (3b-1a, §C.15.9)** |
| Q32 (new) | Policy: legitimate empty results (council tax, Rightmove addresses, LPS, sale histories); whether an IDU `{}` section means clear; whether evidence is ever required; which Parkers prices are mandatory | The user's decision. Until decided, today's behaviour stands. **Split into Q32-1 … Q32-11 with recommendations in §C.15.9 (2026-12-24); approved as a set by the user 2026-12-24 and applied in batch 3** |

**C. Before Phase 3**

| ID | Decision | Recommendation |
|---|---|---|
| Q1 | IDU browser: option A (1 container-wide) or B (1 per worker) | **APPROVED by the user 2026-12-24: option A**, one IDU browser job container-wide |
| Q3 | Does CAT call `/idu/start` and `/idu/result`? | **Answered 2026-12-24 by a read-only check of CAT `staging` `a971f3ed`:** no. CAT calls only `GET /api/scrapers/idu` (`platform/scrapers.py` ~362), with `API_TIMEOUT_IDU` default 300 s (`settings.py` ~1796). `/idu/start` is used only by this repo's frontend |
| Q4 | `IDU_QUEUE_TIMEOUT` of 60 s | **APPROVED by the user 2026-12-24: 60 s.** The 300 s condition cannot be proved from the code; the user chose option (a): keep 60 s, monitor the `idu_browser` job lines after deployment, lower it through `.env` if totals approach 300 s. No guarantee is claimed for the whole request; no new deadline or cancellation without separate approval (§C.7 Phase 3) |
| Q5b | `IDU_START_MAX_PENDING_PER_WORKER = 4`: "waiting only" or "waiting + running"? | **APPROVED by the user 2026-12-24: waiting + running** |
| Q7 | IDU session hardening even under option A | **APPROVED by the user 2026-12-24: yes** (including the `session.py` atomic write and torn-read retry) |
| Q27 (new; 11d) | Should `/idu/start` results survive container restarts (anchor `SESSION_RESULT_DIR` on the volume)? | **Decided by the user 2026-12-24: no.** No persistent result storage |
| Approval | Edit feature A files (`idu/scraper.py`, `otp_guard.py`) | **APPROVED by the user 2026-12-24 for four edits only:** atomic `otp_guard._write_state`; no unlocked expired-session delete in `scraper.py`; cleanup when `IDUScraper.__init__` fails partway; unique IDU screenshot names (Stage 2 helper). Done; proof in the Phase 3 status block |

**D. Before Phase 4**

| ID | Decision | Recommendation |
|---|---|---|
| Q14 | LR BG `order()` duplicate check as well | **Decided by the user 2026-12-24: no.** `order()` stays unchanged; 4c does only the `poll()` check-and-mark (PR17: no caller repeats a `message_id`) |
| Q17 | Deploy the EIIR budget measured from arrival? | **Deferred by the user 2026-12-24.** Not in Phase 4; the budget stays measured from search start. Revisit with production timing data **2026-12-25 (the user, Batch 5): stays closed; the CAT contract is not changed.** Batch 4's analysis (§C.15.14): an arrival budget turns CAT timeouts (safe) into truncated clears (unsafe, H3) unless CAT reads `truncated` or a truncated no-match returns `error`. Evidence tooling: `tools/job_stats.py --caller-timeout-ms` |
| Q35 (new; Phase 3) | **Open feature A issue:** the IDU PDF fallback name `IDU-{_ts}.pdf` (no search id) can collide within one second. Fix with the Stage 2 helper? | **Approved 2026-12-24 (the exact 3-line feature A change); done in batch 2** (§C.15.8). *Earlier:* left open, feature A not modified in Phase 4 |
| Q28 (new) | Rename `output/taxman_{salary}.json` (collides on equal salaries)? | **APPROVED by the user 2026-12-24; done in Phase 4 checkpoint 1:** Stage 2 unique stamp. The files now accumulate; recorded for the 4e inventory |
| Approval | Edit feature C's `scrapers/rightmove/scraper.py` (filenames, session writer) | **APPROVED by the user 2026-12-24:** session-file atomic writes, unique screenshot names, debug-file handling and browser cleanup; after Phase 4 checkpoint 5. Pre-implementation plan approved 2026-12-24 (with removing the Rightmove exemption from `tests/test_naming.py`); **done on Windows 2026-12-24 (checkpoint 6)** |
| Q12 | Retention periods per artifact type | After the 4e inventory; nothing is deleted before then. **The inventory and proposed periods are in §C.14 (2026-12-24). Proposals only: no period is approved and no deletion is implemented. **The user's position (2026-12-24): do not approve deletion or retention automation yet.** Preconditions: (1) keep the LR PDFs and screenshot evidence until CAT's actual retrieval and retention requirements are confirmed; (2) agree a retention policy for financial and personal data (taxman, debug, IDU and other case evidence) before anything is deleted; (3) never delete LR BG stored results without a replacement duplicate-order protection (superseded by F10-d, approved 2026-12-24: **LR BG stored results are never deleted automatically; a permanent restriction**); (4) obtain server measurements before setting storage limits or lifecycle policies. All existing artifacts stay untouched** |
| Q36 (new; Phase 4 checkpoint 3) | Test isolation: capacity-control settings recorded by earlier tests (incl. feature B's) point at deleted temporary lock directories, so the corrected LR BG writer refuses to store in 4 existing LR BG tests when the whole suite runs. Where may the reset go? | **APPROVED by the user 2026-12-24: option 1, a minimal `backend/conftest.py`** (restores the capacity-control settings after each test module; isolated temporary `SCRAPER_LOCK_DIR` for the session). Test infrastructure only; existing LR BG tests and feature B unchanged. Done |

**E. Before Phase 5**

| ID | Decision | Recommendation |
|---|---|---|
| Q19a | Remove the per-request `load_dotenv()` calls (ends picking up `.env` keys added without a restart) | **Decided 2026-12-24: do not implement** (the calls stay) |
| Q19b | `SCRAPER_DEBUG_ARTIFACTS` default | **Decided 2026-12-24: on (today's behaviour); implemented in batch 2** |
| Q29 (new) | Enable 5h shadow hit-rate logging for council tax and the Rightmove address list | **Deferred by the user 2026-12-24** until the result-cache (Stage 18) decision is made **2026-12-25: implemented off by default in Batch 4 (`app/core/cache_shadow.py`, `SCRAPER_CACHE_SHADOW`, §C.15.14); the user decided not to enable it in production yet (Batch 5).** |

**F. Before Phase 6 (per item)**

| ID | Decision |
|---|---|
| Q18 | RAM budget, set from P1, P2 and P7 measurements (no estimates) |
| Q20 | Result cache per scraper, narrowed to the R1 candidates, with TTL |
| Q21 | Warm browsers, and how many per worker |
| Q22 | RAM-backed scratch: tmpfs `/tmp` or `/dev/shm`, and size |
| Live runs | Each Stage 13, 16f or 19 live validation, per scraper |

**G. Phase 7 and any time**

| ID | Decision |
|---|---|
| Stage 14 | Container limits, log rotation, healthcheck: values from measurements, then the user's approval |
| RR (2026-12-25, §C.15.12) | Release-readiness decisions:<br>- RR3: the safe `.dockerignore` additions (`backend/static/`, `**/.env.*` with `!backend/.env.example`, `frontend/node_modules/`, `frontend/dist/`); `*proxies.txt` only after the operator check and a runtime mount;<br>- RR4: the logging policy, then per-scraper changes;<br>- RR6: IDU setting validation (feature A);<br>- RR7: retire `deploy.sh`;<br>- RR9: `openpyxl`, only if the export is wanted;<br>- RR10: the `.gitignore` BOMs;<br>- RR1: optionally pin `python:3.12-slim-trixie` or a digest, with D8. **Never pin bookworm** | Recommendations in §C.15.12 section 5. RR8 goes with Q23 (deferred). **2026-12-25: RR3 (without `*proxies.txt`), RR4 (the policy as written), RR6 and RR7 approved and implemented (§C.15.13).** Open: RR3's proxy part, RR9, RR10, RR1 pinning |
| Q13 / D20 | nginx access-log format without query strings. *Assessed 2026-12-25; **approved and applied to `nginx.conf` the same day** (not deployed), verified with nginx 1.24 in WSL (batch LR-1, §C.15.11). The error log is not covered: S2, open* |
| User actions | §C.2 items 1–4 |

### C.10 Deferred work (not approved; detail in §9)

- **Unchanged:**
  - D2–D7 and D9–D11: no broker or queue, no extra containers or workers, no HTTP 503, no move of credentials out of query parameters, no resource blocking. Also D9 (dead `base.py`), D10 (stuck `in_progress` recovery) and D11 (frontend polling).
  - D13–D23: neighbours, stop settings, IDU option C, Mouseprice slot narrowing, external watchdog, fair scheduling, `/idu/start` deduplication, nginx log format, total deadlines beyond EIIR, retention beyond 11a, and the EIIR verdict contract.
  - D8: dependency pinning.
- **Moved into the plan:** D1 (warm browsers) → P6 item 19, gated and corrected (R2). D12 (S3 client reuse) → P5.
- **New:**
  - **D24:** uvloop/httptools (old Stage 21), with D8.
  - **D25:** caching of personal or personal-financial lookups (taxman, Nationwide, Parkers, Mouseprice, Rightmove valuation; R1). Not proposed.
  - **Not deferred but excluded for good: F10-d (2026-12-24).** Automatic deletion of LR BG stored results is never to be built (a permanent restriction, not deferred work; §C.14 row 3).
  - **D26 (2026-12-24):** one shared fake_useragent generator per process (16d, LR portal and Mouseprice). Evaluated in batch 2: about 22 ms CPU saved per build, but 18.5 MB held per worker (about 11 MB more process memory after 20 jobs), so it was reverted under the Phase 5 rule (§C.15.8). **Deferred by the user, not approved; do not reintroduce.** Reconsider only if batch 6 measurements show user-agent generation is a meaningful CPU bottleneck and the RAM trade-off is justified.
  - **S2 (2026-12-25, open security issue, not deferred work):** nginx's error log writes the full request line, its query string (names, dates of birth, addresses, credentials if a caller sends them) and the referer whenever an upstream request fails (for example a 502, or a 504 after `proxy_read_timeout`). Its format is fixed, so the access-log change (Q13 / D20) does not cover it. Shown in WSL (§C.15.11). The fix is architectural: stop sending sensitive inputs in URLs (D6, which changes CAT). It needs its own design and approval.
  - **D27 (2026-12-25, known limitation, recorded; no change):** with uvicorn 0.54.0 on Python 3.12.1 or later, a second SIGINT does not end a single uvicorn process at once while a request is still open. Uvicorn skips the application shutdown, then waits for open connections (asyncio `Server.wait_closed()`), and the process ends when the last open request ends. This is independent of the project's hook. SIGTERM (Docker, supervisord) is unaffected, and both escalate to SIGKILL. Verified in batch V (§C.15.10).

### C.11 Final verification checklist (all must hold at the end of Phase 7)

- [ ] `grep -n "run_in_executor(None" backend/app/scrapers/service.py` returns nothing. No per-request `threading.Thread` remains.
- [ ] Every Chromium launch in a request path holds exactly one global slot (Appendix A grep reconciled). The IDU, LR portal and Parkers limiters hold across both workers.
- [ ] API jobs run on `API_EXECUTOR` with provider pools, and are never delayed by a full browser pool.
- [ ] Waiting is bounded in time and in number. Busy results use each route's existing shape with `error`, and HTTP 200 (the agreed busy contract, §2.6).
- [ ] Apart from the agreed busy results, every route's HTTP status and response body structure equal its pre-change baseline (P2 step 0, and the equivalent baselines captured in P3 and P4) for success, error and unexpected-exception cases.
- [ ] Unexpected exceptions give exactly the step-0 (P2) fixtures (M1).
- [ ] No result short of complete (PR9 table, §C.12) is returned without `error` on any path this plan changed. The §C.12 pre-existing gaps are either fixed (Q31) or listed as open, never silently accepted. EIIR's truncated contract is unchanged, `truncated` is present, and the limitation is recorded (H3, D23). *(Batch 3, 2026-12-24: fixed on Windows except those recorded as not implemented; Gateway F8, F9 and F10 done on Windows, §C.15.9.)*
- [ ] No LR BG order is sent without its stored `in_progress` marker; no LR BG stored result is deleted automatically (F10-d, permanent); a missing or unreadable record is never read as "nothing was ordered" (F10).
- [x] The lifespan, the stop-signal hook and shutdown work. The hook is verified in WSL2 with the pinned Uvicorn, and on the server's version if the user ran the PR14 check; otherwise its fail-safe is recorded. *(Batch V, 2026-12-25: verified in WSL2 with uvicorn 0.54.0; PR14 not run, so the fail-safe applies; D27 recorded; §C.15.10.)* `/idu/start` results are never lost or resurrected, and orphans are rewritten.
- [ ] Atomic writes use unique temp names everywhere listed in 11b. Multi-writer files are serialised. LR BG places exactly one order per `<base>` under concurrency. *(Batch V, 2026-12-25: the two-process Gateway poll and the file-safety tests pass on Linux, §C.15.10.)*
- [ ] No browser object is left open after a failure at any initialisation step (11f, including IDU and taxman).
- [ ] No secret, credential, query string or personal data in application logs, the access log, error responses or caches (sentinel tests green). *(2026-12-25: the nginx access log is fixed, not deployed (§C.15.11). Still open: personal data in application logs (RR4 and F5) and nginx's error log (S2); inventory and proposed policy in §C.15.12. Batch 3, 2026-12-25 (§C.15.13): application logs done (RR4: source fixes, request IDs, request-scoped masking, sentinel tests green on Windows and Linux). Still open: nginx's error log (S2/D6) and historical logs.)*
- [x] *(Batch V, 2026-12-25, §C.15.10: Linux 1030 passed + 2 Windows-only skips; Windows 1028 passed + 4 Linux-only skips; the same 1032 test IDs. Re-run on the reconciled tree after LR-1 and the release-readiness review, 2026-12-25, §C.15.12: Linux 1057 passed + 2 Windows-only skips; Windows 1055 passed + 4 Linux-only skips; 702 subtests each; the same 1059 tests. After Batch 3, 2026-12-25, §C.15.13: Linux 1098 passed + 2 Windows-only skips; Windows 1096 passed + 4 Linux-only skips; 909 subtests each; the same 1100 tests.)* The full suite is green on Windows **and** Linux. The count has not dropped without explanation, and there are no Linux-only skips on Linux.
- [x] *(Batch V, 2026-12-25: 32 of 32 checks, §C.15.10.)* The multi-process soak (P7 step 2) passes: caps, waiting rooms, API isolation, EIIR not starved, SIGTERM in mid-burst, no leaked slots or processes.
- [ ] Measured before and after figures are recorded (CPU-seconds and peak `anon` per job per scraper, p95 waits and run times, busy rate, idle and busy container figures). Every kept optimisation shows lower CPU and no higher RAM.
- [ ] The Stage 14 recommendation is based on measurements only. Nothing is applied without approval.
- [ ] Routes, parameters, keys, types and status codes are unchanged. Features A, B and C are intact. CAT, nginx, supervisord and Compose are unchanged except where the user approved a change.
- [ ] This guide's status (§C.2) and every phase's status are updated. Remaining deferred items and open decisions are listed.

### C.12 Complete-result table (PR9; written in Phase 1, 2026-12-24)

**How this was produced:** read-only inspection of the working tree (many of these files hold uncommitted changes, so line numbers refer to the working tree, not HEAD). No scraper behaviour was changed, and no test, script or network call was run for it. The most serious findings were checked in the code a second time: child maintenance, Mouseprice and Parkers.

**Facts that apply to every route:**
- `scraper_response` (`app/urls.py`) always returns **HTTP 200**. A caller can tell a failure only from the body.
- A `success` key is serialised only by Rightmove valuation, PropertyData and LPS. Elsewhere `success` is a Python property that `asdict()` leaves out, so the caller sees only `error`.
- `app/scrapers/base.py` (`ScraperEngine`) is imported nowhere. It is dead code; ignore it.

**How to read this table:**
- **"Complete"** is the definition the P2–P4 tests use: a result that falls short of it must carry `error`.
- **"Gaps today"** lists *pre-existing* paths that return without `error` although the result is short of complete. They predate this plan and violate the C.3 rule. **Phase 1 does not fix them** (no behaviour change). Whether and where to fix them is decision Q31 below.

| Route (result type) | Complete means (all must hold) | Gaps today (pre-existing; no `error` although short of complete) | Existing guards and tests |
|---|---|---|---|
| `/scrapers/taxman` (`TaxResult`) | `payslip` non-empty; Gross Pay reconciles with salary × periods; Total Tax Due, National Insurance and Net Wage present and parseable; every requested form input actually applied | Form inputs that fail to apply only log a warning (`_select`, `_fill`, `_checkbox`). Student loan, pension, tax code, region and similar options can stay at the site default, while Gross Pay still reconciles. Only Gross Pay is verified. The fallback parser can return a subset of rows. Rental rows are unchecked | Gross Pay reconciliation (`listentotaxman.py`, "the one check that catches a false 'success'"); `scrapers/tests/test_listentotaxman_reconciliation.py` |
| `/scrapers/counciltax` (`CouncilTaxResult`) | At least one property, each with a valid band letter and `annual_amount` > 0, taken from the results table | Rows with a blank band or `annual_amount` 0.0 are accepted. Rows can come from *any* table on the page (`parser.py`). The results-table wait only warns | No rows gives an error. No tests |
| `/scrapers/parkers` (`ParkersResult`) | `error` is None and the valuation prices are present (which of the five are mandatory is Q32) | The success return does not check prices: if the price boxes are not matched, every price is None and there is no error. `success` means only "no error" | Error codes `not_found`, `navigation_error`, `extraction_error`, `scraper_error`. A screenshot upload failure fails the whole result (evidence effectively required). No tests |
| `/scrapers/mouseprice` (dict) | `number_of_sales`, `average_price` and `avg_psqm` all parsed (not `"N/A"`) | **`parse_success: False` comes back with no `error` key at all**, including an Anubis or bot page that never cleared. One stat out of three is enough to set `parse_success` True. The area-page fallback fills only two stats | `no_results: True` (meant as legitimately "no sales data") has no `error`; its homepage-redirect heuristic is fragile. No tests |
| `/scrapers/nationwide` (`NationwideResult`) | `from_value`, `to_value` and `percentage_change` all non-empty | `error` is set only when from-label, to-label *and* percentage are all empty, so partial figures pass. The percentage is taken by position (`dds[2]`) | No tests |
| `/scrapers/rightmove` (`RightmoveResult`) | `estimate` present (the existing serialised `success`). Range, history and change fields are optional | None that hide a failure. A legitimate "no estimate" and a parse failure both return an error (safe, but indistinguishable) | `rightmove/tests/test_parser.py`, `test_reveal.py` (a login wall raises) |
| `/scrapers/rightmove/addresses` (dict) | At least one address with a `details_url` | None. "No addresses at this postcode" is reported as an error (safe; Q32) | No tests for this route |
| `/scrapers/propertydata/valuation` (`PropertyValuation`) | `estimate_value` not None (the existing serialised `success`) | None material. `no_estimate` is an error; `nearby_sales` is supporting evidence and explicitly "NOT a valuation" | `propertydata/tests/test_propertydata.py` |
| `/scrapers/lps` (`LpsResult`; `error` defaults to `""`) | `error` empty, `properties` non-empty, every results page read, and every property's detail fetched without error | Zero results gives `error: ""` and no message (legitimate empty and failure look the same). **Pagination stops silently at `max_pages=3`** with no flag. Detail-page errors stay nested in `property_details[i].error`. The screenshot is of the search page, not the results. A failure before the `try` returns a different shape (`results`, not `properties`) | No tests |
| `/scrapers/landregistry` portal (`LandRegistryResult`) | `title_number` present; every requested document's PDF downloaded; when the register is requested, `register_data` parsed with no `parse_error`, and sections A and B found (C may legitimately have no entries) | **Neither PDF link found** returns an empty result with no error. The register was requested but only the title-plan link exists. Checkbox and title/address/tenure extraction failures are swallowed. A PDF parse failure goes only into `register_data["parse_error"]`. Missing section headings give empty sections with `parse_error: None` | `"no_results"`; download errors. No tests |
| LR BG order, `/landregistry/poll`, `/landregistry/result` (dict, `code` contract) | `code == "ok"` with `register_local_path` and parsed `register_data`; if a title plan was ordered, it is present. `pending` and `title_only` are deliberately error-free (callers branch on `code`; CAT does) | `ok` ignores a missing title plan and register parse problems. **An exception outside the caught types escapes, gives HTTP 500, and leaves the stored result `in_progress` forever** (no try/finally in `order()` or `poll()`): a reliability bug for P4 (with 11g) | `code` contract (`landregistry_bg/service.py` docstring); `tests/test_landregistry_bg_service.py` |
| `/scrapers/eiir` (`EiirResult`) | `error` is None and `truncated` is False | **Documented exception (H3, D23; unchanged by C.3):** a time-budget or backstop truncation returns `not_on_register` with `error=None` and `truncated=True`. With no printed total, `total_records` is None and the row-count backstop is skipped | An error page is never read as a clear (7f213db); a failed later page without a match is an error. `eiir/tests/test_pagination.py` (it locks in the truncated contract), `test_screenshot.py` |
| `POST /scrapers/child-maintenance` (`ChildMaintenanceResult`) | `result` holds real calculation text and `error` is None | **The clearest false success.** `result_text` defaults to the placeholder `"Could not find result calculation."` (and `reason_text` to `"Could not determine reason."`), so the guard `if not result.result` in `scraper.py` never fires. A failed parse returns the placeholder as the result, with no error. Final-page detection is loose, and unknown pages are clicked through with Continue | No tests |
| `/scrapers/idu` browser and `/idu/start` + `/idu/result` (`IDUResult`) | `verdict` non-empty and every section the report shows rendered and expanded (PEP and sanctions especially) | Expanding PEP and "Open All" failures only warn, so an unexpanded section can read as empty (a **possible false clear**). Missing sections come back as `{}`. `/idu/start` stores `"status": "complete"` even when `result.error` is set: there, "complete" means only that the job finished | A missing `#result-summary-status` raises, and is never read as a no-match. `idu/tests/test_pep_sanctions.py`. Nothing covers search-level completeness |
| `/scrapers/idu?method=api` (`IDUResult` + `source`, `code`) | `code == "ok"` (every other code sets `error`) | With `IDU_API_REPORT_TYPE_ID` set, the requested checks are `()`, so a missing check is not detected and the code is `ok` (locked in by `test_idu_api.py`). `verdict` is blank with no scorecard, still `ok` | `incomplete`, `no_match`, `malformed` codes; `scrapers/idu_api/tests/test_idu_api.py` |

**Consequences for the phases:**
- **P2–P4** use the "Complete" column for every path they *change*:
  - busy, timeout, stopping and crash results are never complete and always carry `error`;
  - the response tests assert that.
  - They do **not** fix the gaps column, and they do not assert behaviour the gaps column says is wrong.
- **Q31 (new):** fix the pre-existing gaps, and where?
  - **Recommendation:** a separate, approved correctness step in P4 (or its own small phase), one group at a time, each with tests and a CAT read-only check first.
  - **Proposed order:**
    1. child maintenance placeholder;
    2. Mouseprice missing `error`;
    3. LR portal empty or unparsed result;
    4. IDU browser unexpanded sections;
    5. LPS silent truncation and empty;
    6. Parkers without prices;
    7. Nationwide partial;
    8. council tax rows;
    9. taxman inputs;
    10. LR BG `ok` checks and the `in_progress` leak;
    11. IDU API report-type checks.
  - Each fix changes a response body (an error where there was none). That is an approved exception to the exact-baseline rule (P2 step 0), so each one needs the user's approval.
- **Q32 (new; policy):**
  - Is an empty result legitimate for council tax and the Rightmove address list (today both are errors), for LPS (today a silent empty) and for the Rightmove and PropertyData sale histories (today fine when empty)?
  - Does an IDU `{}` section mean "clear"?
  - Should evidence (screenshot or PDF) be required anywhere? Today only Parkers effectively requires it.
  - Which Parkers prices are mandatory?

### C.13 Read-only CAT check (Phase 1; CAT `staging` at `a971f3ed`, 2026-12-24)

The local CAT checkout was only read: nothing in it was modified or run. File references are to CAT.

**LR BG.** CAT calls three scraper routes: the order, `/scrapers/landregistry/result` (first, when collecting) and `/scrapers/landregistry/poll`.
- **`unreachable`** is in CAT's `_NOTHING_BOUGHT` set (`cases/declared/services/land_registry_order.py`, ~102):
  - on the order route it gives FAILED with the order button back (safe: the user can order again, and nothing was bought);
  - on the collecting routes it only adds a note and leaves the order's state unchanged.
  - CAT itself documents `unreachable` as "NOTHING was sent" (`platform/land_registry.py`, ~23) and returns it with `stage: ""` when it cannot reach the scraper.
- **`transport` is unsafe as a busy code. The earlier suggestion (§2.6, Stage 6, first Q26 text) is withdrawn.**
  - On the order route it gives FAILED with `stage` "epd", but UNKNOWN with "unknown".
  - On the collecting routes, `fault`, `config`, `unexpected`, `rejected` and `invalid` turn a possibly paid order into FAILED. The user could then order again (double-charge risk).
  - An unknown code such as `busy` falls into CAT's default FAILED branch, which is dangerous on the poll path.
- **Recommendation for Q26 (LR BG):** a busy order or poll returns `code: "unreachable"`, `stage: ""`, with the busy text in `error`.
  - The value is new to the scraper's own `code` contract (add it to the docstring in `landregistry_bg/service.py`), but CAT already handles it as "nothing sent".
  - A busy request writes nothing to the stored result.
  - `/landregistry/result` only reads the stored file and takes no slot, so it has no busy path.

**IDU API.**
- CAT never reads `code`: `platform/scrapers.py` (~387) checks only `status == "error"` or a non-empty `error`. **Recommendation for Q26 (IDU API): `code: "busy"`**, which is clearer than reusing `unexpected` and safe for CAT.
- CAT never sends `method`, so it uses the scraper's `IDU_DEFAULT_METHOD`. The code default is `scraper`; the server's setting is unknown.

**Retries and wording.**
- CAT retries IDU failures after 300, 900 and 1800 s plus jitter (`cases/tasks.py`, ~524; `_retry_scraper`), unless the error text contains a permanent-failure phrase: "Could not find '", "Ambiguous match for '", "No house number or name was given", "This case has no partner to search", or `to_dict`.
- **Busy texts must never contain these.** The five texts in `app/core/concurrency.py` (`MSG_BROWSER_TIMEOUT`, `MSG_API_TIMEOUT`, `MSG_WAITING_ROOM_FULL`, `MSG_STOPPING`, `MSG_UNUSABLE`) were checked and contain none of them. So a busy IDU reply is retried by CAT, which is the intended behaviour.

**Circuit breaker.** CAT's breaker (`platform/circuit_breaker.py`: 3 failures, 300 s) does not cover IDU or LR. It counts an HTTP 200 with `error` as a success, so busy replies cannot trip it.

### C.14 Artifact inventory (Stage 11e / PR11; Phase 4 checkpoint 7, 2026-12-24)

**What this is.** Every file the app writes, where it lives, who writes it, how it grows, and who depends on it. Written from a read-only inspection of the code (writers found by searching every file-writing call under `backend/app`, `backend/scrapers` and `backend/main.py`), `docker-compose.yml`, the `Dockerfile`, the frontend, and the local CAT checkout (`case-assessment-tool` at `a971f3ed`, read-only; the **deployed** CAT version is not verified). **No file was deleted, moved, renamed or cleaned up, and no sensitive file was opened:** sizes come from file names, counts, sizes and dates only.

**Measurements.** "Laptop" = this development machine (`backend/` working tree), measured 2026-12-24. **Server sizes are unknown**: the server was not accessed (not authorised); the user can provide them (`du -sh` on each Docker volume). The laptop is not representative of production volume: most scrapers have run there only during development.

**Server measurements (2026-12-24; run by the user on `tmg-hosting-05`, read-only, inside `scraper-tool-production`; information only, they approve nothing).** `du -sh` and file counts per volume:

| Volume (mount) | Size | Files | Notes |
|---|---|---|---|
| `scraper_chrome_profile` (`/app/chrome_profile`) | **765 MB** | 54,724 | By far the largest. Holds the Parkers profile (#15) and child-maintenance `run_*` profiles (#16): the server runs code from before checkpoint 3 (not deployed), where every child-maintenance run leaves its profile behind. Split (follow-up below): **Parkers 743 MB / 53,500 files**, child maintenance 21 MB / 1,148 files, LR portal 1.6 MB / 76 files |
| `scraper_screenshots` (`/app/static/screenshots`) | **171 MB** | 522 | Local copies are written only when the S3 upload fails (#6; LR BG previews and PropertyData evidence), so S3 uploads have failed often, or older code saved locally. Which scrapers wrote them is not measured (would need the file names) |
| `scraper_output` (`/app/output`) | 7.0 MB | 1,737 | Many small files (#8–#14, #22); the split is not measured |
| `scraper_downloads` (`/app/downloads`) | 5.4 MB | 48 | LR PDFs and LR BG stored results (#1–#4) |
| **Total** | **about 948 MB** | 59,031 | Container-filesystem writers (#7, #18–#21) are not included |

**Per-folder follow-up (2026-12-24; run by the user, read-only; only the end of the output was pasted).** File names were not recorded here: the taxman file names contain salary amounts.

| Folder | Size | Files | Oldest file |
|---|---|---|---|
| `/app/downloads/landregistry` | 5.4 MB | 48 | 2026-03-26 |
| `/app/static/screenshots` | 171 MB | 522 | 2026-03-24 |
| `/app/output` (taxman JSON, top level) | 4 KB each | one per salary amount (overwritten when the same amount is run again) | the visible ones date from 2026-05 to 2026-12 |

- `/app/downloads/landregistry` holds all 48 files in the downloads volume, so the server has **no LR BG stored results** in that volume.
- Free disk space on the server: **392 GB disk, 177 GB used, 198 GB free (48%)**. The four volumes (about 948 MB) are under 0.5% of the free space.

`/app/chrome_profile` split (second follow-up, folder totals only):

| Folder | Size | Files |
|---|---|---|
| `/app/chrome_profile/parkers` (#15) | **743 MB** | 53,500 |
| `/app/chrome_profile/child_maintenance` (#16) | 21 MB | 1,148 |
| `/app/chrome_profile/landregistry` (#17) | 1.6 MB | 76 |

- **The Parkers profile is 97% of the volume** (laptop: 17 MB). It is a persistent profile by design (#15), so its growth is mostly browser cache. Leftover child-maintenance `run_*` profiles are small (21 MB).
- The LR portal profile folder is **not empty on the server** (76 files), although the current code never launches a browser with it (#17). Not investigated: it may come from older code. Its contents were not read.
- Trimming the Parkers cache remains a separate decision (#15, Q12); nothing was changed.

Still not measured: the split inside `/app/output` (the top of the output was not pasted) and S3 (#5). Q12 stays unresolved: these figures do not approve any retention period, deletion, lifecycle rule, storage limit or cleanup.

**Container storage** (`docker-compose.yml`; `Dockerfile` `WORKDIR /app`, backend copied to `/app`). Four named volumes survive container recreation: `scraper_screenshots` → `/app/static/screenshots`, `scraper_chrome_profile` → `/app/chrome_profile`, `scraper_output` → `/app/output`, `scraper_downloads` → `/app/downloads`. Anything else the app writes goes to the **container's own filesystem**: it grows while the container runs and is lost when it is recreated (every deploy).

**Legend.** *CAT* = the Case Assessment Tool reads the file or keeps a link to it. *Personal* = holds personal or personal-financial data. *Credentials* = holds login cookies or tokens. **Retention values are proposals for Q12, not approved policy. Nothing is deleted until the user approves a period for that type (§5 rule 16, D22).**

| # | Artifact | Path (container) | Volume | Writer | Growth | Laptop now | CAT / frontend dependency | Personal / credentials | **Proposed retention (Q12, not approved)** |
|---|---|---|---|---|---|---|---|---|---|
| 1 | LR portal PDFs (register, title plan) | `/app/downloads/landregistry/{title}_register_{stamp}.pdf`, `…_title_plan_…` | `scraper_downloads` | `scrapers/landregistry/scraper.py` | accumulates, one or two per order | 11 PDFs in `downloads/landregistry` (LR portal and LR BG together), 1.9 MB, all 2026-11-13 | **Frontend** links `register_local_path` / `title_plan_local_path` (`/api/files/landregistry/…`) | **Personal** (owners' names, addresses); **paid** documents | Keep at least 1 year; no automatic deletion until the user confirms CAT keeps its own copy of every document it needs |
| 2 | LR BG PDFs | `/app/downloads/landregistry/BG_{title}_{kind}_{stamp}.pdf` | `scraper_downloads` | `scrapers/landregistry_bg/service.py` | accumulates | (included in #1) | **CAT** downloads the register after an order (`land_registry_order.py` → `fetch_report_file(register_url)`, relative URL → `INTERNAL_API_BASE`) and files it in the case vault; a re-fetch after deletion fails ("could not be downloaded") | **Personal**; **paid** | Keep at least 1 year (as #1) |
| 3 | LR BG stored results | `/app/downloads/landregistry/results/{message_id}.json` | `scraper_downloads` | LR BG `_store_result`, `_check_and_mark_epd` (checkpoints 3–4) | one file per order, rewritten during the order | none (folder absent) | `/landregistry/poll` and `/landregistry/result`; **the duplicate-order protection reads them** | **Personal** (title, address); references paid orders | **Never delete automatically (F10-d, approved 2026-12-24: permanent)**: deleting one removes the duplicate-order protection for that order (a repeat poll could buy again). `in_progress` files are never deleted (D10) |
| 4 | LR BG temp leftovers (`*.json.tmp`, old fixed name) | `/app/downloads/landregistry/results/` | `scraper_downloads` | pre-checkpoint-3 LR BG writer | only from crashes before 11b | none | none | as #3 | Delete when older than 1 day (one-off) |
| 5 | Evidence screenshots and PDFs on S3 | S3 bucket (`app/core/s3.py`) | S3 | most scrapers | accumulates | not inspected (no S3 access) | **CAT** stores `screenshot_url` links on valuations and shows them; copies the IDU PDF and IDU/EIIR screenshots into the vault after a successful run (`report_files.py`); the **frontend** previews `screenshot_url` | **Personal** (IDU, EIIR, LR, child maintenance, taxman, valuations of debtors' homes) | Outside this app's disk; a bucket lifecycle rule is the user's decision. Not proposed here |
| 6 | Local screenshot fallback (S3 upload failed) | `/app/static/screenshots/` (served at `/static/screenshots/…` and `/files/screenshots/…`) | `scraper_screenshots` | `scrapers/propertydata/evidence.py`; LR BG (`SCREENSHOT_DIR`) | accumulates | 5 files, 324 KB, 2026-11-13 to 2026-12-09 (3 LR BG, 2 PropertyData) | **CAT** may keep the local `/static/…` URL as a permanent link; the **frontend** previews it | **Personal** | **Keep indefinitely** (no automatic deletion): a deleted file breaks a stored CAT link |
| 7 | Local PDF folder | `/app/static/pdfs/` | **not on a volume** | created by `main.py`; **no writer found** | none | empty | none | – | Nothing to do |
| 8 | Rightmove debug pages (`.html`, `.txt`, `.png`) | `/app/output/rightmove/{postcode or label}_{stamp}_{8hex}.*` | `scraper_output` | `scrapers/rightmove/scraper.py` `_save_debug` | accumulates, one set per failed parse or login wall | 29 files (10 `.html`, 10 `.txt`, 9 `.png`), about 19 MB, all 2026-12-01 | `debug_html_path` returned; **not read** by CAT or the frontend | **Personal** (property pages; addresses) | 14 days |
| 9 | Rightmove session | `/app/output/rightmove/session.json` (or `RIGHTMOVE_SESSION_FILE`) | `scraper_output` | Rightmove `_valuation_flow`, `save_session`, `login.py` (atomic since checkpoint 6) | one file, overwritten | 1 file (contents not opened) | the scraper | **Credentials** (Rightmove auth cookies) | **Never delete** (deleting it forces a new sign-in) |
| 10 | PropertyData cache | `/app/output/propertydata/cache/{endpoint}_{hash}.json` | `scraper_output` | `scrapers/propertydata/client.py` | accumulates; expired entries are ignored on read and overwritten on the next miss, never deleted | 5 files, 28 KB, 2026-12-09 | none | Property data by postcode (licensed data) | Delete when older than the licence limit, 60 days (`MAX_CACHE_DAYS`) |
| 11 | Taxman JSON | `/app/output/taxman_{salary}_{stamp}_{8hex}.json` | `scraper_output` | `scrapers/listentotaxman.py` `_save_json` | accumulates, one per job (checkpoint 1) | 1 file, 4 KB (older fixed-name format) | none (never returned to callers) | **Personal-financial** (salary, pension, deductions) | 30 days |
| 12 | IDU session | `/app/output/sessions/idu_session.json` | `scraper_output` | IDU scraper and session keeper (feature A area) | one file, overwritten | none | the scraper | **Credentials** (IDU login cookies) | **Never delete** |
| 13 | IDU OTP state | `/app/output/sessions/idu_otp_state.json` | `scraper_output` | `scrapers/idu/otp_guard.py` (feature A) | one file, overwritten | none | the login guard | Login-attempt state | **Never delete** (the login guard depends on it) |
| 14 | Capacity-control lock files and `pool_config.json` | `/app/output/locks/` (`SCRAPER_LOCK_DIR`) | `scraper_output` | `app/core/concurrency.py`, the striped per-path locks | fixed set of files | none (tests use temporary folders) | the app | – | **Never delete** (§2.3) |
| 15 | Parkers browser profile | `/app/chrome_profile/parkers/default` | `scraper_chrome_profile` | Parkers (persistent context) | persistent by design (cookies, cache) | 197 files, 17 MB, 2026-12-09 | the scraper | Site cookies; no case data expected | **Never delete while in use**; trimming its cache is a separate decision |
| 16 | Child-maintenance run profiles | `/app/chrome_profile/child_maintenance/run_*` | `scraper_chrome_profile` | child maintenance | removed after each run since checkpoint 3; older ones remain | none | none | Possibly **personal** (form data in the profile) | Delete leftover `run_*` older than 1 day (never one in use) |
| 17 | LR portal profile folder | `/app/chrome_profile/landregistry` | `scraper_chrome_profile` | created by the LR portal; **never used** (fresh browser each run) | empty | absent | none | – | Nothing to do |
| 18 | Debug "last" pages | `/app/debug/eiir_last.html`, `/app/debug/counciltax_last.html` | **not on a volume** | EIIR, council tax (best effort, checkpoint 3) | overwritten each run | 1 file (`eiir_last.html`), 20 KB, 2026-12-02 | council tax quotes the name in an error message; nothing reads the file | **Personal** (EIIR holds a real search result) | Lost on each container recreation today; if kept, 7 days |
| 19 | Mouseprice saved HTML | `/app/scrapers/scraper_output/postcode_{pc}_{stamp}_{8hex}.html` | **not on a volume** | `scrapers/mouseprice_scraper.py` `save_html` | accumulates, one per job | none | `html_file` returned in the result; not read by CAT | Property data by postcode | 14 days |
| 20 | `/idu/start` result files | `/app/backend/output/sessions/results/` (relative path `backend/output/…`) | **not on a volume** | `app/scrapers/service.py` (guarded writer, Phase 3) | existing cleanup | 0 files (laptop: `backend/backend/output/sessions/results`) | frontend polling | **Personal** (IDU results) | **Unchanged: existing 1 h retention** (Q27: not durable) |
| 21 | Child-maintenance PDF temp file | system temp directory (`NamedTemporaryFile(delete=False)`) | **not on a volume** | child maintenance | left only if the download fails between create and delete | n/a | none | **Personal** | 1 day |
| 22 | IDU results spreadsheet | `/app/output/idu_results_{stamp}.xlsx` | `scraper_output` | `IDUScraper.save_results_xlsx` (no route calls it) | only when called by hand | none | none | **Personal** | Nothing to do unless used |

**Findings recorded (not fixed; no change authorised):**
- Four writers use the container's own filesystem (#7, #18, #19, #20): they grow until the container is recreated, then vanish. #20 is a relative path (`backend/output/sessions/results` under `/app`), so it is not under `/app/output` as its name suggests.
- `static/pdfs` (#7) and `chrome_profile/landregistry` (#17) are created but never used.
- `app/scrapers/base.py` has a screenshot writer (`_capture_and_upload_screenshot`) that nothing imports.
- CAT copies the IDU PDF and IDU/EIIR screenshots into its own vault after a successful run, but **keeps valuation `screenshot_url` values as links** and fetches the **LR register PDF** from this app after an order. Deleting #2, #5 or #6 can break CAT records.

**The user's position (2026-12-24, on accepting checkpoint 7):** no deletion or retention automation is approved yet; the four preconditions are recorded in the Q12 row of §D. Until then every existing artifact stays untouched.

**CAT retrieval requirements (read-only, local CAT checkout `a971f3ed`, 2026-12-24; the deployed version is not verified):**
- **LR register PDF (#1–#2):** CAT downloads it from this app once after the order (`land_registry_order.py` `_file_register` → `fetch_report_file(register_url)`) and files its own copy in the case vault. Once filed (`document_id` set) CAT never fetches it again. If the fetch fails, it is retried only when a user presses "Check for reply", with no time limit, so an unfiled register must stay available indefinitely. The title plan's URL is kept as a link only (`rows_json.py`), not copied.
- **IDU PDF and IDU/EIIR screenshots (#5):** copied into the vault after a successful run (`report_files.py`, best effort). The links themselves are also kept and shown (IDU card, `/proof/`, the case read and exports; `case_identity.py`), so a deleted file breaks a link CAT still shows.
- **Valuation screenshots (#5, #6):** Nationwide, Mouseprice and PropertyData `screenshot_url` values are stored as links only (`PropertyValuation.screenshot_url`, `tasks.py`); CAT keeps no copy. Where the link is a local fallback (`/static/screenshots/…`, `/api/files/screenshots/…`), the file on `scraper_screenshots` is the only copy.
- **Consequence for Q12:** deleting S3 evidence or local fallback screenshots breaks CAT links for as long as cases are viewed; an LR register can be deleted only after CAT has filed it, which this app cannot see. Not checked: the other scrapers' results in CAT (no Rightmove reference was found).

**Outstanding Q12 decisions (the user's):**
1. Approve, change or reject each proposed period above (rows 1, 2, 4, 8, 10, 11, 16, 18, 19, 21).
2. Confirm "never delete" for rows 3, 6, 9, 12, 13, 14, 15. *(Row 3 confirmed as permanent: F10-d, 2026-12-24.)*
3. Whether to keep the LR PDFs (#1, #2) longer or for good, given CAT fetches the register from this app.
4. S3 lifecycle (#5): out of this app; whether to set one at all.
5. Whether the four container-filesystem writers (#7, #18, #19, #20) should move to a volume or stay ephemeral (a code or configuration change: separate approval).
6. Server sizes: **measured 2026-12-24** (table above; about 948 MB, mostly browser profiles and local screenshots). Follow-up: 198 GB free (48% used); LR downloads and local screenshots date back to 2026-03. Browser profiles: Parkers 743 MB, child maintenance 21 MB, LR portal 1.6 MB. Still unknown: the split inside `/app/output`, and S3.

**Rules for any later cleanup (recorded, not implemented):** never delete a running job's files or an active browser profile; delete only types the user approved; log every deletion and failure and the remaining disk usage; never delete lock files or `pool_config.json`; never delete an LR BG stored result while `in_progress`.

### C.15 Remaining work as implementation batches (execution plan from 2026-12-24)

**What this is.** How the work that is still open is executed from now on. Fewer, larger sessions: each batch groups related tasks, is inspected once, is tested once at the end, updates this guide once and is reported once. **The technical scope does not change.** Phases P1–P7 (§C.7), the corrections (§C.8), the decisions (§C.9), the deferred list (§C.10), the final checklist (§C.11) and the constraints (§C.3) stay binding. A batch is an execution unit, not new scope. Batching never approves a deferred or undecided item.

#### C.15.1 Where each phase stands (checked against the working tree, 2026-12-24)

| Phase | State | Still open |
|---|---|---|
| P1 | Steps 1, 2, 6 and 7 done on Windows; **step 4 (Linux in WSL2) done 2026-12-25 in batch V, §C.15.10** | Step 3 (Q23, open); step 5, host picture (Q30); PR14 (optional, the user) |
| P2 | Done on Windows, accepted; Linux passed (batch V, §C.15.10) | – |
| P3 | Done on Windows, accepted; Linux passed (batch V, §C.15.10) | Q35 done in batch 2 (2026-12-24) |
| P4 | Checkpoints 1–7 done on Windows, accepted. Full Windows suite after them: 859 passed, 4 Linux-only skipped, 542 subtests | 4d (Q17, deferred); Q31 and Q34(b): batch 3 done on Windows and accepted, with Gateway F8, F9 and F10 (§C.15.9; Gateway closed 2026-12-25); Q12 (open); LR BG two-process test on Linux passed (batch V, §C.15.10); the LR portal document-order / PDF path verified only offline so far (batch 1) |
| P5 | Batch 2 done on Windows 2026-12-24 and accepted (§C.15.8). Full Windows suite after it: 903 passed, 4 Linux-only skipped, 566 subtests | Q29 (deferred); production measurement (batch 6). Linux passed (batch V, §C.15.10) |
| P6 | Not started; gated on production data | All items (batch 6) |
| P7 | Steps 1–2 (full suites, soak) done in batch V, 2026-12-25 (§C.15.10) | Steps 3–5 (batch 6) |

#### C.15.2 Approval labels used below

- **Approved:** decided by the user. Implemented without asking again.
- **Planned:** in the agreed plan with no open decision. Done once the batch's start is authorised (one go-ahead per batch, not per item).
- **Needs decision (Qn):** skipped until the user answers. Each batch collects its open decisions into one **decision packet**, asked once at the start of the batch.
- **Needs approval:** a feature A, B or C edit, a live run, an infrastructure or deployment change. Asked in the batch's decision packet. Never assumed.
- **Deferred:** deferred by the user. It stays out until the user re-opens it.

#### C.15.3 Working method for a batch (replaces §C.6 items 1, 4, 5 and 6 for the remaining work)

1. **Start:** one go-ahead per batch, together with the answers to its decision packet. Items whose decision is not given are skipped and listed as such. Nothing else is added.
2. **Inspect once, at the start:** re-check this guide's facts for the batch against the repository (by symbol, §0.3); record branch, HEAD and the working-tree status; hash and copy every file the batch may touch, and hash the feature A, B and C files (scratchpad `pre_batch<N>`); note line endings. If an item overlaps existing uncommitted work or a feature file beyond what was approved, stop that item and report it.
3. **Implement in the batch's order.** Each item keeps its own tests, so a failure points to one item.
4. **Tests:**
   - while implementing: the item's new tests and the existing tests of the files it touches;
   - at the end of the batch: one combined regression run of every test file related to the batch's files;
   - then **one full Windows suite** (`venv/Scripts/python.exe -m pytest -q -p no:cacheprovider -rfEs scrapers tests` from `backend/`).
   - **Linux only in batch V** (and again at the end of batch 6 only if batch 6 changed code). No live external service, ever.
   - Report exact counts: passed, failed, errors, skipped (and why), subtests and warnings. Separate new failures from pre-existing or environment issues.
5. **A failed item:**
   - revert only that item from its saved copy;
   - continue with the independent items;
   - report the blocker.
   - An item that depends on a failed item is skipped and listed.
6. **Guide update once, at the end:** the batch's row in §C.15.4, the §C.2 status, one consolidated record per batch (changes, tests, checks, open items), and the decisions answered in §C.9.
7. **One report per batch:**
   - completed, skipped (with the reason) and failed (with the blocker) items;
   - the files changed;
   - the test counts;
   - proof that features A, B and C and the unrelated uncommitted work are unchanged (hashes), apart from approved edits;
   - the decisions still open.
8. **Unchanged:**
   - the stop conditions (§C.3, §0.1);
   - no commit, push, deployment, restart or infrastructure change (each a separate approval, A1–A3);
   - no CAT change;
   - no deletion of artifacts (Q12).

#### C.15.4 The batches

**Order:**
- 1 → 2 → V → (user deploys) → 6.
- 3 and 4 are decision-led and run whenever their decision packets are answered. If either changes code before V, it is verified in V; otherwise it gets its own Linux run.
- Batches 1 and 2 may run in one session.

| Batch | Contents (phase) | State |
|---|---|---|
| 1 | Phase 3/4 close-out (offline) | **1a done on Windows 2026-12-24** (§C.15.7); **1b (Q35) done with batch 2** (§C.15.8); 1c (Q23) open |
| 2 | Phase 5, code-level optimisation | **Done on Windows 2026-12-24, accepted by the user** (§C.15.8). 2a-5 (16d user agent) not kept (raised RAM; deferred, not approved, D26); 2a-1/2/3, 2a-6/7, 2a-8 not implemented (user's decision); 2b-3 (Q29) deferred |
| 3 | Response correctness (Q31, Q32, Q34(b)) | **Done on Windows 2026-12-24 (§C.15.9) and accepted**: the non-Gateway part on 2026-12-24; Gateway 3b-S, 3b-3, 3b-2, F8, F9 and F10 on 2026-12-25 (closed) |
| 4 | Disk retention (Q12) | Open; the user's preconditions (§C.9 D) |
| V | Linux and pre-deployment verification (P1 step 4, P7 steps 1–2) | **Done 2026-12-25 in WSL2; the Linux verification gate passed** (§C.15.10). Three test-only fixes approved; D27 recorded |
| LR-1 | F7 (LR portal, several titles) and nginx query strings (Q13 / D20) | **F7 done on Windows 2026-12-25; the nginx access-log change approved, applied and verified in WSL the same day** (§C.15.11). Not deployed. S2 (error log) open. **Linux: passed with the reconciled tree, 2026-12-25 (§C.15.12)** |
| RR | Release-readiness review ("Batch 2") and the LR-1 reconciliation | **Done 2026-12-25** (§C.15.12): four safe fixes and a test file; RR1 verified; full suites green on Windows and Linux. RR3, RR4, RR6–RR10 await decisions. Not deployed |
| RR-B3 | The user's "Batch 3": RR3 (`.dockerignore`), RR4 (logging privacy), RR6 (IDU settings), RR7 (`deploy.sh` retired) | **Done 2026-12-25** (§C.15.13): Windows 1096 passed + 4 Linux-only skips, Linux 1098 passed + 2 Windows-only skips, 909 subtests each. RR8–RR10 and RR3's proxy part still open. Not committed or deployed |
| RR-B4 | The user's "Batch 4": Q17 analysis, Q29 shadow measurement (off by default), `job_stats.py` reports, production-readiness table | **Done 2026-12-25** in a separate worktree (§C.15.14); integrated in Batch 5. The user: Q17 closed, Q29 not enabled in production yet, D8 and the LPS/Mouseprice launch removal deferred |
| B5 | The user's "Batch 5": Batch 4 integration and final verification of the combined tree | **Done 2026-12-25** (§C.15.15): Windows 1128 + 4, Linux 1130 + 2 (two venvs), 909 subtests, 0 failed; network guard 0 attempts. Ready with documented operational risks. Not deployed |
| SA | Read-only assessment of `192.168.80.52` before the staging replacement (the user's release-readiness brief, Section 2–3) | **Done 2026-12-25** (§C.15.16), run by the user; nothing changed on the server. No blocker found; building the candidate off-host awaits approval; G5 awaits separate approval |
| RC | Candidate image `scraper-tool:rc-20261225`: local build (WSL2 Docker), tests, interleaved A/B against a `cef7eae` baseline, saved artifact, G5 plan | **Done 2026-12-25** (§C.15.17): 1136 passed, 2 skipped, 0 failed in the image's runtime; CPU the same as the baseline; artifact SHA-256 `511c6d3d…a659`. No code change. **G5 (replacement) not executed: awaits separate approval** |
| 6 | After deployment: measurement, gated optimisation, final resource recommendation (P6, P7 steps 3–5) | Not started; needs deployment and production data |

**Batch 1: Phase 3/4 close-out (offline, small; may share a session with batch 2)**

| Item | Task | Approval | Files |
|---|---|---|---|
| 1a (**done 2026-12-24**, §C.15.7) | Offline test of the LR portal **document path** (register and title-plan download through a scripted fake page and fake `expect_download`): the checkpoint 5 `_JobBrowser` closes the browser on the download success and download-error paths, and the results and error texts are unchanged. Test only; no live order or download | Planned (verification of the accepted checkpoint 5; fakes only) | `tests/test_phase4_browser_cleanup_b3.py` or a new test file |
| 1b (**done 2026-12-24**, §C.15.8) | Q35: unique IDU PDF fallback name (`IDU-{_ts}.pdf`) with the Stage 2 helper | Approved 2026-12-24 (exact 3-line feature A change) | `scrapers/idu/scraper.py` (feature A) |
| 1c | Q23: `collect_ignore = ["scratch"]` in `backend/conftest.py`. The Q36 fixtures stay byte-identical apart from the added line. Verify with a test that reads `collect_ignore`. Run `pytest --collect-only` from `backend/` only after checking that no scratch script runs live code at import; otherwise do not collect, and report it | Needs decision (Q23) | `backend/conftest.py` |

- **Dependencies:** none between the items.
- **Tests:** the new 1a tests; for 1b, `scrapers/idu/tests`, `tests/test_phase3_idu.py`, `tests/test_naming.py`; for 1c, the collect check. Then the full Windows suite once (it can be shared with batch 2's run if both are in one session).
- **Done when:**
  - 1a passes, with no production change;
  - 1b and 1c are either done and green or listed as not decided;
  - the full Windows suite is green, with no drop in counts;
  - the guide is updated once.

**Batch 2: Phase 5, code-level resource optimisation (spec: §C.7 Phase 5, Stage 12, §12.5 Stage 16)**

*Done on Windows 2026-12-24; outcome per item in §C.15.8. The table below is the plan as written before the user's decisions.*

Two groups, done in this order because they share files: `service.py`, `concurrency.py`, `mouseprice_scraper.py`, `landregistry/scraper.py`, `parkers/`.

| Item | Task | Approval | Files |
|---|---|---|---|
| 2a-1 | Session-close registration called by `concurrency.shutdown()` (shared by 2a-2 and 2a-3) | Planned | `app/core/concurrency.py` |
| 2a-2 | Stage 12: thread-local `requests.Session` for the IDU API. `POST /reports` retry unchanged. **The optional GET-poll retry change is not included** (separate approval, Stage 12) | Planned. **Inspect first:** `scrapers/idu_api/service.py` `search()` already accepts `client`, so the caller in `app/scrapers/service.py` may pass `IDUApiClient(config, session=…)` without any feature B edit. If a feature B edit is still needed: needs approval | `app/scrapers/service.py`; feature B only with approval |
| 2a-3 | 12b: thread-local session for PropertyData. Cache and 429/503 handling unchanged | Planned | `scrapers/propertydata/client.py` |
| 2a-4 | 16c: one S3 client per process, created lazily under a lock. The error path is unchanged | Planned | `app/core/s3.py` |
| 2a-5 | 16d: one `UserAgent` per process (LR portal, Mouseprice; check `fake_useragent` thread safety first) | Planned | `scrapers/landregistry/scraper.py`, `scrapers/mouseprice_scraper.py` |
| 2a-6 | 16d: proxy files cached by mtime: Parkers and Mouseprice | Planned | `scrapers/parkers/scraper.py`, `scrapers/mouseprice_scraper.py` |
| 2a-7 | 16d: the same for Rightmove | Needs approval (feature C) | `scrapers/rightmove/scraper.py` |
| 2a-8 | 16d: remove the per-request `load_dotenv()` calls | Needs decision (Q19a; keeping them is acceptable) | `app/scrapers/service.py`, scraper constructors |
| 2b-1 | 16a: parse each page once (EIIR, then council tax, Parkers, Mouseprice), with the R4 rules (no shared soup for a mutating helper; reuse `page.content()` only when nothing happens in between) | Planned | the four parsers, `scrapers/mouseprice_scraper.py` |
| 2b-2 | 16e: LR portal `print` → logger (step messages stay at INFO), `SCRAPER_DEBUG_ARTIFACTS` with default **on** | Needs decision (Q19b) | `scrapers/landregistry/scraper.py`, the debug writers |
| 2b-3 | 5h: shadow hit-rate logging for council tax and the Rightmove address list (no result stored, no key logged) | Needs decision (Q29) | `app/scrapers/service.py` |
| 2b-4 | 16g: screenshot and snapshot audit, documentation only. Evidence screenshots unchanged | Planned | this guide |

- **Prerequisites:** P2 (done on Windows). Measurement is offline micro-benchmarks only (`time.process_time()`, construction counts). Production figures come in batch 6.
- **Keep rule (§C.7 Phase 5):** an item that does not lower CPU, or raises RAM, is reverted, and the result is recorded. "Not kept" is a valid outcome.
- **Tests:**
  - per item, the Stage 12, 16a, 16c and 16d lists;
  - the existing tests of every touched file unchanged and green: EIIR `test_pagination.py` and `test_screenshot.py`, the checkpoint 2/5/6 cleanup tests, feature B's `test_idu_api.py`, PropertyData, Phase 2 routes, Stage 1 secrets (2b-2 touches LR logging);
  - then the combined regression run and the full Windows suite once.
- **Done when:**
  - every Planned item is done or reverted with figures;
  - every skipped item is listed with its missing decision;
  - outputs, timeouts, retries, evidence and response shapes are unchanged;
  - paid-call semantics are unchanged;
  - the full Windows suite is green;
  - the guide is updated once.

**Batch 3: Response correctness (approved 2026-12-24; done on Windows, the Business Gateway items in a second session after a second approval, F8 and F9 in a third: record in §C.15.9)**

*The decision packet is §C.15.9 (2026-12-24). It adds item 3b-S (a double-charge risk at Business Gateway stage `oc1`) and finding F7.*

- **Items:** Q31's list in its order, plus Q34(b), grouped by shared files and CAT checks:
  - **3a, quick browser routes:**
    1. child-maintenance placeholder;
    2. Mouseprice missing `error`;
    3. Parkers without prices;
    4. Nationwide partial figures;
    5. council tax rows;
    6. taxman inputs;
    7. LPS silent truncation and empty results.
  - **3b, Land Registry:**
    1. LR portal empty or unparsed result, with Q34(b) (displaced session reported as `no_results`);
    2. LR BG `ok` checks;
    3. LR BG stored result left `in_progress` after an unexpected exception.
    - Any 3b change must fail closed: it never allows a second paid order. D10 stays deferred.
  - **3c, IDU:**
    1. browser unexpanded sections (feature A);
    2. API report-type checks (feature B; changes a test that locks in today's behaviour).
- **Decision packet:**
  - Q32 (policy);
  - for every fix, the exact response (`error` text and, for LR BG, `code`/`stage`);
  - a read-only CAT check per fix (CAT's permanent-failure phrases and its LR BG code sets, §C.13);
  - feature A and B approvals for 3c.
  - Every fix changes a response body, so each is an approved exception to the baseline rule. They can be approved together as one packet.
- **Tests:** per fix, the incomplete case now carries `error`; the M1 baseline matrix and existing tests change only where a fix was approved; full Windows suite once.
- **Done when:** every approved fix is green, its CAT check is recorded, and unapproved fixes stay listed as open (§C.11).

**Batch 4: Disk retention (Q12; open, no implementation)**

- **Inputs, now complete:**
  - the inventory and proposals (§C.14);
  - the server measurements (§C.14: about 948 MB in the four volumes, of which the Parkers profile is 743 MB; 198 GB free);
  - CAT's retrieval requirements (§C.14).
- **Decision packet:**
  - retention per artifact type;
  - the financial and personal data policy;
  - Parkers cache trimming;
  - old child-maintenance `run_*` profiles;
  - the LR portal profile folder;
  - LR BG `.json.tmp` leftovers;
  - taxman JSON and debug files;
  - S3 lifecycle;
  - whether the container-filesystem writers move to a volume (a configuration change).
- **Binding conditions:** the user's four preconditions (§C.9 D, Q12). LR BG stored results are never deleted automatically (F10-d, approved 2026-12-24, permanent). Every cleanup follows the 11e rules.
- **Done when:** the user has decided. Only then is an implementation batch planned. Until then nothing is deleted, moved or renamed.

**Batch V: Linux and pre-deployment verification (the final verification stage for batches 1–3)** *(Done 2026-12-25; record and results: §C.15.10.)*

- **Needs:** Q6a (approval to install a WSL distribution and a pinned venv; P1 step 4). Optional: PR14 / Q16, a server library-version check run by the user.
- **Contents:**
  1. the full suite with pytest in WSL2, with the same test IDs as Windows and **0 Linux-only skips**; the collected count equals the Windows count;
  2. the M4 gate: `flock` path, `/proc` generation key, SIGKILL crash release, stop-signal integration tests;
  3. the cross-process tests of P2, P3 and P4, including the LR BG two-process poll and the file-safety tests;
  4. PR6 orphan check;
  5. `launch-bench` and the effective Chromium flags (*Measured (WSL2 laptop)*);
  6. the P7 step 2 soak with fake scrapers under `uvicorn --workers 2` on 127.0.0.1;
  7. the full Windows suite once more, if anything changed after the last Windows run.
- **Done when:**
  - every check passes, or each failure is reported with its cause;
  - the §C.11 items that can be checked before deployment are ticked;
  - the guide records the pinned versions and figures.
- **Deployment readiness** of P2–P5 is then reported. **Commit, push and deployment remain the user's separate decisions (A1–A3).**

**Batch 6: After deployment: measurement, gated optimisation and resource recommendation (P6, P7 steps 3–5)**

- **Needs:**
  - deployment by the user;
  - Q30 (the user runs the read-only measurements);
  - at least 2 weeks of production data (§C.7 Phase 6 inputs).
- **Groups, by the measurement that gates them:**
  - **6a, production baseline:** sampler, per-job CPU split and `anon` maximum, `job_stats.py` p50/p95 and busy rate. Q17 (EIIR budget from arrival, 4d) is revisited here with the `truncated` data.
  - **6b, launch-cost items:** 16f (flags) and 19 (warm browsers). Inputs: batch V's launch benchmark, Q21 and Q18.
  - **6c, CPU-share items:** 16b (`lxml`; needs PII-free fixtures) and 17 (GC).
  - **6d, data and deployment items:**
    - 18, the result cache: needs the 5h data and Q20, and is limited to the R1 candidates;
    - 20, tmpfs: needs Q22, goes with Stage 14, and the user deploys it.
  - **6e, live validation per scraper:**
    - Stage 13 condition waits, with each scraper's 16f and 19 changes, in one approved live session per scraper (§C.7 Phase 6 "live-run batching");
    - IDU and LR live runs involve real accounts: ask each time.
  - **6f, close:**
    - the production "after" measurement;
    - the Stage 14 recommendation (not applied);
    - a Linux re-run of the suite, only if batch 6 changed code;
    - the §C.11 checklist.
- **Done when:**
  - each item is decided by its gate ("not justified" is recorded with its figures);
  - kept items show lower CPU and no higher RAM;
  - the §C.11 checklist holds;
  - nothing is applied to the server without the user's approval.

**Sequencing consequence (for the user's attention).** The user's rule that Linux runs only at the final verification stage means batch V must come **before** any deployment of P2–P5 (M4 gate, §C.5). Batch 6 needs production data from that deployment. So if any batch 6 item changes code, Linux runs a second time at the end of batch 6. If no batch 6 item passes its gate, batch V is the only Linux run.

#### C.15.5 Not part of any batch (separate tracks; unchanged)

- **Security (urgent, the user's action):**
  - rotate `OTP_EMAIL_PASS` and review the historical logs;
  - prune old images and the build cache after the next deploy;
  - decide on historical container and supervisord logs;
  - nginx query strings (Q13 / D20). Claude does not do these.
- **Commit, push, deploy:** A1–A3, each a separate decision.
- **Deferred and unchanged:**
  - §C.10 (D2–D25, including D10 stuck `in_progress` recovery);
  - Q17 (until batch 6a);
  - the LR portal queue-timeout tension (§C.7 Phase 2, reported, not changed);
  - the GET-poll retry option of Stage 12 (separate approval).
- **Closed decisions, not re-asked:**
  - Q1, Q2/Q24, Q4, Q5b, Q7, Q25, Q26, Q28, Q33, Q34(a), Q36;
  - Q14 (no `order()` check);
  - Q27 (no persistent `/idu/start` results);
  - the feature C edit (checkpoint 6).

#### C.15.6 Discrepancies found while preparing this plan (2026-12-24; corrected in this revision)

- The status lines at the top of this guide still described Stages 0–5 only (571 tests). They now point here.
- §C.2:
  - the "10 (rest), 11–14" row said checkpoints 1–3 were done, when checkpoints 1–7 are;
  - "`atomic_write_json` is used only by `concurrency.py`" is out of date: it is used in 7 modules;
  - "the naming helper is not used by IDU or Rightmove" is out of date: both use it since Phases 3 and 4.
- §C.4: the status column still said "Not started" for Stages 6–10, 11b, 11d and 11f.
- §C.6 says "full suite at the end of each phase" and "Linux at the end of each phase". The Phase 4 testing policy (the user, from checkpoint 3) and the user's later instruction (Linux only at final verification) superseded both. The Phase 4 "Approved order" paragraph still mentions a full suite after each checkpoint; the testing-policy paragraph below it is the one that applied.
- None of these changes a requirement or a decision. They were status text only.

#### C.15.7 Batch 1a record and the batch 1–2 decision report (2026-12-24)

**Batch 1a: done on Windows (2026-12-24). Test only; no production file changed.**
- **New file:** `backend/tests/test_batch1_lr_portal_documents.py`, 19 tests.
  - It drives `LandRegistryScraper.scrape` through the document step with a scripted portal page that is already signed in and offers the register and title-plan links, plus a fake `expect_download`.
  - No login, order, real download or network. Playwright, stealth, the user agent and S3 are fakes. Files go to a temporary directory.
- **Covered:**
  - both documents downloaded and parsed; the result keys unchanged; one stamp for both files; `/` in the title replaced by `_`; two jobs never share a file name; absolute links kept; 120 s download wait;
  - a register download timeout (the title plan is still downloaded); a title-plan save failure; an invalid download response; both failing (errors joined with ` | `);
  - an unreadable PDF (real parser): `parse_error` only, no `error`;
  - no document links, or a requested title plan not offered: no `error` (the pre-existing gap, Q31 item 3, recorded, not fixed);
  - a missing fee page; a screenshot failure after the downloads;
  - a browser close error (result unchanged, logged); a context close error (as before);
  - an interrupt during a download;
  - 30 download failures then a success on one thread.
  - In every case nothing is left open, and the browser is closed before Playwright stops.
- **Proof the tests guard the checkpoint 5 fix.** On the pre-checkpoint-5 code (`pre_phase4/cp5`), 14 of the 19 fail. Every failure is a cleanup assertion (browser left open, or no close log). The result and error-text assertions pass on both versions, so the document path's behaviour is unchanged by checkpoint 5.
- **Tests run** (Windows, `backend/`, `-p no:cacheprovider`):
  - the new file: 19 passed;
  - with the related regression files (`test_phase4_browser_cleanup_b3.py`, `test_phase4_browser_cleanup.py`, `test_phase2_routes.py`, `test_stage1_secrets.py`, `test_naming.py`): **203 passed, 149 subtests, 0 failed, 0 skipped, no warnings**.
  - Full Windows suite: not run (runs once after the approved batch). Linux: not run (batch V).
- **Checks:** the 83 files that were already changed or untracked are byte-identical (hashes in the session scratchpad `pre_batch1`). The only new path in `git status` is the new test file.

**Decision report for batches 1 and 2.** Facts were gathered read-only and checked against the code. Laptop figures are *Measured (Windows laptop, `time.process_time`)*, not production figures. The user's labels in the 2026-12-24 request map to the guide as follows:
- the user's "Q19a, object reuse" = items 2a-1 to 2a-8 (the guide's own Q19a is only the `load_dotenv` part);
- the user's "Q19b, parsing and related" = items 2b-1, 2b-2 and 2b-4 (the guide's own Q19b is the `SCRAPER_DEBUG_ARTIFACTS` default);
- Q29 = 2b-3.

**Cross-cutting question for the user:** every cross-request reuse needs a process-level holder, which the user's instruction "do not introduce global mutable state" may rule out.
- Proposed forms:
  - **write-once** (S3 client, user agent): created once under a lock, never changed afterwards;
  - **immutable snapshot** (proxy lists): a tuple replaced as a whole under a lock, never edited in place.
- If the rule is absolute, items 2a-4, 2a-5 and 2a-6/7 are recorded as "not done" and nothing else changes.

| Item | Today | Proposal | Files | Safety and lifecycle | Gain (measured or estimated) | Tests | Recommendation |
|---|---|---|---|---|---|---|---|
| **2a-2 / 2a-3** Stage 12, 12b: reuse HTTP sessions (IDU API, PropertyData) | A new `requests.Session` per search or valuation, never closed (freed by GC). The IDU API sends the paid `POST /reports` on a fresh connection whenever the token is cached | Thread-local session, passed by the caller (`search(query, config=…, client=IDUApiClient(cfg, session=…))`; `value_property(…, client=…)`); no feature B edit needed | `app/scrapers/service.py`; test fakes `tests/_phase2_harness.py` and feature B's `test_idu_api.py::test_run_idu_api_search_builds_config_and_runs` would need updating (their fakes take no `config=`/`client=`) | **New failure mode on paid calls.** A reused idle keep-alive connection that the server has closed fails with `RemoteDisconnected`. `client.py` does not retry that (only "connection never opened"), so the paid search returns `transport` where today it succeeds; PropertyData returns `network`. Avoiding it needs retry logic in feature B or an idle-timeout rule. `IDUApiClient._secrets` grows per token, so the client must stay per search | One TLS handshake per call saved. These calls are few and network-bound: negligible CPU | Would need: same-thread reuse, separate per thread, `POST /reports` never retried, shutdown close, stale-connection fault injection | **Do not implement.** Record "not justified" (risk to paid calls for negligible gain). 2a-1 (session-close registration) is then not needed either |
| **2a-4** 16c: one S3 client per process | `boto3.client(...)` on every upload (`app/core/s3.py:43`), from boto3's shared default session; concurrent creation on several browser threads is a known boto3 hazard (sessions are not thread-safe; clients are) | Create the client lazily once per process under a `threading.Lock`, from a private `boto3.session.Session()`; same region, keys and `Config`; env still read at import, as today | `app/core/s3.py` only | Clients are documented thread-safe. A failed creation is not cached and raises exactly as today. The `ValueError` checks and `RuntimeError("S3 upload failed.")` are unchanged. Credentials live until restart, the same as today (read at import) | 4.7 ms CPU per upload saved (laptop); up to 5 uploads per LR job, 3 per IDU job. **Also removes the concurrent-creation hazard** | 2 uploads → 1 construction; 8 threads → 1; a failed creation is retried next time; error texts unchanged; all callers' mocked tests unchanged | **Implement** (approval requested) |
| **2a-5** 16d: one `UserAgent` per process | `UserAgent(...)` built per LR job (`landregistry/scraper.py:207`) and per Mouseprice request (`mouseprice_scraper.py:103`); each build parses the bundled 2.6 MB `browsers.jsonl` (fake_useragent 2.2.0) | One instance per process per filter set, created lazily under a lock and **keyed by the factory object**, so tests that patch `UserAgent` still get their fake. Mouseprice keeps `self.ua` as an instance attribute (tests assign it) | `scrapers/landregistry/scraper.py`, `scrapers/mouseprice_scraper.py` (one small shared helper, e.g. in `scrapers/common/`) | `.random` writes no instance state (read the 2.2.0 source), so sharing is safe. The output is unchanged: LR still gets exactly the string it gets today (see finding F2) | **25 ms CPU per build saved** (laptop), per LR job and per Mouseprice request | Build once across 2 jobs; separate threads share one; the patched-factory tests (`test_phase2_routes`, b3, Stage 1 secrets) unchanged and green; the returned UA unchanged | **Implement** (approval requested) |
| **2a-6 / 2a-7** 16d: proxy lists cached by mtime | Parkers, Mouseprice and Rightmove each read `PROXY_FILE_PATH` (the same file) on every request. Rightmove reads it on the event-loop thread, before admission, even when the job is then refused as busy | A shared loader keyed by (resolved path, `st_mtime_ns`, `st_size`) returning an immutable snapshot. Rightmove: a feature C edit to `load_proxies` (the caller-only alternative makes its "N proxies loaded" log say 0) | `scrapers/parkers/scraper.py`, `scrapers/mouseprice_scraper.py`, feature C `scrapers/rightmove/scraper.py` | Read-only snapshot; the routes only read the dicts (`random.sample`, `random.choice`). Edge: an edit within one mtime tick that keeps the size would be missed until the next change | A file of about 100 lines: **negligible** CPU | Read once; exactly one re-read after the mtime changes; a missing, empty or malformed file behaves as today | **Do not implement the cache** (no measurable gain, adds state and a staleness edge). **Implement the security fix S1 below instead** |
| **2a-8** 16d: remove the per-request `load_dotenv()` (guide Q19a) | 6 calls in `service.py`, 7 in scraper constructors (Parkers, Mouseprice and taxman call it twice per request). No `override`, so only keys **newly added** to `.env` are picked up without a restart | Remove the per-request calls; keep `main.py` and the import-time call | `app/scrapers/service.py` + 7 scraper constructors | Behaviour change: a key added to `.env` while the app runs is no longer picked up | Small (one file walk and parse per call) | Every test that patches `load_dotenv` (12 files) still passes | **Keep today's calls** (the guide already says keeping them is acceptable) |
| **2b-1** 16a: parse once | **EIIR:** page 1 is parsed **4×** (`is_results_page`, `parse_results`, `parse_total_records`, `parse_next_page_url`), later pages 3× each, all `html.parser`, no helper mutates the tree. **Council tax:** 2 parses only when no property is found. **Parkers:** `parkers/parser.py` is not used by the scraper at all. **Mouseprice:** already parse-once; one redundant `page.content()` (:287, its value is always overwritten at :296) | EIIR: parse each page once and pass the soup to the **same public functions**, which accept `str` or a soup (as Parkers' parser already does). The names and `str` signatures stay, so the tests and the `test_phase4_file_safety` patches still apply. No extra `page.content()` call (the `test_pagination` fake counts them). Mouseprice: drop the unused `content()` at :287. Council tax and Parkers: no change | `scrapers/eiir/parser.py`, `scrapers/eiir/scraper.py`, `scrapers/mouseprice_scraper.py` | Safe under R4: no EIIR helper mutates (checked: no `decompose`, `extract`, `replace_with` or attribute writes). The Mouseprice call removed has a wait before its replacement, so no value is reused across a wait | EIIR: 3 fewer full-page parses on page 1, 2 fewer per later page. Not measured on real pages (no PII-free real fixtures); measured on the test fixtures before and after | Each helper gives the same answer from `str` and from the shared soup; a guard test fails if a helper mutates a shared tree; `test_pagination.py`, `test_parser_fields.py`, `test_screenshot.py`, the file-safety and cleanup tests unchanged and green | **Implement EIIR and the Mouseprice line** (approval requested) |
| **2b-2** 16e: LR portal logging and `SCRAPER_DEBUG_ARTIFACTS` (guide Q19b) | 64 `print(..., flush=True)` per LR job, plus 5 `[LR-SERVICE]` prints; loops print every second (up to 90 lines at login, 90 at Cloudflare). No credentials are printed (Stage 1). URLs and raw exception text are printed (an exception can carry the download path, i.e. the title number). `debug/eiir_last.html` and `debug/counciltax_last.html` are written on every success | Step messages → `logger.info`; the verbose lines (input and button lists, wait loops, launch args, UA, the context repr, URLs and raw exception text) → `logger.debug`. New `SCRAPER_DEBUG_ARTIFACTS`, **default on** (today's behaviour), controlling the two `*_last.html` files and the 4 debug-only LR screenshots (2b-4) | `scrapers/landregistry/scraper.py`, `app/scrapers/service.py` (`[LR-SERVICE]`), `scrapers/eiir/scraper.py`, `scrapers/counciltax/scraper.py`, `.env.example` | With the default on, files and screenshots are unchanged. **Visible change:** LR troubleshooting lines move from stdout to the log at INFO; verbose ones are hidden unless DEBUG is on. **A test change is needed:** `tests/test_stage1_secrets.py` (2 tests) asserts the "Credentials source" line on **stdout**; they would read the log instead (the secret sentinel checks keep covering stdout and logs) | Negligible CPU (R5: log hygiene, not performance) | Stage 1 sentinel tests on both stdout and logs; no secret, credential, title number, address or postcode at INFO; flag on = files exactly as today; flag off = none written and the council tax message unchanged; LR cleanup and Batch 1a tests green | **Optional** (approval requested, including the 2-test change in `test_stage1_secrets.py`). The flag stays on unless the user decides otherwise |
| **2b-3** 5h: shadow hit-rate logging (Q29) | No result cache exists for council tax or the Rightmove address list. The job line carries no input values. Council tax already logs the **postcode at INFO** (finding F5) | A closure passed as the existing `log_fields=` of `run_browser_job` at the two call sites adds `cache_shadow=hit\|miss` to the **successful** job line. Key: an HMAC-SHA256 of the normalised postcode (`extract_postcode`) with a random per-process key, held in a bounded in-memory set (TTL 5 h, at most 10,000 entries, oldest dropped). Nothing stored on disk, no result kept, no key or hash logged | `app/scrapers/service.py`; optionally `tools/job_stats.py` to report the rate (today it ignores unknown fields) | Per worker, so a repeat on the other worker counts as a miss (the rate is a lower bound). Only successful jobs log it (busy and crashed jobs do not call `log_fields`). The per-process HMAC key means the hashes cannot be reversed by trying postcodes, even from memory. No behaviour or response change | One HMAC per request; at most about 1–2 MB per worker; 1 extra token per job line | hit/miss sequence; TTL expiry; bound respected; no postcode or hash in any log line (sentinel); `log_fields` failure adds nothing (existing test); the job line still parses with `job_stats.py` | **Only if Stage 18 is still wanted** (Q29). Otherwise skip |
| **2b-4** 16g: screenshot audit | One evidence screenshot per scraper (12 scrapers; returned as `screenshot_url`), plus debug-only ones: **LR takes 5 full-page screenshots and 5 S3 uploads per successful job, 4 of them debug-only**, one of which shows the typed username (finding F3); IDU one per failed attempt; Parkers on errors. LPS launches a second browser just to screenshot the generic search page; Mouseprice launches one to render its saved HTML | Documentation in this guide only; debug-only screenshots go behind the 2b-2 flag (default on, so unchanged) | this guide | Evidence screenshots unchanged | – | – | **Implement** (documentation; Planned) |

**Q35: IDU PDF fallback name (feature A; not edited).**
- **Today** (`scrapers/idu/scraper.py`):
  - line 792: `_ts = time.strftime("%Y%m%d_%H%M%S")` (local clock, seconds);
  - line 852: `_pdf_name = f"IDU-{search_id}.pdf" if search_id else f"IDU-{_ts}.pdf"`;
  - the bytes go straight to S3 (`screenshots/<name>`, no local file), and callers see only the URL in `pdf_url`;
  - two runs with no search id in the same second write the same S3 key, so the later run replaces the earlier run's report.
- **Proposed change** (feature A, 3 lines):
  - line 16: import `unique_stamp` next to `evidence_name`;
  - line 852: the fallback becomes `f"IDU-{unique_stamp()}.pdf"`, e.g. `IDU-20261224_101500_3fa9c2d1.pdf`. The `IDU-` prefix and the local clock are kept; an 8-hex random suffix is added;
  - line 792: the now-unused `_ts` line is removed and the comment at 793–794 updated.
  - The search-id branch `IDU-{search_id}.pdf` is unchanged (deterministic: a re-upload of the same report overwrites its own key).
- **CAT** (local checkout `a971f3ed`, read only):
  - CAT copies `pdf_url` as an opaque URL and fetches it;
  - its vault name is its own (`IDU_report_<ref>`);
  - its `\bIDU\b` filename classifier applies to user uploads and still matches the new name.
  - No impact. The frontend uses the URL only.
- **Tests:**
  - a new test file outside feature A's tests: the source no longer contains `f"IDU-{_ts}.pdf"` and uses `unique_stamp()`;
  - the name matches `^IDU-\d{8}_\d{6}_[0-9a-f]{8}\.pdf$`;
  - 100 names generated in one frozen second are unique;
  - the search-id branch is unchanged;
  - plus `scrapers/idu/tests`, `tests/test_phase3_idu.py` and `tests/test_naming.py`.
- **Recommendation:** implement (approval of the exact change requested).

**S1, new security finding: proxy credentials can be written to the log (not changed).**
- All three proxy loaders log a malformed line in full at WARNING:
  - `scrapers/parkers/scraper.py:62`;
  - `scrapers/mouseprice_scraper.py:126`;
  - feature C `scrapers/rightmove/scraper.py:112`.
- A line with a wrong number of `:` parts (for example a password that contains `:`) puts the proxy username and password in the logs. This breaks the §C.3 rule "never print or log secrets".
- **Proposed fix:** log only the line number and the reason (`Skipping invalid proxy line 7: expected host:port:user:password`). No other change.
- **Tests:** a sentinel password in a malformed line never appears in any log record; valid lines are parsed as today.
- **Recommendation:** implement in this batch (approval requested, including the feature C line).
- Whether the existing logs need reviewing is the user's separate security decision.

**Rightmove feature C proposal (the user's request; not edited).**
- **Today:** `_rightmove_scraper()` in `service.py` builds a new `RightmoveScraper` per request, and its constructor calls `load_proxies(proxy_file)` (`scraper.py:260`), which reads `host:port:user:password` lines into Playwright proxy dicts.
- **Failure handling today:**
  - a missing file, or one with no valid line, means direct only, with no warning;
  - a malformed line is logged in full (S1);
  - an unreadable or non-UTF-8 file raises from the constructor. `/scrapers/rightmove` then raises, because the call is outside its `try`; `/scrapers/rightmove/addresses` returns the error text.
- **The mtime cache brings no measurable gain** (see 2a-6/7), so the only change proposed is **S1's one line at `scraper.py:112`**.
  - It does not change routes, retries, sign-in, valuation, responses or error messages.
  - Risk to feature C: none beyond that log text.
  - Tests: a sentinel test for `load_proxies`; feature C's own tests and `tests/test_phase4_rightmove.py` unchanged.
- If the user still wants the cache, the feature C edit would be inside `load_proxies` (lines 101–121) plus its tests, as described in 2a-6/7.

**Other findings, recorded and not changed (each would need its own decision):**
- **F2:** the LR portal's `UserAgent(browsers=['chrome'], os=['windows','macos'])` filters never match fake_useragent 2.2.0's data, which is case-sensitive (`"Chrome"`, `"Windows"`, `"Mac OS X"`). So every LR job uses the library's fixed fallback UA (Chrome/122 with an `Edg/122` suffix) and logs a fake_useragent warning. The scraper's own fallback (Chrome/128) never runs. Verified offline. Changing it changes what HMLR sees: not proposed.
- **F3:** the LR debug screenshot `landregistry_before_login_click` is taken on every login after the username has been typed (the password is masked) and uploaded to S3. Relevant to Q12 and the personal-data policy.
- **F4:** Mouseprice `__init__` overwrites the env-derived `self.headless` with the raw argument (`:96`). Latent: production always passes a bool.
- **F5:** personal data already in INFO logs: council tax logs the postcode (`counciltax/scraper.py:58`); PropertyData logs the address (`propertydata/lookup.py:92-97`); the IDU MFA/SSO path logs `page.content()[:2000]` at WARNING. Pre-existing; for the logging policy.
- **Dead code noticed** (no change proposed): the council tax parser's "Strategy 4" block is unreachable, and `lookup` is defined twice; `parkers/parser.py` is unused; taxman's `_take_screenshot` has no production caller.

**Batch 1–2 dependency map and recommended order (one implementation session after approval).**

| Step | Item | Files | Shares files with | Depends on |
|---|---|---|---|---|
| 1 | 2a-4 S3 client | `app/core/s3.py` | – | – |
| 2 | 2a-5 user agent | `landregistry/scraper.py`, `mouseprice_scraper.py`, a small `scrapers/common/` helper | 2b-1 (Mouseprice), 2b-2 (LR) | – |
| 3 | S1 proxy log lines | `parkers/scraper.py`, `mouseprice_scraper.py`, feature C `rightmove/scraper.py` | 2a-5, 2b-1 (Mouseprice) | feature C approval for its line |
| 4 | 2b-1 parse once | `eiir/parser.py`, `eiir/scraper.py`, `mouseprice_scraper.py` | 2b-2 (EIIR debug file) | – |
| 5 | Q35 | feature A `idu/scraper.py` | – | feature A approval |
| 6 | 2b-2 LR logging + flag (optional) | `landregistry/scraper.py`, `service.py`, `eiir/scraper.py`, `counciltax/scraper.py`, `.env.example`, `tests/test_stage1_secrets.py` | 2a-5, 2b-1, 2b-3 | its approval; after 2a-5 and 2b-1 |
| 7 | 2b-3 shadow logging (optional) | `app/scrapers/service.py` (+ `tools/job_stats.py`) | 2b-2 | Q29 |
| 8 | 2b-4 audit | this guide | – | after 2b-2 |
| 9 | 1c Q23 | `backend/conftest.py` | – | Q23 (not requested this round; stays open) |

- **Order rules:**
  - files shared by several items are edited in the order above, each item tested before the next;
  - a skipped or failed item is reverted on its own; the others continue.
- **Then, once:**
  - the combined regression (EIIR, council tax, LR, Mouseprice, Parkers, Rightmove, IDU, naming, Stage 1 secrets, Phase 2 routes, Phase 4 cleanup and file safety, Batch 1a);
  - **one full Windows suite**;
  - one guide update.
- **Existing tests that protect today's behaviour:**
  - `scrapers/eiir/tests/*`;
  - `tests/test_phase4_file_safety.py`, `test_phase4_browser_cleanup.py`, `test_phase4_browser_cleanup_b3.py`, `test_phase4_rightmove.py`;
  - `tests/test_naming.py`, `test_stage1_secrets.py`, `test_phase2_routes.py` (45-case baseline), `test_batch1_lr_portal_documents.py`;
  - `scrapers/idu/tests/*`, `scrapers/rightmove/tests/*`, `scrapers/idu_api/tests/*`, `scrapers/propertydata/tests/*`.
- No live external operation; Linux in batch V.

**Approvals requested (one answer each):**
1. 2a-4: S3 client once per process.
2. 2a-5: user agent once per process.
3. S1: proxy log lines (Parkers, Mouseprice, and feature C's one line).
4. 2b-1: EIIR parse once, and the Mouseprice line.
5. Q35: the exact 3-line feature A change.
6. 2b-2: LR logging, the flag (default on) and the 2-test change in `test_stage1_secrets.py`.
7. Q29 / 2b-3.
8. Confirm "do not implement" for 2a-2/2a-3 (sessions), the proxy mtime cache and 2a-8 (`load_dotenv`).
9. The cross-cutting question: are write-once and immutable-snapshot holders acceptable under "no global mutable state"?
- **Still open, not asked this round:** Q23 (batch 1c).
- **Answered 2026-12-24:** see §C.15.8.

#### C.15.8 Batch 2 record (Phase 5 and Q35; done on Windows 2026-12-24, accepted by the user the same day)

**Accepted 2026-12-24** as reported, including the 16d revert. The final Windows suite (903 passed, 4 Linux-only skipped, 566 subtests, 0 failed, 166 s) is the accepted state. Completed batch 2 tasks are not reopened unless a regression is found. Linux verification is still pending (batch V); no deployment is authorised.

**The user's decisions (2026-12-24) on the §C.15.7 report:**

| # | Item | Decision | Outcome |
|---|---|---|---|
| 1 | 2a-4 S3 client per process | Approved, with conditions | **Done, kept** |
| 2 | 2a-5 user agent per process | Approved, if thread safety is verified | Thread safety verified; implemented; **not kept: it raised RAM** (keep rule, §C.7 Phase 5). Reverted on its own |
| 3 | S1 proxy log lines (incl. feature C) | Approved | **Done** |
| 4 | 2b-1 EIIR parse once; Mouseprice unused read | Approved | **Done, kept** |
| 5 | Q35 (feature A, the exact 3-line change) | Approved | **Done** |
| 6 | 2b-2 LR logging; `SCRAPER_DEBUG_ARTIFACTS`; the 2 Stage 1 tests | Approved | **Done**, with one correction (below) |
| 7 | 2b-3 / Q29 shadow hit-rate logging | Deferred until the result-cache decision | Not implemented |
| 8 | 2a-1/2/3 sessions, 2a-6/7 proxy cache, 2a-8 `load_dotenv` | Do not implement | Not implemented |
| 9 | Write-once per-process objects | Approved, with conditions | Applied to the S3 client (the only one kept) |

**What changed (production code):**
- **`app/core/s3.py` (16c).**
  - `_build_s3_client()` now uses a private `boto3.session.Session()`, never boto3's shared default session. The region, keys and `Config` (timeouts 5/10 s, `max_attempts` 2) are unchanged.
  - `_get_s3_client()` creates the client once per process, under a `threading.Lock`, and records the process id: a forked or spawned process builds its own client and never shares one across processes.
  - A failed creation is not cached; it raises as before and is retried on the next upload. The client is thread-safe (boto3 documents this), and no session state is shared between threads after creation.
  - The `ValueError` checks, `RuntimeError("S3 upload failed.")`, the `put_object` arguments and the URL format are unchanged.
- **S1, proxy credentials out of the logs.**
  - `scrapers/parkers/scraper.py`, `scrapers/mouseprice_scraper.py` and feature C `scrapers/rightmove/scraper.py` now log `Skipping invalid proxy line N: expected host:port:user:password`. The line itself (host, user, password) is never logged.
  - Parsing of valid lines is unchanged. Feature C's diff is exactly 2 lines in `load_proxies`.
- **16a, parse once.**
  - `scrapers/eiir/parser.py`: new `parse_html()`. `is_results_page`, `parse_results`, `parse_total_records` and `parse_next_page_url` accept the page text (as before) or the shared tree.
  - `scrapers/eiir/scraper.py`: each results page is parsed once and the tree shared by the helpers. Checked: no helper changes the tree (only `select`, `find`, `get_text` and attribute reads).
  - `scrapers/mouseprice_scraper.py`: the `page.content()` after the Anubis wait, whose value was always overwritten after the chart wait, is removed. The returned HTML is the same later read as before.
- **Q35 (feature A, `scrapers/idu/scraper.py`).** Exactly the approved change:
  - the import of `unique_stamp`;
  - the unused `_ts` line removed and its comment updated;
  - the fallback name `IDU-{unique_stamp()}.pdf`, e.g. `IDU-20261224_093000_3fa9c2d1.pdf`.
  - The search-id name `IDU-{search_id}.pdf` is unchanged.
- **16e, LR portal logging.**
  - `scrapers/landregistry/scraper.py`: all 64 `print(..., flush=True)` lines go through `_lr_log()`, i.e. the module logger with the same `[LR-DEBUG] ` text.
    - 56 step lines stay at INFO. `main.py` logs INFO to stderr, which supervisord sends to the container log, as before.
    - 8 verbose lines go to DEBUG: the Cloudflare and login wait loops, the user agent, the launch args, and the input/button counts and per-element lines.
    - The context repr, URL and exception lines stay at INFO. This deviates from the proposal, to keep today's operational logging.
  - No credential is passed to the logger (Stage 1 sentinels pass on stdout and logs).
- **16e, debug files.**
  - New `scrapers/common/debug_artifacts.py` (`SCRAPER_DEBUG_ARTIFACTS`, **default on**; only `0`, `false`, `no` or `off` turn it off; read on each use).
  - It controls `debug/eiir_last.html`, `debug/counciltax_last.html` (success and exception paths) and the 4 LR progress screenshots: `initial_page`, `after_human_sim`, `before_login_click`, `after_login_click`.
  - Error-path screenshots and evidence screenshots are not affected. The council tax message "No properties found - check debug/counciltax_last.html" is unchanged.
  - `backend/.env.example` documents the switch (commented out).
- **Tests changed:** `tests/test_stage1_secrets.py`. Only the 2 approved tests changed: they now read the "Credentials source" line from the log instead of stdout. The sentinel checks over stdout and logs are unchanged.

**Correction to the proposal (2b-2):**
- The 5 `[LR-SERVICE]` prints in `app/scrapers/service.py` were **kept as prints**. Converting them would change 2 more Stage 1 tests (`test_stage1_secrets.py` lines 288 and 312), beyond the 2 approved.
- `service.py` is byte-identical.

**16d, user agent: implemented and not kept.**
- **Thread safety (verified):** fake_useragent 2.2.0 sets every instance attribute in `__init__` only. `.random` only reads them and uses the module's `random.choice`. A shared instance is safe for concurrent use: 8 threads × 25 calls left `vars()` unchanged.
- **Figures** (*Measured, Windows laptop*, a fresh process per case, an LR job plus a Mouseprice request per "job"):

| | CPU per build | Python memory still held | Process private memory after 1 job / 20 jobs |
|---|---|---|---|
| Built per request (today) | 21.9 ms | 0 MB | +4.0 / +15.0 MB |
| One per process | 0 ms after the first | 18.5 MB (9.2 MB per filter set) | +24.6 / +25.9 MB |

- About 11 MB more per worker after 20 jobs, and 18.5 MB held for good. Phase 5 allows no RAM trade-off, so the item was reverted on its own. The LR portal and Mouseprice lines are byte-identical to before, and the helper file was deleted.
- **The user's decision (2026-12-24): deferred, not approved for implementation; do not reintroduce it now.** Recorded as an evaluated optimisation, rejected for its memory overhead (D26, §C.10). Reconsider it only if later resource measurements (batch 6) show that user-agent generation is a meaningful CPU bottleneck and the RAM trade-off is justified.

**Measurements of the kept items** (*Measured, Windows laptop*, offline; production figures come in batch 6):

| Item | CPU before → after | RAM before → after |
|---|---|---|
| S3 client | first upload 297 → 203 ms; each later upload 5.6 → 0 ms (up to 5 uploads per LR job) | Python held 12.0 → 12.3 MB (the one client kept, +0.3 MB); process private after 1 / 20 jobs +15.9 / +18.9 → +14.7 / +15.8 MB (**lower**) |
| EIIR parse once | full-page parses on a 4-page lookup: 13 → 4; test-harness lookup 22.7 → 20.3 ms; helpers on page 1: 5.2 → 2.0 ms; later page 3.8 → 2.1 ms (test fixtures, not real pages) | peak during the lookup 1.01 → 0.66 MB |
| Mouseprice | one `page.content()` fewer per Anubis-challenged request (3 → 2) | one page string fewer |
| S1, Q35, 16e | not performance items (security, correctness, log hygiene) | – |

**16g, screenshot and snapshot audit (documentation; evidence unchanged):**
- **Evidence:** one evidence screenshot per scraper, returned as `screenshot_url` (12 scrapers). Unchanged.
- **LR portal:** 5 full-page screenshots and 5 S3 uploads per successful job.
  - 4 are progress (debug) screenshots, now behind the switch (default on, so unchanged).
  - `before_login_click` shows the typed username (F3; the password is masked).
  - Error-path screenshots (`cloudflare_blocked`, `no_login_form`, `login_failed`, `ocform_missing`, `no_results`) are not behind the switch.
- **Other scrapers:**
  - IDU: one screenshot per failed attempt.
  - Parkers: screenshots on errors.
  - LPS launches a second browser just to screenshot the generic search page.
  - Mouseprice launches a browser to render its saved HTML.
  - None of these changed.
- **Snapshots:** `debug/eiir_last.html` and `debug/counciltax_last.html`, now behind the switch. F3 and the S3 retention of debug screenshots belong to Q12 and the personal-data policy (not changed).

**Tests:**
- **New file `backend/tests/test_batch2_phase5.py`:** 25 tests, 24 subtests, offline (no AWS, network or site). It covers:
  - S3: one client over two uploads and over 8 threads; failure not cached; errors unchanged; a new process builds its own; a private session with the same settings.
  - S1: Parkers, Mouseprice and Rightmove, with a sentinel user and password in malformed lines: never logged; line numbers logged; valid lines parsed as before.
  - EIIR: the same answers from text and from the tree on 5 pages; no helper changes the tree; one parse per results page load (also on an error-page retry).
  - Mouseprice: 2 reads, with the final one returned.
  - Q35: the source line, the name format, and 100 unique names in one second.
  - LR: no `print(` left; INFO and DEBUG levels; progress screenshots follow the switch, while evidence and error-path screenshots stay.
  - The switch values; EIIR and council tax debug files on by default and absent when off, with the same results and message.
- **Against the pre-batch-2 code** (old modules loaded from the backup): 16 of the 25 tests fail (24 failures counting subtests), each on the behaviour its item changes. The Q35 and LR-source tests read the current file, so they were not part of that run.
- **Runs** (Windows, `backend/`, `-p no:cacheprovider`):
  - the new file: 31 passed, 24 subtests before the 16d revert (6 user-agent tests then removed); 25 passed after it;
  - combined regression, before the 16d revert (`scrapers/eiir`, `scrapers/idu/tests`, `scrapers/rightmove/tests`, `scrapers/idu_api/tests`, `scrapers/propertydata/tests`, `tests/test_phase4_*`, `test_naming`, `test_stage1_secrets`, `test_phase2_routes`, `test_phase3_idu`, `test_batch1_lr_portal_documents`, `test_atomic_write`, the new file): **654 passed, 261 subtests, 0 failed**;
  - after the revert (the new file, Stage 1 secrets, batch 1a, b3 cleanup, Phase 2 routes): **150 passed, 150 subtests**;
  - **full Windows suite:** first run, before the revert: 909 passed, 4 skipped, 566 subtests, 161 s. **Final run, on the final code: 903 passed, 4 skipped (Linux-only), 566 subtests, 0 failed, 166 s.** One warning, the existing `datetime.utcnow()` in `scrapers/listentotaxman.py`.
  - **Not run:** Linux (batch V); no live external operation.

**Checks:**
- The 84 files that were already changed or untracked before batch 2 (hashes in the session scratchpad `pre_batch2`) are byte-identical, apart from the intended 10: `scrapers/landregistry/scraper.py`, `scrapers/mouseprice_scraper.py`, `scrapers/parkers/scraper.py`, `scrapers/rightmove/scraper.py`, `scrapers/eiir/scraper.py`, `scrapers/idu/scraper.py`, `scrapers/counciltax/scraper.py`, `backend/.env.example`, `tests/test_stage1_secrets.py` and this guide.
- `s3.py` and `eiir/parser.py` were clean before and are now modified. The only new paths are `scrapers/common/debug_artifacts.py` and `tests/test_batch2_phase5.py`.
- The CRLF files keep CRLF (CR count = line count). Two whitespace-only blank-line changes made while editing were restored, so the Parkers and Mouseprice diffs hold only the approved lines.
- The feature A diff is exactly the approved change, and feature C's exactly the 2 S1 lines. Feature B, CAT, Docker and deployment files are untouched.
- No commit, push or deploy.

**Still open after batch 2:** Q29 (deferred); Q23 (batch 1c); Q31, Q32 and Q34(b) (batch 3); Q12 (batch 4); findings F2–F5 (§C.15.7, unchanged); Linux (batch V); production measurement (batch 6).


#### C.15.9 Batch 3 decision packet and record (response correctness: Q31, Q32, Q34(b); prepared and approved 2026-12-24; implemented on Windows, the Business Gateway items after a second approval)

**Status (updated 2026-12-24):** the packet below was approved by the user the same day and implemented on Windows. The three Business Gateway items were held at first because the CAT check failed; the user then approved the safe alternative and they were implemented the same day. **The batch 3 record follows the packet** (decisions, the Gateway blocker and the proposed alternative, what was done, deviations, tests). The packet text below is kept as prepared. *When the packet was prepared:* preparation only. Nothing was implemented: no production code or test changed, and CAT was only read (`case-assessment-tool` `staging` at `a971f3ed`; its one untracked file was left alone). The **deployed** CAT version is not verified. Facts come from read-only inspection of the working tree, and the deciding facts were checked a second time in the code; line numbers are working-tree line numbers.

**What CAT calls (this decides the risk of each fix).** CAT reads failure only from the body (HTTP is always 200), and automatic tasks retry a truthy `error` 3 times (300/900/1800 s + jitter) unless it contains one of the 4 permanent phrases (`cases/tasks.py:544-577`). `to_dict` is not one of them (the guide's §C.13 list of 5 is corrected here).

| Route | Called by CAT? | What a new `error` does in CAT |
|---|---|---|
| child maintenance | **No** | – (frontend only) |
| Mouseprice | Yes, valuation (`platform/scrapers.py:1629`) | `error` is checked first (`:1787`): row `failed` with `error` as message; no retry; overwrites the row |
| Parkers | Yes (rerun task; legacy blob; comparison) | rerun: `failed` + message, the estimate is still computed; legacy/comparison ignore `error` |
| Nationwide | Yes (`:1438`, inline, comparison) | `failed` (or `no_result` if the text contains "no results found", "results container not found", "results list not found"); overwrites the row; equity then loses Nationwide |
| council tax | Yes (`:730`) | **ignored**: CAT reads only `properties` |
| taxman | Yes (`:882`, automatic + manual) | `error` drops the payslip; retried 3× (automatic) |
| LPS | Yes (raw JSON stored) | ignored (FAILED only with `success: false` in the stored check); nothing reads the payload |
| LR portal | **No** (only `method=gateway`) | – (frontend only) |
| LR Business Gateway | Yes (order, `/result`, `/poll`) | by `code` (below); `error` is cleared on `ok` |
| IDU browser `/scrapers/idu` | Yes (no `method`) | the **whole result is replaced** by `{status:error}` (all sections dropped), finding "Check failed", retried 3× = **3 new TraceSmart searches** |
| `/idu/start`, `?method=api` | **No** | – |

**Group 1: LR Business Gateway safety (paid orders). Recommended first, highest priority.**

| ID | Today (verified) | Proposal and exact response | Files | CAT check | Tests | Recommend |
|---|---|---|---|---|---|---|
| **3b-S** (new finding, **double-charge risk**) | At stage `"oc1"` the order has been sent (`service.py:300-312`: stage set before `official_copy_title_known`). A `ValueError` after that (e.g. `binascii.Error` from `base64.b64decode`, `client.py:304`) or a `FileNotFoundError` while saving is returned as **`config`** (`service.py:515-517`); an unknown response type as **`unexpected`** (`:293`) | When `res["stage"] == "oc1"`, those two become **`code: "transport"`, `stage: "oc1"`**, `error`: *"The reply to the official-copy order could not be read ({original text}). The order may have been placed and charged: check for its reply before ordering again."* Stage `""`/`"epd"` keep `config`/`unexpected` (nothing was bought) | `scrapers/landregistry_bg/service.py` (not a feature file) | `config` and `unexpected` are in CAT's `_NOTHING_BOUGHT` (`land_registry_order.py:102`): today CAT marks the order FAILED and **shows "Order again"**. `transport` with stage ≠ `epd` gives UNKNOWN on order (button held); on collect CAT polls HMLR by `message_ids.oc1` (free) | New: each exception at oc1 gives `transport`/`oc1`; at `""`/`epd` unchanged. No existing test asserts `config`/`unexpected` (checked) | **Implement** |
| **3b-3** (Q31 item 10b, the `in_progress` leak) | `order()` stores `in_progress`, then `_order`; an exception outside the caught types (`ssl.SSLError` at client setup; `zipfile.BadZipFile`, `zlib.error`, `OSError` while saving/previewing at oc1) skips the final store: **HTTP 500 and `in_progress` forever**. `poll()` the same. Every EPD re-poll then returns the stuck `in_progress` | A last `except Exception` in `_order` and `_poll` (not in `order()`/`poll()`): stage `"oc1"` → `transport`/`oc1` with the 3b-S text; stage `""`/`"epd"` → `unexpected` with *"Business Gateway request failed unexpectedly before any order was placed; see the server log"*. **HTTP option B (recommended):** store that result, then re-raise, so the route still answers 500 as today. Option A: return it as a 200 body (an HTTP status change; needs approval as an exception to "preserve statuses") | `scrapers/landregistry_bg/service.py` | On 500 CAT reads `transport`/`unknown` → UNKNOWN (button held); "Check for reply" then reads the stored result: `transport`/`oc1` → HMLR poll; `unexpected` → FAILED with the button (correct: nothing bought) | New per stage (`""`, `epd`, `oc1`: `OSError`, `BadZipFile`) and an EPD re-poll after an oc1 exception. **Constraint:** `test_phase4_lr_bg_poll.py::OrderUnchangedTests` checks the `in_progress` line in `order()` verbatim: keep it. `LockFailureTests`/`SequentialEquivalenceTests` stay green only if the catch is inside `_order`/`_poll` | **Implement (option B)** |
| **3b-2** (Q31 item 10a, `ok` checks) | `ok` (`_apply_oc1`, `:278-292`) ignores a requested title plan that did not come back, and register parse problems | Keep `code: "ok"`. Add `error` only when a requested title plan is missing: *"The title plan was ordered but HM Land Registry did not return it; the register is complete. Check the HMLR portal before ordering the plan again."* **Do not** lower `ok` for parse problems | `scrapers/landregistry_bg/service.py` | CAT always sends `order_title_plan=false`, so never affected; on `ok` it clears `error` and reads the PDF itself (`_file_register`). Lowering `ok` would stop a paid, valid register from being filed. A new code is unsafe (CAT's default is FAILED) | New: plan requested and missing → `ok` + error; register-only unchanged. Existing BG tests unchanged (their fake PDFs give a `parse_error`, which stays allowed) | **Implement** (small) |

**Group 2: LR portal (`/scrapers/landregistry`; not called by CAT; the frontend shows `error`).**

| ID | Today | Proposal and exact response | Files | Tests | Recommend |
|---|---|---|---|---|---|
| **3b-1a** (Q34(b)) | Step 6 (`scraper.py:577-584`): any page without an `OCS2205.do` link within 30 s is `error: "no_results"`, including a session signed out by another login on the same account (it lands on `pkmslogin`) and HMLR error pages. This is **before payment** (step 10) | Before setting `no_results`, check the signals the code already uses (`"pkmslogin" in page.url`, `input#username` visible, `a[href='/pkmsdisplace']`). If found: `error`: *"Land Registry session ended before the search results (signed out, or signed in elsewhere). Nothing was ordered."* No re-login (it would displace the other session again). Everything else stays `"no_results"` | `scrapers/landregistry/scraper.py` | `test_phase2_routes.py::test_session_displaced_after_search_reads_as_no_results_REPORTED` flips to the new text (it was written to record this gap); new: a genuine no-results page keeps `"no_results"` | **Implement** |
| **3b-1b** (Q31 item 3) | After payment: neither PDF link found → no error; register requested but only the plan offered → no error; a requested plan missing → no error (all hidden by bare `except: pass`, `:639-651`); a PDF parse failure only in `register_data["parse_error"]`; missing section headings give empty sections with `parse_error: None` | After step 12, when no download error already explains it, set `error` (joined with ` | ` to any existing one): register requested and not downloaded → *"The register was not available after the order was submitted. The order may have been charged: check the HMLR portal before ordering again."*; register downloaded but sections A or B empty, or a `parse_error` → *"The register was downloaded but could not be read (sections A/B not found). The PDF is kept; the order was charged."* Title plan requested and missing: **Q32-10** | `scrapers/landregistry/scraper.py` (check in the scraper, **not** `pdf_parser.py`, which Business Gateway shares) | Test **fakes** change, not their intent: batch 1a `_fake_parse` must return A/B sections (4 no-error tests), b3 `LrPortalCleanupTests` "normal finish" page needs links (5 tests), batch 2 `LrProgressLinesTests` (2); 3 batch 1a tests that assert the gap flip (`test_no_document_links_returns_without_error_and_downloads_nothing`, `test_a_requested_title_plan_that_is_not_offered_gives_no_error`, `test_an_unreadable_pdf_is_recorded_as_parse_error_without_error`) | **Implement** register checks; title plan per Q32-10 |
| 3b-1c (optional) | The outer `except` (`:702-703`) replaces an earlier download error with the later one | Join the texts with ` | ` instead | same | new | Optional |
| **F7** (new finding, outside Q31) | When the search matches several titles, `.first.click()` (`:585`) **orders the first one without asking** | Not proposed in this batch: a fix (error before ordering when >1 title, as Business Gateway's `multiple_titles` does) needs its own design and response text. Recorded | – | – | Record; decide separately. **Done 2026-12-25 in batch LR-1 (§C.15.11)** |

**Group 3: quick browser routes.**

| ID | Today (verified) | Proposal and exact response | Files | CAT check | Tests | Recommend |
|---|---|---|---|---|---|---|
| **3a-1** child maintenance (Q31 item 1) | `result_text` starts as the placeholder "Could not find result calculation." (`scraper.py:621`), so the guard `if not result.result` (`:125`) never fires | Start `result_text` as `""`, so the **existing** guard returns its **existing** text `"Could not parse final result page"`. `reason` placeholder unchanged. Final-page detection and the Continue fallback: not changed (needs live HTML) | `scrapers/child_maintenance/scraper.py` | Not called by CAT | 4 test fakes need result paragraphs (`test_phase4_browser_cleanup.py` CM success and 50-failures tests; `test_phase4_file_safety.py:182, :260`); new: no paragraphs → that error | **Implement** |
| **3a-2** Mouseprice (Q31 item 2) | `parse_success: False` with no `error` key (`mouseprice_scraper.py:653-664`), including an Anubis page that never cleared | Only when `parse_success` is False and `no_results` is False: add `"error": "Mouseprice page could not be read: none of the sales figures were found (the page may be a bot check)"`. `no_results` and partial results unchanged (Q32-8/9). The success key set is unchanged | `scrapers/mouseprice_scraper.py` Today CAT stores such a page as `partial` (all figures "N/A", so no average price); with the `error` it becomes `failed` with this text. Equity is unaffected (`partial` is never used). No retry | New for each path; none existing affected | **Implement** |
| **3a-3** Parkers (Q31 item 6) | Success return does not check prices (`parkers/scraper.py:407-421`); all prices can be None (or `""`) with no error | If no price is truthy (Q32-7 decides "any" vs a set): `error: "extraction_error"`, `message: "Vehicle found but no valuation prices were read from the page"` (the route's code+message style); vehicle fields kept | `scrapers/parkers/scraper.py` | Rerun task: `failed` + message; the frontend keys on `error === 'not_found'`, so `extraction_error` shows as an error | A truthiness check keeps the b3 fakes green (their prices are MagicMocks) | **Implement** |
| **3a-4** Nationwide (Q31 item 4) | `error` only when from-label, to-label **and** percentage are all empty (`nationwide/parser.py:15-17`); positional `dds[2]` | In `parse_results`: when `percentage_change` is empty or not a percentage (`-?\d+(\.\d+)?%`), `error: "Nationwide showed incomplete figures: no percentage change was read"`; the all-empty case keeps `"No results found"`. `from_value`/`to_value` stay optional (CAT does not need them) | `scrapers/nationwide/parser.py` | `failed` row (the text avoids CAT's three "no result" phrases); equity falls back to Mouseprice + PropertyData. Today such a row is stored as a success although no percentage was read | Cleanup and naming tests patch `parse_results`: unchanged; new parser tests | **Implement** |
| **3a-5** council tax (Q31 item 5) | Rows with a blank band or `annual_amount` 0.0 accepted; rows from any table; `band = [:1]`, so "Band C" would read "B" (**F6**); the table wait only warns | Keep every row (CAT matches the client's address in them). In the parser, set `error: "Council tax results incomplete: {n} of {m} rows have no band or annual amount"` when any row is short. F6 and the any-table rule: not changed (needs live HTML) | `scrapers/counciltax/parser.py` (inside the parser, so the cleanup test that patches `parse_properties` is unaffected) | **CAT ignores `error`**: no effect. Frontend shows it | New parser tests; the exact-text tests ("No properties found - check debug/counciltax_last.html", "Council tax fetch failed: …") unchanged | **Implement** (low value; frontend only) |
| **3a-6** taxman (Q31 item 9) | Form inputs that fail only warn (`_select :852`, `_fill :891`, `_checkbox :952`); only Gross Pay is reconciled | (i) After reconciliation require the rows Total Tax Due, National Insurance (unless `no_ni`) and Net Wage: `error: "Payslip is missing the {rows} row(s); page structure may have changed."` (ii) Input-apply checks: **defer** until production logs show whether these warnings fire on normal runs (batch 6); offline we cannot tell a missing optional selector from a failed input | `scrapers/listentotaxman.py` | `error` drops the payslip; automatic runs retry 3× | None existing affected; new | **Implement (i)**; defer (ii) |
| **3a-7** LPS (Q31 item 7) | Zero results: `error ""`, `success: false`; stops at `max_pages` with no flag; detail errors nested; a failure before the `try` returns `{error, results}` | (a) zero results: `error: "No properties found for this search"` (Q32-3); (b) last page full at `max_pages`: **new key** `truncated: true` (as EIIR), not an error; (c) any detail error: `error: "Details could not be read for {n} of {m} properties"`; (d) the pre-`try` shape: unchanged (changing it changes the busy shape) | `scrapers/lps/scraper.py`, `scrapers/lps/models.py` | CAT ignores (raw JSON stored, nothing reads it) | (a) changes `test_phase4_browser_cleanup.py` LPS zero-results test and possibly `test_naming.py:256-269`; (b) adds a key: an approved exception to "preserve response structures" | **Implement (a), (c)**; (b) only if the new key is approved |

**Group 4: IDU.**

| ID | Today (verified) | Finding | Recommend |
|---|---|---|---|
| **3c-1** browser unexpanded PEP & Sanction (Q31 item 4; feature A) | Expansion failures only warn (`idu/scraper.py:705-760`). An unread section parses as `([], "")`; a genuinely clear one as `"No matches found"` (`test_pep_sanctions.py:62-65`), so the two can be told apart | **CAT does not depend on the section for the verdict:** `pep_sanction = "alert" if pep_entries else` the summary-table status (`platform/scrapers.py:518`), and the summary table is read whether or not sections expand. An `error` would make CAT **discard the whole result** (including real alerts) and run **3 new TraceSmart searches** | **Do not implement an `error`.** Option (needs approval as a new key): an additive `pep_section_read: false` flag that CAT ignores. Recommended: no change; record |
| 3c-1b `/idu/start` `"status": "complete"` with `result.error` | Stored at `service.py:949-954` | CAT never calls it; the frontend already shows `result.error` inline | **No change**; record |
| **3c-2** IDU API report-type checks (Q31 item 11; feature B) | With `IDU_API_REPORT_TYPE_ID` set, requested checks are `()` (`provider.py:197-198`), so even a report with **no checks at all** is `ok` | A report with none of the known sections → `code: "incomplete"` with the existing prefix: *"IDU API search {id} is incomplete, so it cannot be relied on as clear: the report contains none of the checks"*. Optional: `IDU_API_EXPECTED_ACTIONS` (unset = today). Blank verdict without a scorecard: unchanged (normal) | `scrapers/idu_api/mapping.py` (+ `provider.py`/`config.py` for the option) | **Implement** the zero-sections rule (CAT does not call it; `test_report_type_does_not_expect_particular_checks` stays green: it has other sections). Option only if wanted |

**Q32 policy decisions (needed by the fixes above).**

| # | Question | Today | Recommendation |
|---|---|---|---|
| Q32-1 | Council tax: no properties is an error? | Error | Keep |
| Q32-2 | Rightmove addresses: none is an error? | Error | Keep |
| Q32-3 | LPS: zero results is an error? | Silent (`error ""`, `success: false`) | Error "No properties found for this search" (3a-7a) |
| Q32-4 | Sale histories (Rightmove, PropertyData) may be empty? | Yes | Keep |
| Q32-5 | IDU `{}` section means clear? | CAT reads the summary table | Keep; no scraper change (3c-1) |
| Q32-6 | Evidence (screenshot/PDF) required anywhere? | Only Parkers, in effect | No new requirement |
| Q32-7 | Parkers: which prices are mandatory? | None | At least one price (3a-3) |
| Q32-8 | Mouseprice `no_results` legitimate? | No `error`; CAT already marks it failed with its reason | Keep (no `error`) |
| Q32-9 | Mouseprice partial (1–2 of 3 figures) acceptable? | Yes (CAT `partial`) | Keep |
| Q32-10 | LR portal: requested title plan not offered → error? | Silent | Error *"The title plan was requested but was not offered after the order; the register is complete."* (frequent: the portal defaults to ordering the plan) |
| Q32-11 | Nationwide: which figures are mandatory? | Any one | The percentage change (3a-4) |

**Implementation groups (one session after approval; each group tested before the next).**

| Order | Group | Items | Shared files and tests | Depends on |
|---|---|---|---|---|
| 1 | LR Business Gateway safety | 3b-S, 3b-3, 3b-2 | `landregistry_bg/service.py`; `test_landregistry_bg_service.py`, `test_phase4_lr_bg_poll.py` | – (3b-S before 3b-3: same except lists) |
| 2 | LR portal | 3b-1a, 3b-1b, (3b-1c) | `landregistry/scraper.py`; batch 1a, b3, batch 2 LR fakes; `test_phase2_routes.py` | Q32-10 |
| 3 | quick routes | 3a-1 … 3a-7 | separate files; shared fakes only in the Phase 4 cleanup and naming tests | Q32-3, 7, 8, 9, 11; the LPS key (3a-7b) |
| 4 | IDU API | 3c-2 | feature B `scrapers/idu_api/` | feature B approval |
| – | not implemented | 3c-1, 3c-1b, F7, 3a-6(ii), council tax F6 | – | recorded |

- **Can go together:** groups 1–3 touch no feature files and do not share production files across groups. Group 4 needs feature B approval.
- **Needs separate approval:** each response change (an approved exception to the baseline rule); the LPS `truncated` key; option A of 3b-3 (HTTP status); feature B for 3c-2.
- **Uncommitted work:** `nationwide/parser.py`, `counciltax/parser.py` and `lps/models.py` are clean (committed). The other target files already hold uncommitted changes (this plan's phases and earlier work): the fixes are small edits on top, nothing is discarded or reverted. No feature A or C file is touched; feature B only for 3c-2.
- **Tests after implementation:** per item above; then the combined regression (Phase 2 routes incl. the M1 matrix, which is unaffected because its fakes replace whole scrapers; Phase 4 cleanup and file safety; batch 1a and 2; LR BG; IDU API; naming) and the full Windows suite once. Linux in batch V.
- **CAT is not changed** by any item. Two CAT-side observations, for the user only: CAT shows "Order again" after `no_document`/`wrong_document` although its own text says the order may have been charged; and a failed valuation run overwrites the previous good row.

**Corrections to earlier sections found while preparing this packet:**
- §C.13: CAT's permanent-failure list has **4** phrases; `to_dict` is not among them (CAT rewrites that message and retries it).
- §C.12 "No tests" is out of date for child maintenance, council tax, LPS, Nationwide, Parkers and Mouseprice: the Phase 4 cleanup, file-safety and naming tests now exercise them, and some lock in today's gaps (listed above).
- §C.12 says CAT reads a truncated EIIR as clear; unchanged and still deferred (D23).


**Batch 3 record (implemented on Windows 2026-12-24; the Business Gateway items in a second session the same day, Gateway findings F8 and F9 in a third).**

**The user's decisions (2026-12-24).**

| Item | Decision |
|---|---|
| 3b-S (Gateway, error after the order was sent) | Conditional: first a read-only CAT check that `code "transport"`, `stage "oc1"` cannot make CAT mark the order failed and offer another paid order. If it can, do not implement; present a safe alternative that keeps the payment state uncertain |
| 3b-3 (Gateway, stuck `in_progress`) | Approved, option B (store a safe result by stage, re-raise, HTTP 500 kept). "Once the order request may have reached the Gateway, never record the result as definitely unpaid or safe to retry" |
| 3b-2 (Gateway, missing title plan) | Approved: keep the confirmation that the order succeeded; a document problem must not read as "nothing was purchased" |
| Gateway hold rule | If the 3b-S response is unsafe, hold Gateway items 1–3 together and report the exact blocker |
| 3b-1a, 3b-1b, 3b-1c (LR portal) | Approved. "Nothing was ordered" only where the code can establish that no order was submitted; document failures after payment keep the purchase status |
| 3a-1 … 3a-7 (quick routes) | Approved, except 3a-6(ii) taxman input checks (deferred until production logs are available) |
| Council tax | Keep every valid row |
| Taxman required rows | Total Tax Due, National Insurance, Net Wage |
| LPS | 3a-7a and 3a-7c approved; 3a-7b `truncated` approved subject to a consumer compatibility check; no result value changed or valid result removed |
| 3c-2 (IDU API, feature B) | Approved: a report with no checks at all is incomplete; genuine alerts and other report information kept; incomplete evidence never becomes clear. (`IDU_API_EXPECTED_ACTIONS` was not approved and is not built) |
| 3c-1, 3c-1b (IDU browser, `/idu/start`) | No change |
| Q32-1 … Q32-11 | Approved as recommended |
| F6, F7 | Record only |

**Central requirement (the user's words):** incomplete or uncertain evidence must never be presented as a successful clear result, and a possibly paid Land Registry order must never be treated as safely retryable.

**Group 1, Business Gateway: first held (3b-S, 3b-3, 3b-2); the first session changed no Gateway code.**

- **CAT check result: `transport` + `oc1` is unsafe.** CAT `case-assessment-backend/case_assesment/cases/declared/services/land_registry_order.py` (`staging` at `a971f3ed`, read only):
  - On **order** it is safe: `_apply_reply` (`:1218`, branch `:1250-1253`) gives UNKNOWN and `_block_reason` (`:524`) holds the button.
  - On **"Check for reply"** it is not. `_look_for_reply` (`:1365`) returns a stored result as it is only when its code is in `_FINAL` (`:1358`), or it is `transport`+`epd`, `in_progress`, `unreachable` or `transport`+`unknown` (`:1377-1380`). A stored `transport`+`oc1` matches none of these, so CAT goes on to poll HMLR by `message_ids.oc1` (`:1390-1394`). When that poll answers `rejected`, `fault`, `invalid` or `not_found`, CAT turns it into `{"code": "fault", "error": _NO_REPLY}` (`:1395-1396`; `_NO_REPLY`, `:1361`, says the order "was probably never placed"). `fault` is in `_NOTHING_BOUGHT` (`:102`), so the order becomes FAILED and **"Order again" returns**.
  - That is exactly the case 3b-S is about: the order was sent, but its reply could not be read. HMLR may well answer the poll with `not_found` (for example, before the order is indexed). The change would therefore introduce the double-charge path it was meant to close. Under the hold rule, 3b-S, 3b-3 and 3b-2 are not implemented.
- **Safe alternative (approved by the user 2026-12-24; implemented below):** for an error at stage `oc1` (3b-S, and the oc1 branch of 3b-3), return **`code "transport"`, `stage "unknown"`** with the same error text.
  - On order: UNKNOWN, button held (`:1250-1253`).
  - On collect: returned as stored (`:1379-1380`), a note only. CAT never polls HMLR, never turns it into FAILED, and never shows "Order again".
  - Trade-off: the order stays UNKNOWN until a manager checks the HMLR portal; nothing clears it automatically.
  - Stage `""`/`"epd"` (nothing bought) keep `config`/`unexpected` as proposed.
  - 3b-2 (keep `ok`, add an `error` for a missing title plan) does not depend on this and can go with it.
- Until the second session, today's behaviour stood, and with it the live hazard recorded in the packet: `config`/`unexpected` at stage `oc1`, `service.py:293` and `:515-517`. The HTTP 500 path (`in_progress` kept) is already fail-safe in CAT: collect shows "still working".

**Group 1 implementation (the user approved the alternative on 2026-12-24; done on Windows the same day, in a second session).**

- **Approved:**
  - 3b-S and 3b-3 as `code "transport"`, `stage "unknown"`; 3b-3 stores that result, then re-raises (HTTP 500 kept);
  - 3b-2 keeps `code "ok"` and adds an `error`.
- **Safeguards set by the user:**
  - `unknown` only after the order may have reached HMLR;
  - failures before that keep their behaviour;
  - the result is stored before returning or raising;
  - CAT's Check for reply returns it unchanged, never polls HMLR, never marks it failed and never offers Order again;
  - the order stays unknown until a manager checks;
  - the busy reply (`unreachable`, stage `""`) is unchanged.
- **Invariant (the user's words):** "once a paid order may have been submitted, uncertainty must never become permission to order again automatically."

What `scrapers/landregistry_bg/service.py` now does:

| Where | Before | Now |
|---|---|---|
| `_order`, `ValueError`/`FileNotFoundError` at stage `oc1` (e.g. `binascii.Error` decoding a document, a save path missing) | `config` | `transport`/`unknown`, `error` `MSG_OUTCOME_UNKNOWN`: *"The official copy order may have been placed and charged, but its outcome could not be confirmed ({detail}). Check the HMLR portal before ordering again."* (detail = the exception text, as `config` returned before) |
| `_apply_oc1`, unknown response type (order or collect) | `unexpected` | `transport`/`unknown`, detail *"unexpected response type '…'"*; price and HMLR reference kept |
| `_order`, any other exception at stage `oc1` (`BadZipFile`, `zlib.error`, `OSError`/`PermissionError` saving, `KeyError` …) | escaped: HTTP 500, `in_progress` stored for good | `transport`/`unknown` (detail = the exception's type name only, "see the server log": its text may name server paths) **stored, then re-raised** (HTTP 500 as before); traceback in the server log |
| `_order`, any other exception at stage `""` or `"epd"` (e.g. `ssl.SSLError` at setup) | same leak | `unexpected`, *"Business Gateway request failed unexpectedly before any order was placed; see the server log"*, stored, then re-raised. Nothing was ordered, so CAT may offer the order again (correct) |
| `_poll`, collecting an OC1 order (`service "oc1"`) or an EPD reply that went on to order (stage `oc1`): `ValueError`/`FileNotFoundError`, unknown type, any other exception | `config` / `unexpected` / leak | `transport`/`unknown` (stored under `<base>`; other exceptions re-raised). This includes a failure while setting up the client to collect: the order being collected exists, so a missing certificate says nothing about it |
| `_poll`, EPD poll failing before it orders | `config` / leak | `config` unchanged; other exceptions → `unexpected`, stored, re-raised; the EPD may be polled again (nothing was ordered) |
| `poll()` EPD check-and-mark (11g) | returns the stored result when its stage is `oc1` or its code is `ok`/`no_document`/`in_progress` | also when it is `transport`/`unknown` (`is_outcome_unknown`). **Required:** without it a later EPD poll would pass the guard and order a second time |
| `_apply_oc1`, success with a requested title plan missing (3b-2) | `ok`, no error | `ok` kept (CAT clears `error` on `ok` and files the register); `error` `MSG_TITLE_PLAN_MISSING` *"The title plan was ordered but HM Land Registry did not return it; the register is complete. Check the HMLR portal before ordering the plan again."*, or, for a plan-only order, `MSG_TITLE_PLAN_ONLY_MISSING` (the same without "the register is complete") |
| Unchanged | | `BGTransportError` (`transport` at `epd`/`oc1`), `BGError` (`fault`), `invalid`, `wrong_document`, `no_document`, the busy replies (`_lock_unavailable_result`, the route's `_lr_bg_busy`: `unreachable`, stage `""`), the `in_progress` line in `order()` (checked verbatim by `OrderUnchangedTests`). *(The third session changed the uncertain `oc1` transport and malformed-reply cases: F8/F9 below.)* |

- **Stage `oc1` is the right boundary.** It is set immediately before `official_copy_title_known` (and before `poll_official_copy`). Between the two, nothing can fail before the request is sent: prices are parsed as floats when the config loads, and the only pre-send `ValueError` in the client ("Select at least one of register / title plan") cannot be reached, because `_order_copies` returns `title_only` first.
- **CAT check, run (not only read).** A scratch script (session scratchpad `cat_contract_check.py`) extracted CAT's `_apply_reply`, `_look_for_reply` and `_block_reason` by AST, read only from `staging` `a971f3ed`; CAT was not imported or changed. It ran them on the answers the new code produces, with HMLR's poll faked to answer `not_found`, the worst case.

  | Case | Order → | Check for reply → | Order button |
  |---|---|---|---|
  | `ValueError` at oc1 | unknown | stored result returned, HMLR **not** polled, state unknown | held |
  | unknown response type at oc1 | unknown | same | held |
  | `BadZipFile` at oc1 (HTTP 500, stored) | unknown | same | held |
  | `ValueError` collecting the OC1 order | unknown | same | held |
  | 3b-2 plan missing (`ok` + `error`) | success | success | (register filed) |
  | *comparison: today's `transport`/`oc1`* | unknown | **HMLR polled → `fault` "_NO_REPLY" → failed** | **returned** (F8) |

- **Tests:**
  - New file `tests/test_batch3_gateway.py`: **41 tests, 9 subtests**, offline. It covers failures:
    - before the order is sent (unchanged);
    - after it is sent;
    - while the reply is read (the real client parser on canned SOAP bodies: bad base64, a broken ZIP, an unknown type code, a readable reply);
    - while documents are saved;
    - while the result is stored (a failed store leaves the `in_progress` marker, the caller still gets `unknown`, the original exception is still raised, the result is stored before the raise);
    - on later polls (EPD re-polls never order twice; collecting gives `unknown`).
  - It also covers 3b-2, the busy replies, and a copy of CAT's code sets and `_look_for_reply` rule.
  - Run against the old `service.py`, 34 of the 41 fail; the 7 that pass check unchanged behaviour.
  - The existing Gateway tests are unchanged and green: `test_landregistry_bg_service.py`, `test_phase4_lr_bg_poll.py` (incl. `SequentialEquivalenceTests` against the pre-11g reference and `OrderUnchangedTests`) and `test_phase4_file_safety.py`.
- **Findings outside batch 3 (pre-existing; F8 and F9 approved and done in the third session, F10 in a fourth: see below):**
  - **F8:** a `BGTransportError` on the order (`transport`/`oc1`, e.g. a read timeout after the request was sent) still lets CAT's Check for reply poll HMLR and, on `not_found`/`rejected`/`fault`/`invalid`, mark the order failed and offer Order again (shown in the table above). The same `stage "unknown"` would close it, at the cost of CAT's automatic recovery through HMLR's poll.
  - **F9:** a `BGError` at stage `oc1` gives `fault` (in CAT's `_NOTHING_BOUGHT`: failed, Order again at once). That is right for a genuine SOAP fault, but it also covers a non-XML reply (e.g. a proxy's HTML error page) and a reply without `GatewayResponse` after the order was sent, which are uncertain.
  - **F10 (minor):**
    - `poll(service="oc1")` (manual `/poll` only; CAT never calls it in this state) overwrites a stored `unknown` with whatever HMLR's poll returns;
    - if both the `in_progress` marker and the final store fail (lock directory unusable), nothing is stored and CAT's Check for reply falls back to the HMLR poll, as for F8.

**F8 and F9 (approved by the user 2026-12-24; done on Windows the same day, in a third session).** The user's decision: preventing a possible duplicate paid order matters more than CAT's automatic recovery through HMLR. A genuine HMLR SOAP rejection keeps `fault`, and a failure definitely before submission keeps its behaviour. The rule (the user's words): "once an order may have reached HMLR, an uncertain response must never automatically make that order available for purchase again."

*`scrapers/landregistry_bg/client.py` (was clean):*
- **`BGTransportError.may_have_arrived`** (default True). It is False only for errors that can happen solely while the connection is being made, before any request byte is sent: `ConnectionRefusedError`, `socket.gaierror` (host not found), errno `ECONNREFUSED`/`ENETUNREACH`/`EHOSTUNREACH`, and `ssl.SSLCertVerificationError` (server certificate rejected). urllib raises `URLError` both for a failed connection and for an error while sending, so a `URLError` timeout or reset, another TLS error, a read timeout, a dropped connection or an empty HTTP error all stay True.
- **New `BGMalformedResponse(BGError)`.** It is raised for a non-XML answer (e.g. a proxy's HTML page, with any HTTP status), no SOAP Body, and no `GatewayResponse`. A SOAP fault is still a plain `BGError`. Messages are unchanged.

*`scrapers/landregistry_bg/service.py`:*

| Case | Before | Now |
|---|---|---|
| Order request (stage `oc1`, in `order()` or an EPD poll that goes on to order): no reply that may have arrived (F8) | `transport`/`oc1` | `transport`/`unknown`, `MSG_OUTCOME_UNKNOWN` with the transport text as detail |
| Order request that certainly never left | `transport`/`oc1` | unchanged |
| Order request answered with a malformed reply (F9) | `fault`/`oc1` | `transport`/`unknown` |
| Order request answered with a SOAP fault | `fault`/`oc1` | unchanged (`fault`) |
| Collecting an OC1 order (`poll` `service "oc1"`): malformed reply (F9) | `fault` | `transport`/`unknown` |
| Collecting an OC1 order: no reply | `transport`/`oc1` | unchanged. A collect orders nothing; CAT notes it and collects a queued order again |
| Collecting: SOAP fault | `fault` | unchanged |
| Address search (EPD), order or poll, before any order: any transport error, malformed reply or SOAP fault | `transport`/`epd`, `fault`/`epd` | unchanged |

*CAT check, run with CAT's own code:* `_apply_reply`, `_look_for_reply` and `_block_reason` were AST-extracted from `staging` `a971f3ed` (read only; scratch script `cat_contract_check_f8f9.py`), with HMLR's poll faked to answer `not_found`.
- **Every uncertain case** (6 transport kinds, 4 malformed replies): the order becomes unknown. On Check for reply the stored result is returned, HMLR is **not** polled, the state stays unknown, and the Order button is held.
- **Never sent** (4 kinds): unknown on order. Then Check for reply polls HMLR, the poll answers not found, the order is marked failed and the button returns. That is correct, because nothing reached HMLR.
- **Genuine SOAP fault:** failed and the button returns, as before; HMLR refused the request.
- **Collecting a queued order:**
  - no reply: still pending, with a note; collected again next time;
  - malformed reply: still pending, with a note, button held.
- **Consequence (the approved trade-off):** after a malformed collect reply the stored result is `unknown`. CAT then stops collecting that queued order automatically, and a manager checks the HMLR portal.

*Tests:*
- `tests/test_batch3_gateway.py` gained 15 tests: `F8F9ClientTests` (5) and `F8F9OrderTests` (10). They drive the real client's `call` with its HTTP opener replaced by canned failures and replies, per service:
  - timeouts, resets, an empty HTTP 502;
  - HTML with 200 and 502, no SOAP Body, no `GatewayResponse`;
  - SOAP faults with 500 and 200;
  - connection refused, host not found, network unreachable, certificate rejected;
  - the EPD stage unchanged;
  - an EPD search or EPD poll that orders into a timeout or malformed reply, and is not ordered again;
  - collects.
- Run against the previous `service.py` (with the new client), every new "unknown" case fails (17 tests or subtests) and the unchanged cases pass.
- Three existing tests that recorded the old F8 behaviour were changed as approved:
  - `test_landregistry_bg_service.py::test_no_answer_to_the_ORDER_is_transport_at_oc1` → `…_is_an_unknown_outcome`, plus a new `test_an_ORDER_request_that_never_left_is_transport_at_oc1`;
  - in `test_batch3_gateway.py`, the transport test now checks both cases;
  - the stage-`oc1` guard test uses a never-sent error.

**F10 investigation and proposal (approved by the user 2026-12-24 with one correction; implemented: see "F10" below).**

*What can make CAT poll HMLR for an order that may have been placed.* CAT's Check for reply polls HMLR by `message_ids.oc1` and turns a not-found answer into failed + Order again whenever the stored result is not one it returns as stored. On this side that means `stored_result` answering `not_found`. It does so in three cases:

1. **Neither store was written.** `order()` writes the `in_progress` marker, sends the order, then writes the result. `_store_result` never raises, so when both writes fail the order is still sent and nothing is stored. Causes: the results directory not writable, the disk full, or the striped lock not acquired within 10 s. An unusable lock directory is refused earlier, at admission, with the busy reply.
2. **The stored file exists but cannot be read** (`stored_result` returns `not_found`, "Stored result unreadable"). Writes are atomic, so this needs disk corruption or a manual edit.
3. **The stored file was deleted** (retention). §C.14 row 3 already says "Never delete automatically"; Q12 is unresolved.

A crashed worker (container restart mid-order) leaves `in_progress`. That is already safe: CAT notes "still working", never polls, and never fails the order.

*Proposed fail-safe (no CAT change):*
- **F10-a, fail closed before ordering.** In `order()`, when a message id is given, write the `in_progress` marker with a checked write. If it cannot be stored, send nothing and return the existing busy reply (`code "unreachable"`, `stage ""`, the approved `MSG_UNUSABLE` text). That is exactly what the EPD check-and-mark does on a lock failure (11g).
  - CAT reads `unreachable` as "nothing bought" and offers the order again. That is correct: nothing was sent.
  - After this, every order that reaches HMLR has a stored marker, so case 1 can only leave `in_progress` (safe: CAT notes it and never polls).
  - It changes the `in_progress` line in `order()` that `OrderUnchangedTests` checks verbatim (Q14), so that test would change with the approval.
- **F10-b, a final store that fails after the order** keeps the marker (`in_progress`) and is logged at ERROR with the message id (today: a WARNING), so an operator can check the HMLR portal. No response change.
- **F10-c, an unreadable stored file.** `stored_result` returns `transport`/`unknown` with *"The stored result for this order could not be read. The order may have been placed and charged: check the HMLR portal before ordering again."* instead of `not_found`. CAT returns it as stored: a note, no HMLR poll. A missing file stays `not_found`: this server never saw the id. *(Superseded by the user's correction: a missing file is `unknown` too.)*
- **F10-d, retention.** Make "never delete stored Gateway results automatically" a binding rule for batch 4 (Q12): §C.14 row 3 already says so. Without it, case 3 recreates the risk.

Tests if approved: a marker write that fails sends nothing and returns the busy reply (a fake client records no OC1 call); a final store that fails leaves `in_progress` and logs ERROR; an unreadable file gives `unknown`; a missing file stays `not_found`; and the CAT functions on each.

**F10 (approved by the user 2026-12-24, with one correction; done on Windows the same day, in a fourth session).** The user approved F10-a … F10-d and corrected F10-c: a missing result file is also `transport`/`unknown`, unless the application can positively establish that the order was never submitted. The rule (the user's words): "the absence of an order record must never be treated as proof that an order was not purchased."

*`scrapers/landregistry_bg/service.py`:*
- **F10-a, no order without its marker.** `_store_result` now returns whether it stored. With a message id, `order()` stores `in_progress` first. If that fails, it sends nothing and returns the existing busy reply (`unreachable`, stage `""`, `MSG_UNUSABLE`). That covers a write that fails, a striped lock not acquired within 10 s, and an unusable lock directory. It then logs ERROR *"LR BG order {id} NOT sent: its in_progress marker could not be stored"*. Without a message id, nothing changes (nothing was ever stored). The line `OrderUnchangedTests` checks (Q14) is unchanged; the check wraps it.
- **F10-a, extended to the EPD check-and-mark (a deviation, within the rule).** Before an EPD poll that may go on to order, `_check_and_mark_epd` writes the same marker. Before, a failed write only warned and the poll carried on. It now raises `ResultLockUnavailable` (*"in_progress marker not stored ({type}); nothing sent"*), so `poll()` returns the same busy reply and sends nothing. A collect (`poll` `service "oc1"`) still stores its marker best-effort, because a collect never orders.
- **F10-b, a final result that cannot be stored.** Every final store goes through `_store_final`: in `order()`, the 3b-3 unexpected-error store, and the final and unexpected-error stores in `poll()`. When it fails, the `in_progress` marker stays and the ERROR log reads *"LR BG result for message id {id} (code {code}) was NOT stored; its in_progress marker stays. Check the HMLR portal for this order."* The response is unchanged: the caller still gets the result.
- **F10-c and the missing record, `stored_result`:**

| Stored record | Before | Now |
|---|---|---|
| Empty or malformed message id | `not_found` | unchanged. `order()` refuses such an id as `invalid` before any call, so no order can exist under it |
| Valid id, no file | `not_found` | `transport`/`unknown`, `MSG_NO_RECORD`: *"This server has no record of an order with this message id. That does not prove nothing was ordered: check the HMLR portal before ordering again."* |
| File that cannot be read: bad JSON, empty, undecodable, or JSON that is not an object | `not_found` (or the raw value) | `transport`/`unknown`, `MSG_STORED_UNREADABLE`: *"The stored result for this order could not be read. The order may have been placed and charged: check the HMLR portal before ordering again."* A WARNING names only the exception or value type |

- **An EPD poll with no readable record is refused (a consequence of the rule; a deviation).** The check-and-mark reads the record, and now gets `unknown`, which it already returns unchanged. So it sends nothing and writes nothing. In the real flow `order()` stores the queued search (`pending`/`epd`) before CAT can poll it, so this refuses only a poll whose record was lost. Tests that polled without a record now store that record first.
- **F10-d, retention.** Stored Gateway results are never deleted automatically. This is a permanent restriction (a comment at `RESULTS_DIR`; §C.14 row 3, Q12 and the batch 4 conditions). No deletion code exists or was added.
- **Logging.** The new logs name only the message id, the result code and exception or value type names. They never include credentials, SOAP, the customer reference, the title, the address or a path. The tests check this.
- **Not changed:** the manual `/poll` with `service "oc1"` still overwrites a stored `unknown` with HMLR's answer (the first F10 bullet above). CAT never calls it for an unknown order. Recorded only. **Operational restriction (the user, 2026-12-25):** never call `/poll` manually for an unknown order, because it can overwrite the stored result. Managers check its status directly in the HMLR portal.
- **Windows only:** a reader that opens a stored file while another process replaces it can get `PermissionError`. It now reads `unknown` (a note in CAT) instead of `not_found`. On Linux, a rename never shows a reader a partial file.

*`app/urls.py`:* the docstring of `/scrapers/landregistry/result` only. It now says that no readable record for a valid id is `transport`/`unknown` and never proves nothing was ordered, and that `not_found` is only for an empty or malformed id.

*CAT check, run with CAT's own code* (read only, `staging` `a971f3ed`, scratch script `cat_contract_check_f10.py`; HMLR's poll faked to answer `not_found`):
- **Marker not stored:** the busy reply is returned and no OC1 request is sent. CAT marks the order failed and offers Order again, which is correct because nothing was sent. If CAT never received that reply, Check for reply gets "no record": `unknown`, a note, no HMLR poll, Order button held.
- **Final result not stored** (an `ok` answer and an `unknown` answer), where CAT lost the answer: Check for reply gets `in_progress`: a note, no HMLR poll, state unknown, button held.
- **Unreadable record** (bad JSON, empty, a list), and **missing record**:
  - an order whose reply CAT lost: `unknown`, a note, no HMLR poll, button held;
  - a queued order or address search: stays pending with a note, nothing collected, button held.
- **This server's EPD poll with no or an unreadable record:** refused (`transport`/`unknown`), nothing sent.
- **Consequences (follow from the rule; for the user):**
  1. If CAT's own order request never reached this server (a stale `ordering` reads unknown), Check for reply now gets "no record" and the order stays held with a note. Before, HMLR's poll could mark it failed automatically. A manager now checks the HMLR portal.
  2. A queued order whose record is lost or unreadable is no longer collected automatically.

*Tests:*
- `tests/test_batch3_gateway.py` gained `F10RecordTests`: 16 tests and 12 subtests, offline. They cover:
  - the marker that cannot be stored: busy reply; with the real client, no HTTP request at all; nothing stored; an ERROR with the message id and no customer data or SOAP;
  - a lock held elsewhere, and an unusable lock directory: nothing sent;
  - an EPD poll whose marker cannot be written: nothing sent, the record unchanged;
  - a final result that cannot be stored (an `ok` answer, an `unknown` answer, an unexpected error, and a poll): the marker stays, with an ERROR;
  - unreadable records (bad JSON, empty, a list, `null`, binary), a missing record, a record deleted after an order, and malformed ids (still `not_found`);
  - an EPD poll with no record or an unreadable record: refused, nothing sent, the file left as found;
  - a collect with no record still collects;
  - CAT's code sets checked on each answer.
- Existing tests changed by F10:
  - `test_batch3_gateway.py`:
    - the lock-failure store test now expects nothing sent (F10-a);
    - the store spy returns the real result;
    - EPD-poll tests store the queued search first.
  - `test_landregistry_bg_service.py`:
    - the "never seen" case is split into a malformed id (`not_found`) and a valid id with no record (`unknown`), +1 test;
    - EPD polls store the queued search first.
  - `test_phase4_lr_bg_poll.py`:
    - concurrent and lock-scope tests store the queued search;
    - `SequentialEquivalenceTests` skips the "none" and "unreadable" EPD cases against the pre-11g reference;
    - a new test asserts their F10 answer, +1 test.
  - `test_phase4_file_safety.py`:
    - the failed-lock order test now expects the busy reply and no order;
    - the unusable-lock and concurrent-writer tests expect the new texts.
  - `test_phase2_routes.py`: the busy test expects `MSG_NO_RECORD`.
- Run against the pre-F10 `service.py`, 11 of the 16 new tests fail. The 5 that pass check behaviour F10 keeps (malformed ids, collects, orders without an id or after a lost record, the marker on an unexpected error).

**Acceptance (the user, 2026-12-25).** 3b-S, 3b-3, 3b-2, F8, F9 and F10 are accepted in full, including both F10 deviations and the two CAT side effects, on the full Windows suite of 1028 passed, 4 skipped and 666 subtests (216 s). Confirmed:
- EPD polls save their `in_progress` marker before sending an order;
- collect polls keep their existing marker-save behaviour;
- a missing or unreadable record is `transport`/`unknown`;
- Gateway results are never deleted automatically;
- CAT may hold an order whose request never reached the scraper server;
- a queued order with a missing record is not collected automatically.

The Gateway safety work is closed. Do not reopen it without new evidence or a regression. No commit, push or deploy is authorised. Linux verification is still outstanding.

**Done (groups 2–4).**

| ID | File(s) | What callers now get |
|---|---|---|
| 3b-1a | `scrapers/landregistry/scraper.py` | Step 6 (before the fee step, so nothing was ordered): when the search results do not appear and `_session_lost(page)` sees `pkmslogin` in the URL, a visible `input#username` or the `a[href='/pkmsdisplace']` prompt, the result is `error` *"Land Registry session ended before the search results (signed out, or signed in elsewhere). Nothing was ordered."* (`MSG_SESSION_LOST`), with an error screenshot `landregistry_session_lost`. No re-login. Everything else stays `"no_results"`. `_session_lost` never raises (unknown = not lost) |
| 3b-1b | same | After step 12, `_document_problems` adds (joined with ` | `, never in place of a download error already reported): register missing → `MSG_REGISTER_MISSING` *"The register was not available after the order was submitted. The order may have been charged: check the HMLR portal before ordering again."*; register downloaded but `parse_error`, or section A or B empty → `MSG_REGISTER_UNREADABLE` *"The register was downloaded but could not be read (sections A/B not found). The PDF is kept; the order was charged."*. Title plan (Q32-10): see the deviations below for the three texts. Documents, paths and parsed data are kept |
| 3b-1c | same | The outer `except` joins its text to an earlier error instead of replacing it |
| 3a-1 | `scrapers/child_maintenance/scraper.py` | `result_text` starts empty, so the existing guard gives its existing text *"Could not parse final result page"* when no result paragraph is read |
| 3a-2 | `scrapers/mouseprice_scraper.py` | `parse_success` False (and not `no_results`): `"error": "Mouseprice page could not be read: none of the sales figures were found (the page may be a bot check)"`. `no_results` and partial results unchanged (Q32-8, Q32-9) |
| 3a-3 | `scrapers/parkers/scraper.py` | No price read: `error "extraction_error"`, `message` *"Vehicle found but no valuation prices were read from the page"*; vehicle fields and screenshot kept; one price is enough (Q32-7) |
| 3a-4 | `scrapers/nationwide/parser.py` | Percentage missing or not a percentage: `error` *"Nationwide showed incomplete figures: no percentage change was read"*; all empty keeps *"No results found"*; the figures read are kept |
| 3a-5 | `scrapers/counciltax/parser.py`, `scrapers/counciltax/scraper.py` | `incomplete_rows_message`: `error` *"Council tax results incomplete: {n} of {m} rows have no band or annual amount"*; every row kept |
| 3a-6(i) | `scrapers/listentotaxman.py` | `_verify_required_rows`, after the Gross Pay check inside the retry loop: *"Payslip is missing the {rows} row(s); page structure may have changed."* (case-insensitive containment match; National Insurance not required with `no_ni`) |
| 3a-7a, c | `scrapers/lps/scraper.py` | No properties: *"No properties found for this search"*; detail errors: *"Details could not be read for {n} of {m} properties"*; every property and detail kept; screenshot still taken |
| 3a-7b | `scrapers/lps/scraper.py`, `scrapers/lps/models.py` | New key `truncated` (after `pages_scraped`): true when the search stopped at `max_pages` on a full page (10). Not an error. Consumer check: the frontend reads only `total_found`, `pages_scraped`, `properties`, `property_details` and `screenshot_url` (`frontend/src/App.jsx`), CAT stores the raw JSON and reads nothing from it; `API_DOCUMENTATION.md` (the user's uncommitted file) was not edited |
| 3c-2 | `scrapers/idu_api/mapping.py` (feature B) | When nothing was requested inline (a report type) and the report holds none of the known checks, the problem *"the report contains none of the checks"* is added, so the answer is `code "incomplete"`, `error` *"IDU API search {id} is incomplete, so it cannot be relied on as clear: the report contains none of the checks"*. Everything else in the report (id, verdict, score, provider annotations, alerts) is still mapped. Inline `no_match` is unchanged |

**Deviations from the packet (each within the approval; recorded so a reviewer can check):**
- **Title plan texts (Q32-10).** The approved text says *"the register is complete"*, which is only true when it is. It is used only then (`MSG_TITLE_PLAN_MISSING`). When the register is missing or unreadable, the plan text is *"The title plan was requested but was not offered after the order."* (`MSG_TITLE_PLAN_NOT_OFFERED`). When only a title plan was ordered, it is *"The title plan was not available after the order was submitted. The order may have been charged: check the HMLR portal before ordering again."* (`MSG_TITLE_PLAN_ONLY_MISSING`), which keeps the purchase status.
- **Nationwide pattern** is more tolerant than the packet's `-?\d+(\.\d+)?%`: `[-+\u2212]?\d+(?:\.\d+)?\s*%`, so "+5.2 %" and the Unicode minus sign are not read as missing.
- **Test fakes changed beyond the packet's list:**
  - the council tax success fake in `tests/test_phase4_browser_cleanup.py` now returns a complete row; it was `mock.sentinel.property`, which the packet expected to be unaffected;
  - the b3 LR portal harness (`tests/test_phase4_browser_cleanup_b3.py`) now orders no documents, which keeps its "offers no documents" intent;
  - the LPS cleanup fakes return one property;
  - `tests/fixtures/phase2_baseline.json` gained `"truncated": false` in the two LPS bodies, as the M1 matrix requires. No other key changed.
- **Child maintenance fakes:** an opt-in `child_maintenance_result()` patch in `tests/_fake_playwright.py`, used by the cleanup and file-safety tests.

**Tests.**
- New: `tests/test_batch3_response_correctness.py`, 49 tests and 26 subtests, offline. It covers every item above: the session-lost signals and a genuine no-results page, every `_document_problems` case, and the register-only, title-plan-only, unreadable-register, download-failure and joined-error jobs. It also covers the child maintenance paragraph and cookie cases, the Mouseprice paths, Parkers with and without prices, the Nationwide formats, council tax rows (parser and scraper), the taxman rows, the LPS empty, detail and truncated cases plus its key order, and the IDU API with no checks, alerts kept and inline `no_match` unchanged.
- Changed (fakes and the gap-recording tests that flip, as listed in the packet): `tests/test_batch1_lr_portal_documents.py`, `tests/test_phase2_routes.py`, `tests/test_phase4_browser_cleanup.py`, `tests/test_phase4_browser_cleanup_b3.py`, `tests/test_phase4_file_safety.py`, `tests/_fake_playwright.py`, `tests/fixtures/phase2_baseline.json`.
- Combined regression: **736 passed, 306 subtests, 0 failed** (159 s): `scrapers/eiir`, `scrapers/idu/tests`, `scrapers/rightmove/tests`, `scrapers/idu_api/tests`, `scrapers/propertydata/tests`, `scrapers/tests`, `tests/test_phase4_*.py`, `test_naming`, `test_stage1_secrets`, `test_phase2_routes` (incl. the M1 matrix), `test_phase3_idu`, `test_batch1_lr_portal_documents`, `test_batch2_phase5`, `test_landregistry_bg_service`, `test_atomic_write` and the new file.
- Full Windows suite (`venv/Scripts/python.exe -m pytest -q -p no:cacheprovider -rfEs scrapers tests` from `backend/`): **953 passed, 4 skipped (the same Linux-only tests), 592 subtests, 0 failed, 204 s**; the same single `datetime.utcnow()` warning. +50 tests on batch 2 (49 new, +1 in `test_phase2_routes.py`: one gap test replaced, one no-results test added), +26 subtests**.

- Second session (Business Gateway): Gateway regression (`test_batch3_gateway`, `test_landregistry_bg_service`, `test_phase4_lr_bg_poll`, `test_phase4_file_safety`, `test_naming`, `test_stage4_request_timing`, `test_phase2_routes`): **209 passed, 248 subtests**; combined regression (the list above plus `tests/test_batch3_gateway.py` and `tests/test_stage4_request_timing.py`): **814 passed, 361 subtests, 0 failed** (206 s); full Windows suite: **994 passed, 4 skipped, 601 subtests, 0 failed, 207 s**.

- Third session (F8, F9): Gateway regression (the same 7 files): **225 passed, 302 subtests**; combined regression (the same list as the second session): **830 passed, 415 subtests, 0 failed (158 s)**; full Windows suite: **1010 passed, 4 skipped, 655 subtests, 0 failed, 203 s**.

- Fourth session (F10): Gateway regression (the same 7 files): **243 passed, 313 subtests**; combined regression (the same list): **848 passed, 426 subtests, 0 failed (227 s)**; full Windows suite: **1028 passed, 4 skipped, 666 subtests, 0 failed, 216 s**, the same single warning.

**Checks.**
- The 88 files hashed before batch 3 (session scratchpad `pre_batch3`) are byte-identical apart from the intended 16: the 8 scraper files above that were already changed or untracked (`landregistry/scraper.py`, `child_maintenance/scraper.py`, `mouseprice_scraper.py`, `parkers/scraper.py`, `counciltax/scraper.py`, `listentotaxman.py`, `lps/scraper.py`, `idu_api/mapping.py`), the 7 test files listed above, and this guide. `landregistry_bg/service.py` is unchanged.
- `nationwide/parser.py`, `counciltax/parser.py` and `lps/models.py` were clean and are now modified. The only new path is `tests/test_batch3_response_correctness.py`.
- The CRLF files keep CRLF (CR count = line count), and the LF files stay LF.
- Feature A and C files are untouched; feature B only in `mapping.py`.
- CAT is unchanged: `staging` at `a971f3ed`, with the same single untracked file.
- No Docker or deployment file was changed. No commit, push or deploy. No live paid operation.
- Second session: of the 92 files hashed before it (session scratchpad `pre_batch3_gw`), only `scrapers/landregistry_bg/service.py` and this guide changed; the only new path is `tests/test_batch3_gateway.py`; LF kept; CAT unchanged (`a971f3ed`, same untracked file); no commit, push or deploy; no live order.
- Third session: of the 94 files hashed before it (session scratchpad `pre_f8f9`, incl. `client.py`), only `scrapers/landregistry_bg/client.py`, `scrapers/landregistry_bg/service.py`, `tests/test_batch3_gateway.py` and this guide changed; `client.py` and `tests/test_landregistry_bg_service.py` were clean and are now modified; no new path; LF kept; CAT unchanged (`a971f3ed`, same untracked file); no commit, push or deploy; no live order.
- Fourth session: of the 95 files hashed before it (session scratchpad `pre_f10`), only `scrapers/landregistry_bg/service.py`, `app/urls.py` (docstring), `tests/test_batch3_gateway.py`, `tests/test_landregistry_bg_service.py`, `tests/test_phase4_lr_bg_poll.py`, `tests/test_phase4_file_safety.py`, `tests/test_phase2_routes.py` and this guide changed; no new path; `git status` otherwise identical; CRLF kept in `app/urls.py` and `test_phase4_file_safety.py`, LF in the rest; CAT unchanged (`a971f3ed`, same untracked file); no commit, push or deploy; no live order.

**Not implemented (recorded):**
- 3b-S, 3b-3, 3b-2: held in the first session, implemented in the second (Group 1 implementation above).
- 3a-6(ii): deferred until production logs are available.
- 3c-1, 3c-1b: no change, by decision.
- F6 (council tax band letter `[:1]`) and F7 (the LR portal orders the first of several titles): recorded only. *(F7 fixed in batch LR-1, 2026-12-25, §C.15.11.)*

**Still open after batch 3:**
- operational restriction, not a code item: never call `/poll` manually for an unknown order (it can overwrite the stored result); managers check the HMLR portal;
- Q29 (deferred);
- Q23 (deferred);
- Q12 (batch 4, open);
- findings F2–F7;
- production measurement (batch 6).

*(Linux: done in batch V, §C.15.10.)*

#### C.15.10 Batch V: Linux verification record (2026-12-25; WSL2 on the laptop, approved by the user)

**Outcome: the Linux verification gate (M4 and batch V) passed on 2026-12-25.**
- On the final code, the full Linux suite gave **1030 passed, 2 skipped (both Windows-only), 666 subtests, 0 failed**.
- Windows and Linux collect the **same 1032 test IDs**, and on Linux there are 0 Linux-only skips.
- Every Linux-specific, Gateway, concurrency, load and shutdown check passed.
- Three test-only corrections were approved by the user and applied first (below). No production code changed. Nothing was committed, pushed or deployed.

*Environment.*
- **Windows:** 11 Pro 10.0.26300.10251, with WSL 2.6.3.0 (already installed), kernel `6.6.87.2-microsoft-standard-WSL2` and WSLg 1.0.71.
- **Ubuntu:** 24.04 LTS (noble), installed 2026-12-25 with `wsl --install -d Ubuntu-24.04 --no-launch`.
  - There was no administrator prompt and no restart. The distribution runs as WSL version 2, with systemd.
  - Linux sees 12 CPUs and 7.6 GiB RAM (WSL's default share of the laptop's 16 GB).
  - The user created the Linux account.
- **Python:** **3.12.3 on Linux** (Ubuntu's `3.12.3-1ubuntu0.19`) and **3.12.10 on Windows**; production uses `python:3.12-slim`. The minor version is the same. The patch difference is recorded, not hidden.
- **Ubuntu packages installed** (inside WSL only, as WSL's root; nothing on Windows):
  - `python3.12-venv`, which brought `python3-pip-whl` and `python3-setuptools-whl`. To match it, apt also updated 8 installed Python packages to their current security release.
  - `libnss3`, `libnspr4`, `libasound2t64` and `libasound2-data`: the only libraries Playwright 1.44 and `ldd` reported missing for Chromium.
  - Fonts were already present (89). `playwright install-deps` was not used.
- **venv:** `~/scraper-linux-verification/.venv`, with `backend/requirements.txt` plus pytest, constrained to the Windows venv's `pip freeze` minus `colorama` (Windows-only).
  - Every installed version equals Windows: pytest 9.2.0, uvicorn 0.54.0, fastapi 0.162.5, starlette 1.10.0, filelock 4.2.10 and playwright 1.44.0, among others.
  - `pip check`: no broken requirements. PyPI and the Playwright download worked without TLS problems.
- **Browser:** Playwright 1.44.0 with **Chromium build 1117** (`~/.cache/ms-playwright/chromium-1117`).
- **Project copy:** `~/scraper-linux-verification`, on the Linux filesystem (never `/mnt/c`).
  - It holds 161 files copied byte-for-byte from the Windows working tree (`master` `cef7eae` plus all uncommitted work), each verified by SHA-256.
  - Excluded: git-ignored files (`.env`, certificates, venv, downloads, output, screenshots, browser profiles), `backend/scratch/`, the root ad-hoc scripts and `.vscode/`.
  - Without a `.env`, the run had no credentials at all. Tests wrote only to temporary folders, and the soak app created its usual empty `backend/static` inside the copy.
- **Scratch harnesses:** the orphan check, the load test and the diagnosis scripts are in the session scratchpad, not in the repository.

*Linux-specific groups* (pytest from the copy's `backend/`, one call per group):

| Group | What | Result |
|---|---|---|
| G1 | `fcntl` locking: FileSlotPool (incl. the `flock` path), LocalSlotPool, stripes, atomic writes | 29 passed, 1 Windows-only skip (before fix 1: 1 failed) |
| G2 | Cross-process locking: two processes never exceed the global cap; a SIGKILLed holder releases its slot; fail-closed | 6 passed, 7 subtests |
| G3 | **Gateway, two separate processes:** two spawned processes poll the same address search and exactly one reaches HMLR's fake; LR BG stored-result file safety | 27 passed, 63 subtests |
| G4 | `/proc`: generation key (real `/proc`), configuration record, `tools/resource_sample.py` | 35 passed, 5 subtests |
| G5 | SIGTERM/SIGINT: real `uvicorn --workers 2` and single process on 127.0.0.1, stop hook, shutdown | 14 passed, 7 subtests (before fix 2: 1 failed) |
| G6 | **PR6 orphan check** (scratch): a child launches headless Chromium (Playwright 1.44, the project's `get_browser_args()`) on `about:blank`, then the child is SIGKILLed | 3 runs, each with Playwright's Node driver + 6 Chromium processes: **0 alive 5 s and 15 s later** |

*Regression groups on Linux:*
- **Gateway** (the same 7 files as on Windows): 243 passed, 313 subtests, equal to Windows (before fix 3: 3 failed).
- **Phase 2 routes** (incl. the M1 matrix): 39 passed, 107 subtests.
- **Phase 3** (`test_phase3_idu`, `test_phase3_files`, `test_login_guard`): 74 passed, 6 subtests.
- **Phase 4** (all `test_phase4_*`, incl. the real-Chromium cleanup tests): 177 passed, 124 subtests.
- **Stage 1 / Stage 3 process and timing tests:** 50 passed.

*Launch benchmark* (`tools/resource_sample.py launch-bench --cycles 20 --contexts 20`, offline on `about:blank`; **Measured (WSL2 laptop), 2026-12-25**, two runs; laptop figures, never production figures):

| | Wall s per cycle | CPU-s per cycle |
|---|---|---|
| Launch + page + close | 0.315 / 0.407 | 0.495 / 0.656 |
| Context + page + close (browser running) | 0.038 / 0.069 | 0.111 / 0.196 |

A launch costs about 3.3 to 4.5 times the CPU of a context.

*Effective Chromium command line* (16f step 1, facts only; the analysis stays in 16f, batch 6):
- The browser process receives three `--disable-features=` switches, in this order:
  - Playwright's own list (`ImprovedCookieControls,…,PaintHolding`);
  - the project's `IsolateOrigins,site-per-process,VizDisplayCompositor`;
  - the project's `site-per-process,TranslateUI`.
- It also gets `--no-sandbox` twice and the project's other flags.
- The GPU child process was handed `--disable-features=PaintHolding,TranslateUI,site-per-process`.
- **Tool limitation:** on real Linux the tool prints `disable_features_switches=0` and also lists the zygote and GPU processes. Chromium rewrites its `/proc/<pid>/cmdline` into one space-joined string, so the tool's per-argument checks miss. The printed command lines are correct. No change was made.

*Load and concurrency soak* (P7 step 2; scratch harness).
- **Setup:**
  - the real `main.app` (routes, pools, lifespan) under `uvicorn --workers 2` on 127.0.0.1;
  - every scraper and client replaced by the Phase 2 harness fakes, plus a fake IDU browser task;
  - a temporary lock directory and no stats task;
  - browser jobs take 3 s, EIIR 0.5 s and API jobs 0.05 s (1 s in S2b).
- **Result: 32 of 32 checks passed:**
  - **S2, browser burst:** 40 browser requests at once (incl. Parkers and LR portal).
    - Peak running per pool across both workers: browser 4/4, Parkers 1/1, LR portal 1/1.
    - Exactly 20 were admitted (4 running + 2 × 8 waiting) and 20 got the waiting-room-full busy reply. All 20 admitted ran and answered ok.
    - 30 API requests during the burst all answered ok, with p95 0.057 s against an idle baseline of 0.057 s.
  - **S2b, API burst:** 60 API requests at once.
    - Per-worker API peak 4/4; Gateway 6/8, IDU API 4/8, PropertyData 3/8.
    - Exactly 40 were admitted (2 × (4 + 16)) and 20 got waiting-room-full. All 40 admitted ran and answered ok.
  - **S3, the 2026-11-13 incident:** 4 IDU browser jobs queued at IDU's cap of 1. EIIR was admitted and answered in 0.51 s, before the IDU queue drained. IDU never ran 2 at once.
  - **S4, idle:** every pool's free count equalled its capacity.
  - **S5, SIGTERM to the master in the middle of a 24-request burst:**
    - 14 waiting requests got "Service restarting" 0.06 to 0.46 s after the signal; the 4 running jobs finished; the rest got waiting-room-full.
    - There was no 500 and no dropped connection.
    - The master exited with code 0 after 2.1 s, and no worker was left.
  - **S6, after exit:** every pool was fully free and no process was left.

*Full suites:*
- **Linux, first run:** 1027 passed, 2 skipped, 664 subtests, **5 failed** (3 tests + 2 subtests, all explained below), 128 s.
- **Linux, final** (after the three approved test fixes): **1030 passed, 2 skipped (Windows-only: `msvcrt` file position, Windows mandatory byte-range locks), 666 subtests, 0 failed, 129 s.** One warning: the existing `datetime.utcnow()` deprecation (`scrapers/listentotaxman.py`).
- **Windows re-run** after the fixes (batch V item 7): **1028 passed, 4 skipped (Linux-only), 666 subtests, 0 failed, 170 s**, with the same single warning.
- **Test IDs:** identical, 1032 on each. Every test ran and passed on at least one platform: Linux skips only the 2 Windows-only tests, Windows only the 4 Linux-only ones.

*Failures found, and the three test-only fixes* (proposed after diagnosis; approved by the user 2026-12-25; no production code changed; files edited in the Windows working tree, copied to the Linux copy, hashes verified):
1. **`tests/test_concurrency.py::StripeTests::test_recorded_fixed_index`.**
   - The Linux expected stripe for `/app/output/x.json` was recorded as 15. `zlib.crc32(b"/app/output/x.json")` is `0x2f6b03b0`, which mod 16 is **0**, and that is what `locks.stripe_index` returns.
   - The branch had never run before (Linux only). The test now expects 0 and asserts the CRC calculation itself on each platform.
2. **`tests/test_stop_signal_linux.py::StopSignalLinuxTest::test_double_sigint_still_force_exits_single_process`.**
   - After the second SIGINT the process did not exit within 20 s, while a 60 s request was still open.
   - **Diagnosis:**
     - A thread dump showed only the event loop, idle in uvicorn's "Waiting for connections to close".
     - The same scenario with **plain uvicorn and no project code** behaved the same, and the second SIGINT set uvicorn's `force_exit` in both cases. So the project's hook passes both SIGINTs through correctly.
     - uvicorn 0.54's `_wait_tasks_to_complete` still awaits `server.wait_closed()` after a forced exit. Since Python 3.12.1, asyncio's `Server.wait_closed()` waits for every open connection.
     - Timed check: with an 8 s request, the process exited at 8.1 s, not at the second SIGINT (2 s).
   - **The test now verifies:**
     - the first SIGINT is delivered (the waiter gets "stopping"; "Shutting down" and "Waiting for connections to close" are logged);
     - the second SIGINT is delivered and takes the force-exit path ("Waiting for application shutdown." is absent, while "Waiting for application startup." shows those lines are logged);
     - 1 s after the second SIGINT the process is still running and `/slow` (now 12 s) is still open. This is the limitation, with a message to update the test and this guide if it ever stops holding;
     - `/slow` completes (200, `{"slept": 12.0}`) and the process exits after its reply and within 5 s of it;
     - every wait is bounded.
   - **Checks of the fix:** a control run with one SIGINT does log "Waiting for application shutdown." (exit code 0), so the check discriminates. The test passed 3 more times out of 3 (about 13 s each). The SIGTERM test is unchanged and passes.
3. **`tests/test_batch3_gateway.py::F10RecordTests` (2 tests, 3 results).**
   - `assert_safe_log` forbade the temporary path in every captured line. But the older `_store_result` warning "Could not store the result for <id>: <exception>", unchanged by F10, includes the file path in its exception text.
   - On Windows that path appears with doubled backslashes, so the check could never match: there it passed without testing anything.
   - The helper now checks customer data and SOAP on every line, and "no `/` or `\`" on the F10 lines only ("NOT stored", "NOT sent", "nothing sent", "could not be read"), on both platforms.
   - Checked: a path in an F10 line (either style) and customer data in any line are both caught.
   - The F10 log lines themselves never contained a path, as recorded in §C.15.9.

*Known limitation (recorded as D27):*
- With uvicorn 0.54.0 on Python 3.12.1 or later (verified on 3.12.3), **a second SIGINT does not end the process at once while a request is still open**. Uvicorn skips the application shutdown, then waits for open connections, and the process ends when the last open request ends.
- This is uvicorn/Python behaviour, independent of the project's hook.
- **Production impact: none for normal stops.**
  - Docker and supervisord stop the server with SIGTERM, which works (G5, soak S5).
  - Both escalate to SIGKILL after their stop timeout.
  - Only a manual double Ctrl+C on a single uvicorn process is affected.

*Not covered by batch V (unchanged):*
- PR14/Q16, the server's library versions: not run. The hook is verified with uvicorn 0.54.0 only and fails safe on any other version.
- Q30, the host picture.
- Batch 6 measurements, and the 16f analysis.
- WSL2 is not the production image: it verifies kernel behaviour (`flock`, `/proc`, signals, process cleanup) with pinned libraries (R14).

*Checks:*
- Against the 95-file snapshot taken before batch V (session scratchpad `pre_linux`), only `backend/tests/test_concurrency.py`, `backend/tests/test_stop_signal_linux.py`, `backend/tests/test_batch3_gateway.py` and this guide changed.
- `git status` is otherwise identical; LF is kept.
- CAT is unchanged (`a971f3ed`, the same untracked file).
- No production code, Docker, deployment or retention change. No commit, push or deployment.
- No live external service, paid order, IDU login or PropertyData search. Nothing ran on the shared server.

**Still open after batch V:** Q29 (deferred); Q23 (deferred); Q12 (batch 4); findings F2–F7 *(F7 fixed in batch LR-1, §C.15.11)*; PR14/Q16 (optional, the user); Q30 (host picture); 16f analysis and batch 6 (after deployment). Commit, push and deployment remain the user's separate decisions (A1–A3).

#### C.15.11 Batch LR-1: F7 (LR portal, several titles) and the nginx query-string assessment (2026-12-25)

*The user's "Batch 1" of 2026-12-25. It is called LR-1 here so it is not confused with batch 1 (1a–1c) above.* Scope: (1) fix F7; (2) assess nginx's query-string logging (Q13 / D20) and propose a fix, without changing nginx. Excluded by the user: `OTP_EMAIL_PASS` and credential rotation, LR screenshots, retention, dependency pinning, F2, F6, Q23 and any other security change.

**1. F7: the LR portal ordered the first of several titles (fixed on Windows).**
- **Root cause.** In `LandRegistryScraper.scrape`, step 6 waited for any "Order Official Copies" link (`a[href*='OCS2205.do']`) and clicked `.first`. Nothing counted the links. The job then selected OC1 (step 8), the documents (step 9) and pressed the fee page's submit button (step 10), which places the paid order. A search that matched several titles therefore ordered whichever was listed first, without asking. Shown offline on the pre-edit code: with three title links, the job clicked the first, checked OC1, pressed submit once and saved both PDFs, with `error` None.
- **Who reaches this path.** Only this repository's frontend (`method=portal`, its default). CAT orders the register through the Business Gateway (`platform/land_registry.py` `order_register` sends `method=gateway`; local CAT `a971f3ed`, read only). CAT's only former portal caller, `run_land_registry_hpi`, was retired on 2026-11-13. The Business Gateway already refuses several titles (`multiple_titles` with `title_matches`), and it is unchanged.
- **Change** (`scrapers/landregistry/scraper.py` only; CRLF kept):
  - new `_count_title_results(page)`: one link gives 1 and its href is not read (the single-title path is the same calls as before); several links give the number of distinct hrefs (a title linked twice counts once); a link whose href cannot be read counts as a title of its own; an error is not caught;
  - step 6: if the count is above 1, the job stops before anything is ordered. It logs `Land Registry search matched N titles; nothing ordered` (no address, postcode, title number or link), closes the context, and returns the usual `LandRegistryResult` with only `error` set:
    - no title number given: `MSG_MULTIPLE_TITLES`, *"N titles match this search. Nothing was ordered. Run the search again with the title number of the correct property."*;
    - a title number was given and the portal still lists several: `MSG_MULTIPLE_TITLES_FOR_TITLE`, *"N titles match this search, although a title number was given. Nothing was ordered. Check the title in the HMLR portal before ordering."* The scraper does not try to choose among the rows: the results page's layout is not known offline, and a wrong choice would be a paid order of the wrong title.
  - Explicit resolution is the existing `title_number` input (the frontend's Land Registry form has the field). No new response key; the frontend already shows `result.error`.
  - An error while counting ends the job before the order, through the existing outer `except` (its text in `error`).
  - Unchanged: zero titles (`no_results`), the session-lost text (Q34(b)), the one-title order, steps 7–12, the document checks (batch 3), the screenshots, the response keys, the Business Gateway, CAT.
- **Residual risk (recorded).** The portal's results page was never seen offline. If it links **one** title with **two different** hrefs, the job now refuses an order it used to place. That fails safe (nothing bought) but would block that search; the user would see the "N titles" error. Only a live search can show the layout, and none was authorised.

**Tests** (`tests/test_batch_lr1_titles.py`, 12 tests, 15 subtests; it reuses the batch 1a scripted portal page; fake Playwright, stealth, user agent, S3 and downloads; no HMLR access):
- zero titles: `no_results`, nothing counted, nothing ordered;
- one title: ordered exactly as before, its href not read; also by title number;
- one title linked twice: counted once and ordered;
- two, three, and three links for two titles: the error, and no title click, no OC1, no fee submit, no download, no file, empty title fields, the same keys, everything closed;
- several titles with a title number: the second text;
- unreadable hrefs each count as a title;
- an error in `count()` or in reading an href: the error, nothing ordered;
- the log line names the count only;
- the new texts say "Nothing was ordered." and contain none of CAT's permanent-failure phrases;
- the helper on its own (7 cases), and the step 6 selector unchanged.
- **Against the pre-edit code** (loaded from the saved copy by a scratch plugin): 20 of the 27 checks fail; the several-title cases fail because the order is placed.
- **Runs (Windows, `backend/`, `-p no:cacheprovider`):**
  - new file: 12 passed, 15 subtests;
  - Land Registry and Gateway regression (the new file, batch 1a, b3 cleanup, Phase 2 routes, batch 3 response correctness, Stage 1 secrets, naming, batch 2, batch 3 Gateway, LR BG service, LR BG poll, file safety): **379 passed, 351 subtests, 0 failed**;
  - **full Windows suite: 1040 passed, 4 skipped (Linux-only), 681 subtests, 0 failed, 249 s.** The one warning is the existing `datetime.utcnow()`. The +12 tests and +15 subtests are this file's.
  - **Not run:** Linux (the change is pure Python with no platform-specific code; it runs with the next Linux suite); nothing live.

**2. nginx query-string logging (Q13 / D20): assessment only; nothing changed.**
- **Configuration.** The repository's `nginx.conf` is copied to `/etc/nginx/conf.d/default.conf` (`Dockerfile`) and has no `log_format` or `access_log`. So nginx uses the Debian package's default `access_log /var/log/nginx/access.log` in the `combined` format, whose `$request` is the full request line, **query string included**. *(Package default, not read on the server; the user can confirm with `docker exec scraper-tool-production nginx -T`.)* supervisord sends only nginx's stdout and stderr to the container log, so the access log is a file in the container's own filesystem. It is not on a volume and nothing rotates it: it grows until the container is recreated.
- **What reaches it.** CAT calls through nginx (`INTERNAL_API_BASE` default `http://…:3412`, Q15). Every route takes its inputs as query parameters (even `POST /scrapers/idu/start`), so the log holds:
  - IDU: forename, middle name, surname, date of birth, gender, address, email, phone numbers;
  - EIIR: names and date of birth;
  - taxman: salary, pension and other financial inputs;
  - Parkers: vehicle registration;
  - addresses and postcodes (Nationwide, Rightmove, PropertyData, LPS, council tax, Mouseprice, Land Registry), title numbers and message ids.
- **Credentials.** `/scrapers/landregistry`, `/scrapers/idu` and `/scrapers/idu/start` accept `username` and `password` (D6). Neither CAT (local `a971f3ed`) nor the frontend sends them; they use the server's `.env`. Any caller that does send them puts them in this log. Stage 1 strips query strings from **uvicorn's** access log only (once deployed); nginx is not covered.
- **Error log.** nginx's error log has a fixed format: on an upstream error (for example a 504 after `proxy_read_timeout 300s`) it writes `request: "GET /api/…?…"` with the query string. A log format cannot change that; only moving the inputs out of the URL (D6, which changes CAT) would.
- **Proposed minimal fix (needs approval; `nginx.conf` only).** Add, above the `server` block (the file is included in nginx's `http` context, where `log_format` is allowed):
  ```nginx
  log_format noquery '$remote_addr - [$time_local] "$request_method $uri $server_protocol" '
                     '$status $body_bytes_sent $request_time $upstream_response_time "$http_user_agent"';
  ```
  and inside `server { … }`: `access_log /var/log/nginx/access.log noquery;`.
  - It keeps the time, client address, method, path (`$uri`, without arguments), status, size and user agent. It adds the request and upstream times, which help troubleshooting more than the query string does.
  - It drops the query string, `$remote_user` (no authentication is used) and the referer.
  - The path itself still carries `/api/idu/result/{session_id}` and the LR PDF file names (title numbers).
  - Check: `nginx -t` in the built image before deploying; a repository test can assert that the format uses none of `$request `, `$request_uri`, `$args` or `$query_string`.
- **Effect on monitoring and troubleshooting.**
  - Nothing in this repository or the local CAT checkout reads the nginx access log; the Docker healthcheck uses `curl`.
  - Lost: the inputs of a request. The app's own timing line (Stage 4: method, route, status, duration, outcome) and the job lines already give the route and timing without inputs.
  - The line layout changes from `combined`. Any external tool on the server that parses `combined` lines would need its pattern updated (none is known to this repository).
- **Not part of this proposal:** log rotation or moving the log to stdout (a separate operational choice; Stage 14); historical nginx logs on the server (the user's separate security action); moving inputs out of query strings (D6).

**Checks:**
- Of the 95 files changed or untracked before this batch (hashes in the session scratchpad `pre_batch_lr1`), only `scrapers/landregistry/scraper.py` and this guide changed. The only new path is `tests/test_batch_lr1_titles.py`.
- `nginx.conf`, the `Dockerfile`, Compose, supervisord, the frontend, the Gateway and CAT (`a971f3ed`, the same untracked file) are unchanged.
- No commit, push, deployment or restart. No live search or order.

**3. nginx access log: change approved, applied and verified (2026-12-25).**
- **Approval (the user, 2026-12-25):** modify only `nginx.conf`; add the `noquery` format and use it for the access log; run `nginx -t` with the real file and include structure; check a running access log; no change to error logging, Docker or other infrastructure; no restart, image build, deployment, commit or push. Approval for the local change and its verification only.
- **Change** (`nginx.conf`, 13 lines added, CRLF kept; SHA-256 `f907ff2b…` → `feb5b6c3…`):
  - the proposed `log_format noquery` above `server`, with a comment saying why and that the error log is not covered;
  - `access_log /var/log/nginx/access.log noquery;` inside `server`.
  - Nothing else in the file changed.
- **Static check (Windows):** the format uses only `$remote_addr`, `$time_local`, `$request_method`, `$uri`, `$server_protocol`, `$status`, `$body_bytes_sent`, `$request_time`, `$upstream_response_time` and `$http_user_agent`. It uses none of `$request`, `$request_uri`, `$args`, `$query_string`, `$is_args`, `$arg_*` or `$http_referer`. There is one `access_log`, and no `error_log` directive.
- **Runtime check: nginx 1.24.0 (Ubuntu 1.24.0-2ubuntu7.23) in WSL2 Ubuntu 24.04, approved by the user.** Docker is not installed on the laptop, so the production image could not be built.
  - **Install:** apt, with a temporary `policy-rc.d` denying the service start (removed afterwards); the `nginx` unit then disabled and masked. No nginx process ran outside the test.
  - **`nginx -t`:** the repository file copied byte-identical to `/etc/nginx/conf.d/default.conf` and `sites-enabled/default` removed, as the `Dockerfile` does, with the package's own `/etc/nginx/nginx.conf` (it has `include /etc/nginx/conf.d/*.conf;` in `http`, and an `http`-level `access_log /var/log/nginx/access.log;` in the default format): **syntax ok, test successful.** `nginx -T` shows the `noquery` format and the server's `access_log`.
  - **Running instance:** a copy whose only difference is `listen 127.0.0.1:3412;` (diff checked), in front of a stub backend on 127.0.0.1:7887.
  - **Requests:** 9 requests carrying harmless sentinel values in their query strings and a Referer header that has its own query:
    - IDU with name, date of birth, postcode and email;
    - LR with `username` and `password`;
    - taxman salary;
    - `POST /idu/start`;
    - EIIR with an encoded space;
    - a static file;
    - two front-end page routes;
    - the health route.
  - **Results:**
    - **the access log has 9 lines, every one in the `noquery` layout; 0 query sentinels, 0 referer values, no `?`;**
    - the server-level `access_log` replaced the package's `http`-level default, so no default-format line was written;
    - the stub received every API and static query string unchanged, so the proxying is unaffected;
    - the front-end page routes are logged as `/index.html` (`$uri` after `try_files`); `/api/` and `/static/` requests log their own path.
  - **Error log (S2, unresolved):** with the stub stopped, one request gave 502. Its access line had no query string, but **the error log line held the full request line with the sentinel, the upstream URL with it, and the Referer with its query.**
  - **Clean-up:** nginx stopped (`nginx -s quit`); no nginx or stub process left; ports 3412 and 7887 free; the WSL `conf.d/default.conf` removed and `sites-enabled/default` restored; the unit masked and inactive. nginx stays installed in WSL only.
- **Limitation (recorded):** Ubuntu's nginx 1.24 is not the production build (the `python:3.12-slim` image installs Debian's nginx). The directives used are long-standing, but **`nginx -t` and one access-log check must still be run on the built production image before deployment.**
- **Not fixed (S2, §C.10):** query strings, and the referer, in nginx's **error log** on upstream errors. This change is a mitigation of the access log, not a complete fix. The complete fix is architectural (D6: no sensitive inputs in URLs; changes CAT) and needs separate approval.
- **Checks:**
  - `nginx.conf`'s hash was unchanged between the edit, the WSL run and this update; nothing else edited it or this guide meanwhile.
  - No Windows setting, Docker, Compose, supervisord, server or production change. No restart, image build, deployment, commit or push.
- **Before deployment (the user):**
  - in the built image, run `nginx -t`;
  - send one request with a query string and confirm its access-log line has none.

**Still open after LR-1:**
- S2: nginx's error log still records query strings and the referer on upstream errors (open security issue; fix needs D6, separate approval);
- the nginx change: production-image `nginx -t` and log check before deployment (the user);
- F2–F6 (recorded);
- Q23, Q29 (deferred);
- Q12 (batch 4);
- PR14 / Q16, Q30;
- batch 6;
- commit, push and deployment (A1–A3).

#### C.15.12 Release-readiness review and the LR-1 reconciliation (2026-12-25; the user's "Batch 2" and the reconciliation stage)

*Two sessions on 2026-12-25. Batch 2 ran beside batch LR-1 and did not touch its files. The reconciliation stage then reviewed both batches together, verified RR1, finished RR5 and ran both full suites.* Scope: release readiness. Excluded: CAT, Docker/Compose/supervisord, any further `nginx.conf` change, deployment, retention (Q12), dependency pinning (D8), Q23.

**1. Reconciliation of LR-1 and Batch 2 (no conflict).**
- **Files.** LR-1 changed `scrapers/landregistry/scraper.py`, `nginx.conf` and this guide, and added `tests/test_batch_lr1_titles.py`. Batch 2 and this stage changed `backend/main.py`, `backend/.env.example`, `README.md` and `API_DOCUMENTATION.md`, and added `tests/test_release_readiness.py`. No file was edited by both. Before this stage, every file had the same SHA-256 as at the end of Batch 2, so nothing was lost or overwritten. `git status` lists exactly these paths beyond the earlier uncommitted work.
- **F7 review** (code and tests read again):
  - Correct. The count runs after step 5's `domcontentloaded` and its 2 s wait, and before any title is clicked. Several titles stop the job before the fee page. The single-title path makes the same calls as before.
  - `tests/test_batch_lr1_titles.py` collects exactly its 12 tests. Its class inherits batch 1a's harness, but batch 1a's 19 tests live in other classes, so nothing is collected twice.
  - CAT is unaffected (it uses `method=gateway`). The new texts avoid CAT's permanent-failure phrases.
  - Residual, recorded: the count does not wait for further links after the first appears. A results page that streamed in its rows after `domcontentloaded` could be counted low. Unlikely for this server-rendered page, and the same as before F7 (it clicked the first). Optional hardening, not done: wait for the load state just before counting.
- **nginx review.** `nginx.conf` is unchanged since LR-1's verification (`feb5b6c3…`). See section 4 for this stage's checks. S2 stays open.
- **Batch 2 review.** The `LOG_LEVEL` change leaves valid upper-case names exactly as before. The `.env.example` edits are comments only.

**2. Completed and tested in Batch 2 and this stage (Windows; Linux in section 4).**
1. **`LOG_LEVEL` no longer stops the app** (`backend/main.py`, `_resolve_log_level`). Before, `getattr(logging, LOG_LEVEL)` accepted only exact upper-case names: `LOG_LEVEL=debug`, `info`, an empty value or a typo raised at import, and both workers failed to start (reproduced). Now a level name in any case is accepted; anything else gives INFO and one ERROR line (`LOG_LEVEL='…' is not a logging level; using INFO`), the Q24 rule.
2. **`backend/.env.example` matches the code** (comments only; every new entry commented out at its real default). It documents the 17 variables the code reads but the template omitted: the IDU login guard, OTP folders, the session-keeper settings, the LR BG certificate file names, Rightmove, `PROXY_FILE_PATH`, `CHROMIUM_FLAGS` and `DOCKER_CONTAINER`. The stale `IDU_SESSION_REFRESH_HOURS` entry, unread since commit `8831498`, now says it is ignored.
3. **`README.md` corrected:** the setup from `backend/`, the only safe pytest command, the production layout and the manual deploy. It says `deploy.sh` is not the current process.
4. **`API_DOCUMENTATION.md` corrected (RR5; done in this stage after LR-1 finished):**
   - The status rule now matches `scraper_response`: HTTP 200 for every scraper result, with `error`. It was wrong before (it said "error → HTTP 500", which was never true; HEAD has the same `scraper_response`). It also lists 422, 404 and 500, the busy texts and their `code`s, and the frontend paragraph that rested on the 500 rule.
   - Child maintenance takes a JSON body. Query strings reach the nginx error log (S2), so callers must not send credentials in them.
   - Land Registry:
     - `username`/`password` are optional (from `.env`);
     - `order_title_plan` defaults differ per method;
     - `message_id` added;
     - the gateway's `code`/`stage` values, with the `transport`/`unknown` warning;
     - neither method picks one of several titles (F7 texts, `multiple_titles`);
     - the portal's non-success texts;
     - `/poll` defaults and its warning;
     - **`/scrapers/landregistry/result`** documented.
   - New sections: **EIIR** (verdicts, `truncated`), **Mouseprice** and **child maintenance**.
   - No route or response changed.
5. **Tests: `backend/tests/test_release_readiness.py`** (15 tests, 21 subtests):
   - `LOG_LEVEL`, including a real `import main` in a child process;
   - `.env.example` drift in both directions, and no value on any credential entry;
   - the Stage 1 `.gitignore`/`.dockerignore` secret rules;
   - every `/scrapers/` route in `app/urls.py` mentioned in `API_DOCUMENTATION.md`, and the real status rule stated;
   - **the approved `nginx.conf` access-log format**: `noquery` uses `$uri` and none of `$request`, `$request_uri`, `$args`, `$query_string`, `$is_args`, `$arg_*` or `$http_referer`, and every `access_log` uses it. That is LR-1's proposed repository check. It does not cover the error log (S2).
   - The root-file tests skip only in a copy without those files.
   - **They discriminate.** Against the pre-edit `main.py`, collection fails. Against the pre-edit `.env.example`, both drift tests fail. Against the pre-edit `API_DOCUMENTATION.md` and HEAD's `nginx.conf`, all four documentation and nginx tests fail.

**3. RR1, Docker base image: verified for a fresh pull. Not a build blocker; do not pin bookworm.**
- *Method:* no Docker on the laptop, and no server access (Claude runs nothing on the server). Instead:
  - Docker Hub's registry API (anonymous, read-only);
  - Debian's package indexes for trixie (13.8) and bookworm (12.15), main, amd64;
  - an `apt-get -s` simulation in WSL2: apt 2.8.3, a throwaway directory with an empty dpkg status, nothing installed;
  - the Playwright 1.44 driver code in the venv.
- **Tag resolution (2026-12-25):**
  - `python:3.12-slim`: index `sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76`, **the same digest as `python:3.12-slim-trixie`**.
  - Its linux/amd64 manifest is `sha256:c0f2c86bffc717a7b42cb53ff6022ff5f51f25f355ef496fca4b06b316e78fcd`, config `sha256:723f5e66…`, created 2026-12-19, built by `debian.sh … 'trixie'`, `PYTHON_VERSION=3.12.16`.
  - `python:3.12-slim-bookworm` (for comparison): index `sha256:632b142d…`, amd64 manifest `sha256:139b4d7d…`.
- **Packages:** the Dockerfile's two `apt-get install` commands name 23 packages.
  - On trixie, 17 exist as named. Six are pre-t64 names that trixie provides as **virtual packages with exactly one provider**: `libglib2.0-0`, `libatk1.0-0`, `libatk-bridge2.0-0`, `libcups2`, `libatspi2.0-0` and `libasound2` (→ their `t64` packages).
  - `apt-get` installs the single provider. The simulation of both commands exits 0 on trixie and on bookworm, installing `libasound2t64`, `libglib2.0-0t64`, `libcups2t64` and so on (211 packages each).
  - **Batch 2's claim that `libasound2` "fails with no installation candidate" was wrong for Debian.** That is Ubuntu 24.04's behaviour, where `libasound2` has several providers. Corrected here.
- **Chromium:**
  - Playwright 1.44 does not know Debian 13. It falls back to `ubuntu20.04-x64` ("not officially supported", a warning), which downloads the same `chromium-linux.zip` as Debian 12.
  - On trixie, all 21 libraries Playwright lists for Chromium on Debian 12 are in the simulated install set; `libgbm1` comes via `libgl1-mesa-dri`.
  - **On bookworm, the same Dockerfile installs no `libgbm1`.** Chromium needs it.
  - The Dockerfile's manual list arrived in commit `9a702ac` (2026-06-18, "Replace playwright install-deps with manual dependency installation"), when the tag already meant trixie. Inference: the list was written for trixie.
- **Conclusion:**
  - A fresh pull today builds the apt steps and has Chromium's libraries.
  - **Pinning `python:3.12-slim-bookworm` is not the safe minimal fix:** it would drop `libgbm1`, so Chromium could not launch, and it would downgrade nginx (1.26 → 1.22) and glibc (2.41 → 2.36).
  - If a pin is wanted (with D8), pin what is already proven: `python:3.12-slim-trixie`, or a digest. That is a Dockerfile change and needs approval.
- **Not verified (needs the operator):** what the server runs and has cached.
  - Read-only commands: `docker exec scraper-tool-production cat /etc/os-release`; `docker image inspect scraper-tool-production --format '{{.Id}} {{.Created}}'`; `docker image inspect python:3.12-slim --format '{{json .RepoDigests}} {{.Created}}'`.
  - Avoid `docker run python:3.12-slim …` for the check: it pulls the image when it is missing, which changes the server's image cache.
  - Not checked: Playwright's actual Chromium launch on trixie; a real image build. Both need Docker (on the server, or Docker installed on the laptop with approval).

**4. Test results on the reconciled tree.**
- Windows (Python 3.12.10, pytest 9.2.0, `backend/`, `-p no:cacheprovider`):
  - new file 15 passed, 21 subtests;
  - F7 targeted (in the group run);
  - grouped Land Registry/Gateway/F7/`main.py` regression (16 files: LR-1's list plus Stage 4 timing, stop-signal, concurrency and the new file): **541 passed, 4 skipped (Linux-only), 658 subtests, 0 failed**;
  - **full suite: 1055 passed, 4 skipped (Linux-only), 702 subtests, 0 failed, 232 s**, with the one existing `utcnow()` warning (1028 before 2026-12-25, plus 12 from F7 and 15 from this file).
- nginx:
  - the repository tests above pass;
  - `nginx -t` in WSL2 (nginx 1.24.0 Ubuntu; unit masked and inactive): the repository file byte-identical (`feb5b6c3…`), included in `http` through a throwaway main config in `/tmp` with an `http`-level default `access_log`, as Debian's package has. **Syntax ok, test successful.** `nginx -T` shows the server-level `access_log … noquery` and one `log_format`. No server was started and `/etc/nginx` was not touched.
  - LR-1's runtime check (9 requests, 0 query strings in the access log, S2 shown in the error log) was not repeated: same file.
  - The production image's nginx is trixie's 1.26.3: the `nginx -t` there remains the operator's pre-deploy step.
- **Linux (WSL2 Ubuntu 24.04, Python 3.12.3, the batch V venv):**
  - the copy `~/scraper-linux-verification` was synced by manifest: 163 files (batch V's 161 plus the two new test files), 9 updated, every hash verified equal to Windows afterwards;
  - batch V's own result files in the copy were left untouched;
  - **full suite: 1057 passed, 2 skipped (Windows-only: `msvcrt` file position, Windows mandatory byte-range locks), 702 subtests, 0 failed, 150 s**, with the same single warning. Windows and Linux cover the same 1059 tests (1055 + 4 = 1057 + 2), with 0 Linux-only skips on Linux. The root-file tests (`nginx.conf`, `API_DOCUMENTATION.md`, ignore files) ran on Linux too.

**5. Findings RR3–RR10: decisions needed (nothing implemented).**

*(Update, 2026-12-25: RR3 without `*proxies.txt`, RR4, RR6 and RR7 were approved and implemented in Batch 3, §C.15.13. The rows below are kept as found.)*

| ID | Severity | Finding | Recommendation |
|---|---|---|---|
| RR3 | Medium | `.dockerignore` misses `backend/static/`, `.env.*` variants (e.g. `.env.deploy`, which `deploy.sh` also looks for in `backend/` and which holds the SSH/sudo password), `*proxies.txt`, `frontend/node_modules/` and `frontend/dist/`. Only images built where those files exist are affected (the laptop; the server's checkout has none of them unless placed by hand) | **Safe to add** (approval needed; nothing tracked under them; the Dockerfile and `main.py` create `static/` dirs; the image runs its own `npm install`/`build`): `backend/static/`, `**/.env.*` then `!backend/.env.example`, `frontend/node_modules/`, `frontend/dist/`. **Not safe yet:** `**/*proxies.txt`. The proxy list is read from `backend/` in the image, and a missing file silently switches Parkers, Mouseprice and Rightmove to direct connections. First the operator checks `docker exec scraper-tool-production sh -c 'ls -l /app/*proxies*.txt'` (names and sizes only). If it is there, it needs a runtime mount before it is excluded (a Compose change) |
| RR4 | Medium (privacy) | Personal data in application logs (INFO unless stated); details below | Adopt the logging policy below; changes need approval, one scraper at a time |
| RR6 | Low–Medium | Feature A reads five IDU settings with `int()` at import; an invalid value breaks the IDU browser modules on every import (verified) | Q24-style validation (feature A edit; needs approval) |
| RR7 | Low–Medium | `deploy.sh`: clones into `~/production-scraper`, deletes the source after building (so Compose's `env_file: ./backend/.env` and `../lr-bg-certs` do not resolve), copies the sudo password to the server's `/tmp`, turns off SSH host-key checking | Remove or mark obsolete (needs approval). The README already says it is not the current process |
| RR8 | Low | Root `test_api.py`, `test_pension_type.py` (opens a visible browser on listentotaxman.com at import) are collected by `pytest` from the root | With Q23 (deferred); the README now warns |
| RR9 | Low | `openpyxl` imported only by the CLI export `IDUScraper.save_results_xlsx` (failure caught and logged); not in `requirements.txt` | Leave as is unless the export is wanted (new dependency) |
| RR10 | Low | `.gitignore` starts with four UTF-8 BOMs, so line 1 (`__pycache__/`) does not match; other rules still ignore `__pycache__` (checked with `git check-ignore`) | Cosmetic; fix with the next `.gitignore` edit |

*RR4 detail: personal data logged today.* The line numbers refer to the working tree.
- **Child maintenance:** parent and child names (`child_maintenance/scraper.py:479`, `:508`, `:548`); every label on the page (`:465`).
- **EIIR:** the searched name and date of birth (`eiir/scraper.py:104`); the name again (`:139`, WARNING).
- **Taxman:** salary and rental figures (`app/urls.py:69`); rental figures (`listentotaxman.py:494`).
- **Parkers:** the registration (`parkers/scraper.py:106`, `:236`).
- **Postcodes:** council tax (`counciltax/scraper.py:59`, `:162`; F5); Mouseprice (`mouseprice_scraper.py:627`, `:641` WARNING, and the postcode inside the `:678` ERROR line); Rightmove (`rightmove/scraper.py:476`).
- **Addresses:** PropertyData (`propertydata/lookup.py:92`, `:96`; F5); IDU (`idu/scraper.py:394`, `idu/address_match.py:271` WARNING).
- **IDU names:** `idu/scraper.py:922` (CLI batch path only).
- **Page HTML:** the IDU MFA/SSO path logs `page.content()[:2000]` at WARNING (`idu/scraper.py:296`, `session_keeper.py:240`, `:286`; F5).
- **Not personal, kept:** the LR portal logs step names and page URLs; the sweep found no search input in its log calls. LR BG logs `message_id`, which is needed to reconcile paid orders. OTP codes are logged as a length only. Credentials are not logged (Stage 1 sentinels).
- **Outside the app:** nginx's error log (S2, open) and historical logs (§C.2 user actions).

*Proposed logging policy (for approval).*
1. Never log credentials, OTP codes, tokens, raw query strings, request bodies or page HTML, at any level, DEBUG included.
2. Never log personal or personal-financial data at INFO, WARNING or ERROR: names, dates of birth, addresses, postcodes, registrations, salaries and other figures, emails and phone numbers.
3. Log what is needed to operate: the route, the scraper, the step, counts, the outcome and `code`, durations and the job line (Stage 4).
4. To follow one request across lines, use a random per-request id. Never use a hash of the inputs: a hash of a postcode or salary can be reversed (§C.8).
5. Exception text that may quote inputs goes through the Stage 1 redaction, which this policy extends to personal fields.
6. Operational identifiers that callers need (the LR BG `message_id`, the `/idu/start` session id) are allowed.
7. Every change ships with a sentinel test (personal values absent from captured logs), like Stage 1.

**6. Release blockers and pre-deploy steps (the user's).**
- **Blockers: none found in the code.** Both full suites are green on the reconciled tree. Deployment remains the user's decision (A3).
- **Before any deploy (operator, read-only on the server):**
  - RR1: the OS of the running container and image (commands in section 3);
  - with the built image: `nginx -t`, and one request with a query string whose access-log line has none (LR-1);
  - PR14/Q16: the server's uvicorn, fastapi and starlette versions.
- **Security, open:**
  - S2: nginx's error log, which needs D6;
  - RR4 and F5: application logs;
  - rotate `OTP_EMAIL_PASS` and review the old logs;
  - prune old images and the build cache that contain `.env`;
  - historical container, supervisord and nginx logs (§C.2 user actions).
- **Unchanged:** Q12 (retention; nothing deleted), Q23 and Q29 (deferred), D8 (pinning, deferred), F2–F6, Q30, batch 6.

**7. Checks.**
- CAT was not opened for writing.
- No commit, push, deploy, restart, image build or pull, Docker cache operation, or server command. No live or paid external call. The only network reads were Docker Hub's public registry and Debian's public archive.
- The WSL changes:
  - the synced verification copy;
  - two throwaway directories in `/tmp` and `~`, both removed.
- `/etc/nginx` and the nginx unit were not changed.

#### C.15.13 Batch 3 (the user's "Batch 3", 2026-12-25): security, logging privacy and configuration reliability (RR3, RR4, RR6, RR7)

Approved by the user on 2026-12-25: implement RR3, RR4, RR6 and RR7 from §C.15.12 section 5. Done on Windows and verified on Linux (WSL2). **Not committed, pushed or deployed.** Not in scope and not touched: CAT, `nginx.conf` (S2/D6), Dockerfile and Compose, proxy handling, dependencies and pinning, credential rotation, historical logs and artifacts, retention (Q12), Q23.

**1. RR3: `.dockerignore`.**
- Added `**/.env.*` followed by `!backend/.env.example` (the last matching line wins, so the template stays in), `backend/static/`, `frontend/node_modules/` and `frontend/dist/`.
- Deliberately **not** excluded: `*proxies.txt`. The image reads the proxy list from `backend/`, and excluding it needs the operator check and a runtime mount first (§C.15.12 section 5).
- Runtime effect: none on the running app.
  - Nothing under these paths is tracked or read at start-up. The Dockerfile `mkdir`s `static/screenshots`, `main.py` creates `static/screenshots` and `static/pdfs`, and Compose mounts a volume on `/app/static/screenshots`.
  - The frontend stage runs its own `npm install` and `npm run build`. Before this change, `COPY frontend/ ./` copied a local (Windows) `node_modules` over the one just installed.
- Build context of the copied sources, measured on the laptop tree with Docker's own matching rules: **6,314 files / 76.2 MB before, 166 files / 2.6 MB after**. The difference is 6,140 `frontend/node_modules` files, 5 `backend/static` files and 3 `frontend/dist` files. No `.env` variant exists in this tree today: the `.env` rule is preventive (`.env.deploy` with the SSH and sudo password, `.env.local`, ...).
- Verified without Docker. There is no Docker engine on the laptop or in WSL, and none was installed or run. Instead, a line-by-line port of moby/patternmatcher (the matcher `docker build` uses for `.dockerignore`) is checked against Docker's documented cases, named paths and the real working tree.

**2. RR4: logging privacy.** The policy of §C.15.12 section 5 is adopted. It is implemented in two layers.
- **Source fixes** (the confirmed inventory; INFO/WARNING/ERROR lines no longer hold customer inputs or page text):
  - child maintenance: names, every page label, headings and the whole query;
  - council tax: the postcode;
  - EIIR: name and date of birth. Results-page and detail-page URLs are now logged as host only, because the next-page URL is `/eiir/search-results/<name>/<page>/`;
  - IDU (feature A): the address link text, a download's file name, the PDF controls' text and links, the CLI batch names, and the MFA page HTML in the scraper and the keeper (now its length only);
  - Taxman: salary and rental figures in `app/urls.py` and `listentotaxman.py` (now "given" flags), and a filled field's value;
  - Mouseprice: the postcode, its URLs (host only), the HTML and screenshot paths (whose names hold the postcode) and the `err_msg` ERROR line. The returned `error` is unchanged;
  - Nationwide: the property value;
  - Parkers: the plate, the valuation URL, and the plate if the site quotes it back;
  - PropertyData: the address, postcode and UPRN;
  - Rightmove (feature C): the postcode, the matched address and URL, and the debug path;
  - `service.py`: the Rightmove address-lookup ERROR, which quoted the postcode (it now logs the exception type; the response is unchanged).
- **Request context** (`app/core/log_privacy.py`, new):
  - **Request ID.** The request-timing middleware gives every timed request a random ID (`secrets.token_hex(6)`, 12 hex characters, never derived from the request).
  - **Line format.** The app's handler format (`main.py`) appends ` request_id=<id>` to every line logged while that request is served. That covers the Stage 4 request line, the job line (`app.job_timing`), the service lines and every line from the job's thread: `concurrency` submits each job, and its done-callback, in a copy of the request's context.
  - **No change to existing lines.** Lines outside a request (start-up, the IDU keeper) are unchanged, with no suffix. The suffix is a trailing `key=value` token, so `tools/job_stats.py` and the Stage 4 regexes read both lines unchanged.
  - **Masking.** The request's query-string values, and for child maintenance its JSON body, are masked as `***` in the message, exception text and stack text of every line logged for that request. That includes Uvicorn's own error log, which gets the same filter.
  - **What is matched.** Any case, any separator (space, `+`, `%20`, comma, dash, none), dates day-first or year-first, numbers with thousands separators or decimals, and each word of a several-word value. IDU's `dd`/`mm`/`yyyy` are masked as a whole date as well.
  - **Not masked.** The parameters in `NON_PERSONAL_PARAMS` (fixed choices, flags, years, `message_id`, `session_id`). A parameter added later is masked until someone decides otherwise. The request and job lines (`app.request_timing`, `app.job_timing`) are also never masked: they hold only code-defined tokens and numbers, and masking a number in them would break `job_stats`.
  - **Failure handling.** The filter never drops a line and never raises.
- **Not changed:**
  - DEBUG lines (policy point 2 covers INFO and above; `LOG_LEVEL=DEBUG` is not for production, and within a request they are masked anyway);
  - the LR portal, which logs step names and URLs; Batch 1's file was not touched;
  - LR BG's `message_id` and its file names, which hold the title number;
  - the names of files already saved (Mouseprice and Rightmove debug files are named after the postcode; renaming them is an artifact change, not done);
  - nginx's error log (S2).

**3. RR6: the five IDU settings** (feature A).
- **Mechanism.** They are now read by `scrapers/common/env_settings.py` (new, one place).
  - Whole numbers only; spaces around the value and a leading `+` are allowed.
  - Unset or empty gives the default silently.
  - Anything else gives the default and **one** ERROR: `Configuration error: <NAME> is invalid (<not a whole number | below the minimum | above the maximum>; valid range a..b <unit>); using the default N <unit>`. The rejected value is never logged.
  - Nothing raises, so the IDU modules always import. Before, `90s` stopped `scrapers.idu` importing and every IDU browser route failed, while `0` or a negative was accepted and switched the guard off.

| Variable | Unit | Default | Valid range | Why the bounds |
|---|---|---|---|---|
| `IDU_OTP_MIN_INTERVAL_SECONDS` | seconds | 90 | 30–3600 | below 30 a send can fall inside the page's own cooldown (account lock risk) |
| `IDU_LOGIN_LOCK_TIMEOUT_SECONDS` | seconds | 180 | 30–3600 | how long a login waits for another to finish |
| `IDU_LOGIN_FAILURE_COOLDOWN_SECONDS` | seconds | 900 | 60–86400 | `0` (no cooldown) is refused |
| `IDU_PING_INTERVAL_MINUTES` | minutes | 25 | 1–120 | keeper (its start is disabled) |
| `IDU_SESSION_WINDOW_HOURS` | hours | 2 | 1–24 | keeper |

- **Existing configurations.** A valid value set today keeps working. A value outside the new range (e.g. an OTP interval of 10) now gives the default plus an ERROR. That is the safer direction, but check the server's `.env` for these five names (names only) before deploying.
- **`.env.example`.** Now documents the ranges and the rule.

**4. RR7: `deploy.sh` retired.**
- **The guard.** The file is kept. Its first commands are an `echo` to stderr and `exit 1`, under a header "OBSOLETE AND UNSAFE -- DO NOT RUN, COPY OR RESTORE" that lists why it was unsafe:
  - it deleted `~/production-scraper` and rebuilt in a layout the server no longer uses;
  - it copied the sudo password to the server's `/tmp`;
  - it turned off host-key checking;
  - it added the SSH user to the docker group and pruned images.
- **Neutralised instructions.** The old "Usage" line is now "Former usage (do not run)", and everything below the exit is a record only. Each guard line ends in a comment, so a Windows CRLF checkout still stops there.
- **README.** "Production" states the manual deployment (`git pull`, then `sudo docker compose up -d --build`, by the maintainer; commit, push and deploy are separate approvals) and that `deploy.sh` is obsolete and unsafe.
- **Never run.** The script was not run, not even with the guard (checked by reading the file only). No replacement automation.

**5. Files.**
- New:
  - `backend/app/core/log_privacy.py`;
  - `backend/scrapers/common/env_settings.py`;
  - `backend/tests/test_batch3_security_config.py`.
- Changed:
  - `.dockerignore`, `deploy.sh`, `README.md`;
  - `backend/.env.example`, `backend/main.py`;
  - `backend/app/core/request_timing.py`, `backend/app/core/concurrency.py`;
  - `backend/app/urls.py`, `backend/app/scrapers/service.py`;
  - the scrapers listed in section 2;
  - `scrapers/idu/otp_guard.py`;
  - `backend/tests/test_release_readiness.py` (its `.env.example` scan also recognises `IntSetting("NAME", ...)`).
- Feature A/C files (approved for these lines only): the diff against the pre-batch copies removes 21 lines, every one a log call or one of the five setting reads.

**6. Tests.** `tests/test_batch3_security_config.py`: 41 tests, 207 subtests, offline.
- RR3: the matcher against Docker's semantics, the required exclusions and inclusions (the proxy list included), the exception's order, and the real tree.
- RR4:
  - the matching rules;
  - INFO, WARNING and ERROR lines with several fields;
  - exception, traceback and stack text;
  - nothing changed outside a request;
  - the request and job lines unmasked, with the ID, and still read by `job_stats`;
  - request IDs: format, 2,000 unique, random rather than derived, one per concurrent request;
  - end to end through `main.app` with the Phase 2 fakes: a sentinel logger in the job thread at every level and through an exception; the IDs on the timing, job and job-thread lines equal per request and differ between requests; the LR portal's ERROR-with-traceback path; the Taxman route; the child-maintenance JSON body;
  - the source inventory lines are gone.
  - Discrimination: with the context copy in `concurrency` disabled, the end-to-end test fails.
- RR6:
  - the declared rules;
  - unset and empty give the default;
  - valid values, including the range edges, are kept;
  - nine invalid forms each give the default and exactly one ERROR without the value;
  - in a child process, all five invalid at once: the IDU modules, `scrapers.idu.scraper` and `app.urls` import, with the defaults and five errors. A valid configuration is preserved.
- RR7: the header, the guard as the first two commands, the old usage neutralised, and the README.
- Results:
  - New file: 41 passed, 207 subtests.
  - Full Windows: 1096 passed, 4 skipped (Linux-only), 909 subtests, 0 failed, 232.8 s (the previous 1055 plus the 41 new tests; 702 + 207 subtests).
  - Full Linux (WSL2 Ubuntu 24.04, Python 3.12.3, the verification copy synced by manifest: 166 files, 24 changed and 3 new): 1098 passed, 2 skipped (Windows-only), 909 subtests, 0 failed, 141.2 s; the same 1100 tests as Windows.

**7. Remaining risks and open items.**
- RR4 is defence in depth, not a guarantee:
  - a value shorter than three characters is not masked;
  - a value reformatted beyond the rules above can slip through;
  - work started outside a request (the IDU keeper, which is disabled) has no request context;
  - DEBUG lines from the scrapers still hold inputs outside a request.
- Not changed (out of scope or separate decisions):
  - evidence and debug file names that hold postcodes or title numbers;
  - `concurrency`'s own configuration errors, which show a rejected value truncated to 40 characters (numeric settings, Stage 5);
  - nginx's error log (S2/D6);
  - historical logs, and images built before RR3 (they still contain what was in the context);
  - `OTP_EMAIL_PASS` rotation.
- The request ID is in the logs only. It is not returned to callers: no response header changed.
- Before deploying: the server's `.env` values for the five IDU names, checked as names and ranges only (RR6). The proxy-file check and its mount stay with RR3's deferred part.

**8. Checks.** Not touched:
- CAT;
- `nginx.conf` (hash unchanged);
- the Dockerfile, Compose, supervisord;
- Batch 1's `landregistry/scraper.py` and its test.

No commit, push, deploy, restart, image build, Docker operation, server command or live/paid call. `deploy.sh` was not executed.

---

#### C.15.14 Batch 4 (the user's "Batch 4"): production readiness and performance; Q17 and Q29 (2026-12-25)

*Not the guide's batch 4 (Q12 retention), which stays open and untouched.* Done in a **separate git worktree** (`Desktop/tax-scraper-batch4`, detached at `cef7eae`, the uncommitted tree copied byte-for-byte: 99 changed/untracked and 111 tracked files, SHA-256 verified), because another session (the user's "Batch 3") was active in the shared tree. The shared tree was not edited. Scope excluded: CAT (read only), nginx, Docker/Compose/supervisord, Q12, Q23, dependencies, deployment, live or paid runs.

**1. Q17, EIIR page budget measured from arrival: decided "do not implement"; not a data question any more.**
- *Today (code, by symbol):* `run_eiir_scraper` waits at most `EIIR_QUEUE_TIMEOUT` (default 10 s) for a slot; `EiirScraper.search` sets `page_deadline = monotonic() + PAGE_TIME_BUDGET_SECONDS (45)` before the browser launch; `_read_further_pages` stops when it passes, each further page getting `max(5, min(20, seconds_left))` s; matched case pages follow. A queued request can therefore exceed CAT's 60 s (`API_TIMEOUT_EIIR`).
- *CAT (read-only, `staging` `a971f3ed`, `platform/scrapers.py` ~600–690):* a timeout is an exception → `status: error` and a circuit-breaker failure (a re-run, **fail safe**). A JSON result without `error` → `status: success` with `verdict`; **`truncated` is not read or copied**.
- *Consequence:* measuring the budget from arrival converts exactly those slow, queued requests from "CAT timed out" (safe) into "truncated `not_on_register`" (read as a clear, **unsafe**, H3). Production data could show how often, not make it safe.
- *Safe only after one of:* CAT reads `truncated` (a CAT change), or a truncated search with no match returns `error` (the H3/D23 contract change; needs a decision and a CAT check). Either is the user's decision; neither is done.
- *Evidence tooling added instead* (below): `job_stats.py` now reports EIIR's truncated rate, pages read, jobs queued ≥ 1 s that read more than one page (the jobs the change would cut), and, with `--caller-timeout-ms 60000`, how many EIIR jobs CAT had already abandoned. Operator command after deployment: `docker logs scraper-tool-production 2>&1 | python tools/job_stats.py --caller-timeout-ms 60000` (run on a copy of the logs; prints no names).

**2. Q29, 5h shadow hit-rate measurement: implemented, off by default.**
- *Why now:* the Stage 18 gate needs "shadow hit rate ≥ 20 % over 2 weeks"; without 5h that gate can never be evaluated (the previous deferral was circular). Shipping it **off** keeps the user's deferral in effect: nothing runs until `SCRAPER_CACHE_SHADOW=1` is set.
- *What it measures* (`app/core/cache_shadow.py`, wired at the two R1 call sites in `service.py`: `run_counciltax_scraper`, `run_rightmove_addresses`; job-line fields via the existing `log_fields`):
  - `cache_shadow=hit|miss`: would a cache have answered?
  - `cache_shadow_same=true|false` on hits: **correctness**: are the result's data (without `scraped_at`, `screenshot_url`, `error`) identical to the first answer seen for that key? `false` = a cache would have served a stale or different answer.
  - `cache_shadow_age_s` on hits: lets any TTL up to the window be evaluated offline (`job_stats.py` prints 1 h / 6 h / 24 h, approximate).
  - `cache_shadow_bytes`: data size per entry, i.e. a real cache's **memory** cost.
  - **CPU saving** of a real cache = hit rate (with `same=true`) × the per-job CPU of that scraper from the batch 6a sampler; compare with the memory from `cache_bytes` × entries in the TTL.
- *Safety:* no result stored or returned; error and busy results record nothing; the response is unchanged (tested against the shadow-off response). Keys are normalised postcodes (upper case, no spaces), held only as 16-byte HMAC-SHA256 digests under a random per-process secret; no key, hash or postcode is logged (sentinel test). Bounded: 10,000 entries per worker, oldest first; window `SCRAPER_CACHE_SHADOW_WINDOW_SECONDS` (default 86400, 60–604800; invalid → one ERROR, default, Q24 rule). Per worker, so the hit rate is a lower bound (R7). When off, `log_fields=None` is passed (the default): the job line is byte-identical.
- *Measured (Windows laptop, offline, 25-property council tax result of 3.9 kB):* **≈ 0.2 ms CPU per request** when on (a Chromium launch alone is ≈ 500–650 ms CPU, batch V), **2.41 MB at the 10,000-entry bound** (253 B/entry) per worker; 0 when off.
- *Not a cache:* Stage 18 and Q20 remain undecided; this only gathers their evidence.

**3. Other performance findings reviewed (nothing else implemented).**
- App-side CPU is not where the cost is: the admission poll (one non-blocking lock attempt per waiter every 0.25–0.5 s, bounded waiting rooms) and the 60 s stats loop cost microseconds. The rejected items (2a-1/2/3 sessions, 2a-5 user agent/D26, 2a-6/7 proxy cache, 2a-8 `load_dotenv`) were not reopened: no new evidence.
- **New candidates for the user's decision (not approved, not implemented), all on the Chromium side:**
  - LPS launches a **second browser** only to screenshot the generic search page, and Mouseprice launches one to render its saved HTML (16g audit). Taking those screenshots in a new context of the job's existing browser saves one launch each (≈ 0.4–0.5 CPU-s by batch V's launch-vs-context figures) and lowers peak RAM. It changes how evidence images are produced, so it needs a pixel-comparison test and one approved live run per scraper (Phase 6 live-run rule).
  - `SCRAPER_DEBUG_ARTIFACTS=0` (an operator lever, Q19b kept it on): skips 4 full-page progress screenshots and 4 S3 uploads per LR portal job. Evidence and error-path screenshots unchanged.
- Phase 6 items (13, 16b, 16f, 17, 18, 19, 20) stay gated on production data (batch 6).

**4. Production readiness, consolidated (repository evidence; no server access).**

| Area | Status | Evidence / remaining action |
|---|---|---|
| Base image (RR1) | Verified for a fresh pull (§C.15.12): `python:3.12-slim` = trixie; apt steps resolve; Chromium libraries present. **Never pin bookworm** | Operator: `docker exec scraper-tool-production cat /etc/os-release`; `docker image inspect scraper-tool-production --format '{{.Id}} {{.Created}}'` |
| **Python dependencies (new check)** | `requirements.txt` pins only `playwright==1.44.0`. A build today resolves **uvicorn 0.58.0, fastapi 0.168.4, starlette 1.11.2, filelock 4.7.0, pydantic 2.14.4, boto3 1.45.8, lxml 6.2.1** (laptop/WSL tests used 0.54.0 / 0.162.5 / 1.10.0 / 4.2.10). **Full Linux suite with that fresh resolution (WSL2, throwaway copy `~/scraper-batch4-compat`, pre-batch-4 code): 1057 passed, 2 skipped (Windows-only), 702 subtests, 0 failed, 137 s**, including the real-uvicorn stop-signal tests: the H1 hook works on 0.58.0 | Risk remains: any later PyPI release can change the build (D8, pinning, deferred; the stop hook fails safe). Operator, after build: `docker exec scraper-tool-production pip show uvicorn fastapi starlette playwright filelock` (PR14/Q16) |
| Playwright / Chromium | Playwright 1.44.0 pinned; Chromium 1117; Debian 13 treated as `ubuntu20.04-x64` (warning only); PR6 orphan check passed (batch V) | Real launch inside the image not verified (needs Docker) |
| Image contents (RR3) | `.dockerignore` excludes `.env`, certs, venv, runtime data | RR3 additions await approval; `*proxies.txt` only after the runtime-mount decision |
| Proxy file | `PROXY_FILE_PATH` (default `webshare_100_proxies.txt`) resolved against `/app` in the image; **missing file = direct connections, silently** (Parkers, Mouseprice, Rightmove) | Operator: `docker exec scraper-tool-production sh -c 'ls -l /app/*proxies*.txt'` (names and sizes only) |
| Environment | `.env.example` matches the code (drift test both ways; the two new `SCRAPER_CACHE_SHADOW*` entries added, commented out) | Operator: compare the server `.env` key names (not values) with `.env.example` |
| nginx | Access log without query strings (LR-1), `nginx -t` passed with 1.24 in WSL; S2 (error log) open | Operator with the built image: `docker exec scraper-tool-production nginx -t`; one request with a query string, then check its access-log line has none |
| Stop behaviour (D14, deferred) | supervisord `stopwaitsecs` and Docker stop timeout both default 10 s; in-app grace 8 s; a job running longer is killed, as today | Configuration change needs approval |
| Health check | Compose `curl -f http://localhost:3412/` tests nginx's static root, not the API (`/core/health` exists) | Stage 14 recommendation (approval) |
| Logging | Stage 1 sentinels; RR4/F5 personal data in INFO logs; S2 open; no log rotation in Compose | RR4 policy decision; Stage 14 log rotation |
| Resource limits | None (correct until measured, Q18/Stage 14) | Batch 6 |

*Integration note (Batch 5, 2026-12-25): this table was written in the Batch 4 worktree before Batch 3 landed. Its "Image contents (RR3)" and "Logging" rows are superseded by §C.15.13: the RR3 additions (not `*proxies.txt`) and the RR4 policy (source fixes plus `app/core/log_privacy.py`) are implemented. The rest of the table stands.*

**5. Files (worktree only).**
- New: `backend/app/core/cache_shadow.py`; `backend/tests/test_batch4_shadow_and_stats.py` (32 tests).
- Changed: `backend/app/scrapers/service.py` (import, and `log_fields=` at the council tax and Rightmove address-list calls; CRLF kept); `backend/tools/job_stats.py` (Q17/Q29 reports, `--caller-timeout-ms`; existing output unchanged for groups without those fields); `backend/.env.example` (two commented entries); this guide.
- **Overlap with the shared tree.** The user's "Batch 3" (§C.15.13) ran in the shared tree at the same time and also changed `service.py`, `.env.example`, `concurrency.py`, `main.py`, `test_release_readiness.py` and this guide. So **do not copy the worktree files over the shared tree**. Apply the patch instead. It is `batch4.patch` in the session scratchpad's `batch4_patch/`, built against originals verified by SHA-256, and covers `service.py`, `.env.example` and `job_stats.py`. Then add the two new files and this section. **Checked:** the patch applies cleanly on the post-Batch-3 tree, with only a 2-line offset in `.env.example`, and CRLF is kept in `service.py`. Batch 3's ` request_id=` suffix on job lines is read correctly by the new `job_stats` parsing.

**6. Tests.**
- New file `tests/test_batch4_shadow_and_stats.py`: 32 passed. It discriminates: against the pre-batch-4 `service.py`, the 4 "shadow on" route tests fail and the rest pass (those guard the unchanged off and error paths).
- Combined regression on the worktree (Windows): 368 passed, 2 skipped (Linux-only), 451 subtests, 0 failed. Files: the new tests, `test_job_stats`, `test_phase2_routes`, `test_release_readiness`, `test_stage1_secrets`, `test_stage4_request_timing`, `test_batch3_response_correctness`, `test_phase4_rightmove`, `scrapers/rightmove/tests` and `test_concurrency`.
- **Merged tree** (the current shared tree including Batch 3, plus this patch, in a scratch copy):
  - **Windows: 1128 passed, 4 skipped (Linux-only), 909 subtests, 0 failed, 163 s.**
  - **Linux** (WSL2, with the fresh-resolution venv, uvicorn 0.58.0): **1130 passed, 2 skipped (Windows-only), 909 subtests, 0 failed, 121 s.**
  - Both cover the same 1132 tests, which is Batch 3's 1100 plus these 32. The only warning is the existing `utcnow()` one.
- Pre-batch-4 snapshot with the fresh resolution (Linux): 1057 passed, 2 skipped, 702 subtests, 0 failed.
- One failure during development did not reproduce (the run did not print its name; six reruns were green). It is attributed to an over-strict `cache_shadow_age_s=0` assertion under the concurrent WSL load, which was corrected to `\d+`.

**7. Checks.** CAT read only (grep and one file read). No nginx, Docker, Compose or supervisord change; no commit, push, deploy, server access or live/paid call. Network reads: PyPI's public index (versions; packages for the throwaway WSL venv).

**Decisions for the user:** (1) enable `SCRAPER_CACHE_SHADOW=1` at deployment (recommended, to start the Stage 18 evidence); (2) Q17: keep closed, or open the H3/D23 contract change (truncated without a match → `error`), the only route that makes an arrival budget safe without CAT; (3) the LPS/Mouseprice second-launch removal (needs live runs); (4) D8 pinning (now with a tested set: the versions above); (5) merging this worktree into the shared tree once the other session finishes.

**The user's decisions (2026-12-25, with the Batch 5 go-ahead):** Q17 stays closed and the CAT contract is not changed; Q29 shadow stays **off by default** and is not to be enabled in production yet; D8 pinning stays deferred (no dependency change); the LPS and Mouseprice second-launch removal is deferred (screenshot behaviour unchanged). (5) done: the patch and the two new files were integrated into the shared tree in Batch 5 (§C.15.15).

---

#### C.15.15 Batch 5 (the user's "Batch 5", 2026-12-25): Batch 4 integration and final verification

*Final technical verification of the combined tree (Batches 1–4 and everything before them). No new scope.* The user's decisions given with the go-ahead: Q17 stays closed (no CAT contract change); Q29 shadow stays off by default and is not enabled in production yet; D8 pinning deferred (no dependency change); the LPS and Mouseprice second-launch removal deferred (screenshot behaviour unchanged); no production access, deployment, commit or push.

**1. Integration of Batch 4.**
- **Starting point:** `master` at `cef7eae`, 87 changed/untracked paths (105 files with untracked folders expanded), no stash; Batch 3 present (§C.15.13). All 105 files and the 5 infrastructure files were hashed and archived in the session scratchpad (`pre_b5`) before anything changed. The shared tree was byte-identical to the snapshot the Batch 4 session had merged against (216 files).
- **Patch:** `batch4.patch` (`service.py`, `.env.example`, `tools/job_stats.py`). `git apply --check`: clean, only a 2-line offset in `.env.example`. The overlap with Batch 3 is disjoint: Batch 3 changed `service.py`'s Rightmove ERROR line, Batch 4 its import and the two `log_fields=` calls; Batch 3's `.env.example` entries sit above Batch 4's two commented ones.
- **Applied**, then added `app/core/cache_shadow.py` and `tests/test_batch4_shadow_and_stats.py` (byte-identical to the worktree's), and §C.15.14 (plus two integration notes: its RR3/Logging rows predate Batch 3; the user's decisions).
- **Line endings (found and corrected).** With `core.autocrlf=true` and no `.gitattributes`, `git apply` rewrote `.env.example` and `job_stats.py` with CRLF, although both were LF (the Batch 4 session's own trial merge had the same side effect). Both were restored to LF and then verified byte-for-byte: `job_stats.py` equals the Batch 4 worktree's file, `.env.example` equals the patch applied to the pre-integration copy with `core.autocrlf=false`. `service.py` was CRLF before and after. The guide insertion was verified the same way (backup + section + the two notes, nothing else).
- **Preserved:** every other pre-integration file has its original SHA-256. The Batch 4 worktree `Desktop/tax-scraper-batch4` is left in place (removing it is the user's call).

**2. Combined changes reviewed (code, not reports).** Batch 3 was read as a diff against the Batch 4 worktree, a byte copy of the pre-Batch-3 tree.
- `concurrency.py`: each job and its done-callback run in their own `contextvars.copy_context()`; nothing else changed.
- `log_privacy.py`: one mutable context object per request (so `register_payload` works from a threadpool copy too); the filter never drops a record or raises; the request and job lines are never masked; no nested quantifiers in the patterns.
- `env_settings.py`, `otp_guard.py`, `session_keeper.py`: validation only; the rejected value is never logged.
- Scraper edits: log calls only. Every name a new log line uses was checked to exist in its scope (`idx`, `selectors`, `plate`, `DEBUG_DIR`, `c.get(...)`, `file_path.parent`, `query.role`).
- `deploy.sh`: `echo` and `exit 1` are its first commands; each guard line ends in a comment, so a CRLF checkout still stops.
- `.dockerignore`: nothing tracked lies under an excluded path; no `.env.*` exists outside `backend/` and the frontend uses no Vite env variables, so `**/.env.*` drops nothing the build needs; the proxy file is not excluded.
- Batch 4: `cache_shadow.py` is off unless explicitly on, keeps only 16-byte HMAC digests under a per-process key, is bounded, logs no key; `run_browser_job`'s `log_fields` adds nothing on a failure and renders booleans as `true`/`false`, which `job_stats` reads. `job_stats.py`: groups without the new fields print as before.

**3. Tests (integrated tree; `pytest -q -p no:cacheprovider -rfEs scrapers tests` from `backend/`).**

| Run | Passed | Skipped | Subtests | Failed | Time |
|---|---|---|---|---|---|
| Windows (Python 3.12.10, pytest 9.2.0) | 1128 | 4 (Linux-only) | 909 | 0 | 161.9 s |
| Linux WSL2, batch V venv (uvicorn 0.54.0, fastapi 0.162.5, starlette 1.10.0) | 1130 | 2 (Windows-only) | 909 | 0 | 122.9 s |
| Linux WSL2, fresh resolution (uvicorn 0.58.0, fastapi 0.168.4, starlette 1.11.2) | 1130 | 2 (Windows-only) | 909 | 0 | 118.6 s |
| Windows with the network guard | 1128 | 4 (Linux-only) | 909 | 0 | 176.6 s |

- The same 1132 test IDs in every run (JUnit comparison); no test skipped on both platforms, so every test ran and passed somewhere. 1132 = Batch 3's 1100 + Batch 4's 32. One warning in each run: the existing `datetime.utcnow()`.
- The Linux copy (`~/scraper-b5-final`) was made fresh from a 179-file manifest (tracked plus untracked non-ignored files; no `.env`, venv, certificate or proxy file) and hash-checked equal to Windows.
- **Network guard:** a `sitecustomize` on `PYTHONPATH` refused and recorded every non-loopback connection and DNS lookup by pytest and its Python children. **0 attempts in the full suite.** A positive control showed it refusing and recording in a parent and a spawned child. Limits: a child started with a scrubbed environment would not inherit it; Chromium's own network is covered by inspection (the real-Chromium tests open only `about:blank`; every other `goto` belongs to a fake page).
- **Processes:** no Chromium, Python, uvicorn, node or nginx process before or after the Windows runs; 0 Chromium and 0 uvicorn after each Linux run.
- Response contracts, status codes, cross-process locks, pool isolation, Gateway ordering/recovery and timeout behaviour are covered by the existing suites (M1 baseline matrix, Phase 2–4 cross-process and stop-signal tests, `test_batch3_gateway`), all green on both platforms. No test file was changed in Batch 5.

**4. Security verification.**
- **Application logs:** an AST sweep of every INFO/WARNING/ERROR log call outside tests found no customer value left (the 28 name hits are file names, job names, lengths, `bool()` flags and fixed choices). Credential sentinels: Stage 1 tests green.
- **Exception paths:** credentials are redacted in returned and logged tracebacks (Stage 1). The IDU and LR portal error results still return a `traceback` (existing contract, M1). **Gap (G1; fixed the same day, section 10):** `service.py`'s LR portal error path also `print`s the error and traceback (lines 662–663); `print` bypasses the RR4 filter, so input-derived text in a portal exception reaches the container log unmasked (the `logger.error` line beside it is masked). Low likelihood (Playwright errors rarely quote inputs; CAT does not use the portal). `/files/landregistry/{filename}`'s 404 returns the server path (existing; minor).
- **nginx:** `nginx.conf` unchanged since LR-1 (`feb5b6c3…`); access log in the `noquery` format; S2 documented in `nginx.conf`, `API_DOCUMENTATION.md` and this guide.
- **`.dockerignore`, proxy file, IDU settings, `deploy.sh`:** as in section 2; proxy handling unchanged.
- **Secrets:** no token pattern (AWS key, private key, GitHub, Slack, OpenAI-style) in the diff or any untracked file; every credential-named constant is a test sentinel, a CSS selector or an `os.getenv` call; `backend/.env` is git-ignored and not in the Linux manifest; `.env.example` holds no credential value.

**5. Performance (Measured, Windows laptop, offline; never production figures).**
- *End to end:* the real `main.app` with the Phase 2 fakes, 200 sequential requests × 5 rounds per route, medians, before (pre-Batch-3 code, plain handler) and after (integrated tree, `log_privacy` handler). Windows CPU time ticks at about 15.6 ms, so medians carry about ±0.1–0.2 ms of noise.
  - With no job logging: unchanged within noise (e.g. taxman 1.17 → 1.17 ms, IDU API 0.94 → 0.94 ms, council tax 0.63 → 1.02 ms with overlapping ranges).
  - With 40 log lines per job: **+0.3 to +0.55 ms CPU per request** (taxman 1.64 → 2.03, EIIR 1.25 → 1.80, PropertyData 1.80 → 2.27).
- *Micro (per call):* a log line costs 6.9 µs with the old handler, 14.4 µs with the new one outside a request, 29.7 µs inside an IDU request with 14 masked parameters; **a 2 kB message inside an IDU request costs about 0.9 ms** (the alternation with lookarounds scales with message length; tracebacks are the long lines). Building the request's pattern: 0.34 ms (IDU), 0.013 ms (taxman). `copy_context()`: below 0.1 µs.
- *Batch 4 shadow:* off, 0.3 µs per request and job lines byte-identical; on, about 44 µs per request (3,978-byte council tax result) and **2.48 MB per worker at the 10,000-entry bound** (Batch 4 measured 2.41 MB). End to end: council tax 0.78 → 1.02 ms with overlapping ranges.
- *Scale:* a Chromium launch costs 0.50–0.66 CPU-s and a context 0.11–0.20 CPU-s (batch V). The added app-side CPU is under 0.1 % of one browser job; the CPU budget is still the browsers, as §12 says.
- *Not measured (needs production data, batch 6):* production CPU and RAM, memory growth over time, queue wait, scraper durations, API latency under real browser load, worker utilisation, real cache hit rates. Batch V's soak (scratch harness, not in the repository) was not repeated; Batch 3/4 did not change pool or admission logic.
- **Observation (P1, non-blocking):** RR4 masking makes logging inside a request about 2–4× more expensive per line, and long lines (tracebacks) about 1 ms each. Optional later optimisation: skip masking for lines shorter than the shortest registered value, or pre-check with a plain substring search. Not changed.

**6. Documentation.**
- This guide now records Batch 4 (§C.15.14, with the integration notes), the user's Q17/Q29/D8 decisions (§C.9, §9 D8) and this batch; the header and §C.15.4 rows are updated. Older status lines are history and keep their dates.
- README: setup from `backend/`, the only safe pytest command, the manual deployment and `deploy.sh` obsolete; consistent with the code.
- `API_DOCUMENTATION.md`: no route, parameter, response key or status changed in Batches 3–5 (the request ID is in logs only; the shadow never changes a response); its tests are green.
- `.env.example`: the drift test passes both ways, including the RR6 ranges and the two `SCRAPER_CACHE_SHADOW*` entries.
- Batch 4's production-readiness table (§C.15.14 section 4) predated Batch 3 in two rows; noted in place.

**7. Remaining items.**

*Blockers (code): none.*

*Required before or at deployment (operator, read-only on the server; not code):*
- the running container's OS and image (RR1 commands, §C.15.12 section 3);
- in the built image: `nginx -t`, and one request with a query string whose access-log line has none;
- `pip show uvicorn fastapi starlette playwright filelock` in the built image (PR14/Q16); the suite passed with both the laptop versions and today's fresh resolution;
- the server `.env`: key names against `.env.example`, and the five IDU settings within the RR6 ranges (names and ranges only);
- `ls -l /app/*proxies*.txt` in the container (names and sizes only): a missing file silently means direct connections.

*Open security items (accepted or the user's actions):*
- S2: nginx's error log keeps query strings on upstream errors (fix needs D6, a CAT change);
- rotate `OTP_EMAIL_PASS` and review historical logs; prune old images and build cache that contain `.env`; historical container, supervisord and nginx logs;
- images built before RR3 still contain what was in their context.

*Non-blocking risks:*
- ~~G1, the LR portal error `print`s (section 4)~~: fixed (section 10);
- P1, the masking cost per line (section 5);
- RR4 is defence in depth: values under 3 characters and unusual reformatting are not masked; DEBUG lines outside a request;
- the shadow's `cache_shadow_same` under-reports when one postcode arrives in different spellings (the result echoes the raw postcode); a measurement artefact, no effect on responses;
- unpinned dependencies (D8, deferred): a later PyPI release can change a build;
- F7's residual (one title with two hrefs refused; fails safe); the count does not wait for late rows;
- the Q17 trade-off stays as today: a queued EIIR request can exceed CAT's 60 s and is retried by CAT (safe);
- Stage 14 items not applied: healthcheck tests nginx's root, no log rotation, no resource limits, 10 s stop timeout (D14);
- Q12 retention open (nothing deleted); Q23 (root test scripts collected by a bare `pytest`; the README warns);
- the duplicate `CouncilTaxScraper.lookup` (existing at HEAD; the second wins);
- the Batch 4 worktree `Desktop/tax-scraper-batch4` still exists.

**8. Release decision: ready with documented operational risks.**
- Evidence: the combined tree passes the full suite on Windows and on Linux with two dependency sets (same 1132 tests, 0 failures), with no external network attempt and no leftover browser process; Batch 3 and 4 code reviewed line by line; the security checks above pass, apart from the documented S2 and G1; no response contract changed.
- Not "ready" without qualification because the operator's read-only checks (section 7) have not been run, S2 and the credential rotation are open, and nothing has been measured in production.
- Commit, push and deployment remain the user's separate decisions (A1–A3).

**9. Checks.** No CAT access. No production access, server command, deployment, restart, image build or Docker operation. No commit, push, stash, reset or clean. No live or paid external call (network guard). No dependency, nginx, Docker, Compose or supervisord change. No log or artifact deleted. Files changed in this batch: `backend/app/scrapers/service.py`, `backend/.env.example`, `backend/tools/job_stats.py` (the Batch 4 patch), the two new Batch 4 files, and this guide. The WSL changes: the new copy `~/scraper-b5-final` and its results in `~/b5_results`.


**10. Follow-up (2026-12-25): G1 fixed; Batch 4 worktree removal stopped, then approved and done.**

*G1, approved by the user:* replace the LR portal error `print`s with the application logger, through the RR4 protections, with no change to responses, exception handling or scraper behaviour.
- **Change** (`backend/app/scrapers/service.py`, `run_landregistry_scraper`'s `except Exception` block; CRLF kept): the two `print` calls (`[LR-SERVICE] ERROR: …` and `[LR-SERVICE] TRACEBACK: …`) are removed, and the comment says why. The `logger.error("Land Registry scraper service error: %s\n%s", error, tb)` line already beside them carries the same error and traceback, so it is the replacement; adding another logger call would have logged everything twice. `error` and `tb` are still credential-redacted (Stage 1) before the logger, the logger line is masked by the request's `PrivacyFilter` (RR4) and carries its `request_id`, and the returned body is unchanged. The other three `[LR-SERVICE]` prints in the function (start, credential *source*, success) hold no customer data and were left as they are (no other code change was approved).
- **Tests** (`backend/tests/test_g1_lr_error_logging.py`, new, 6 tests; the real app over ASGI with the Phase 2 fakes; the app's real handler at INFO plus captured stdout and stderr):
  - sentinel postcode, house name, customer reference, title number, and username/password sent in the query appear nowhere in INFO/WARNING/ERROR logs, stdout or stderr;
  - exactly one ERROR record, from `app.scrapers.service`, with the masked exception text, the traceback and the request ID (not dropped, not duplicated);
  - the response is unchanged (keys, empty data, the exception text in `error` with credentials redacted, the traceback);
  - with `RequestLogContext.redact` made to raise, the line is still logged, the route still answers 200 and nothing propagates; credentials are still redacted (Stage 1);
  - the success path is unchanged;
  - static: the `except Exception` block holds no `print` and one `logger.error`.
  - **Discrimination:** against the pre-G1 `service.py` (a scratch copy), the stdout-sentinel test and the static test fail (the postcode appeared in stdout through `[LR-SERVICE] ERROR`); the four behaviour tests pass on both, so nothing else changed.
- **Runs (Windows):** new file 6 passed; Land Registry and logging regression (17 files: the new file, `test_batch3_security_config`, `test_stage1_secrets`, `test_batch_lr1_titles`, `test_batch1_lr_portal_documents`, `test_phase4_browser_cleanup_b3`, `test_phase2_routes`, `test_batch3_response_correctness`, `test_stage4_request_timing`, `test_release_readiness`, `test_batch3_gateway`, `test_landregistry_bg_service`, `test_phase4_lr_bg_poll`, `test_phase4_file_safety`, `test_batch2_phase5`, `test_batch4_shadow_and_stats`, `test_job_stats`): **505 passed, 625 subtests, 0 failed, 65.9 s**; **full Windows suite: 1134 passed, 4 skipped (Linux-only), 909 subtests, 0 failed, 158.8 s (1128 + the 6 new tests); the one warning is the existing `utcnow()`**. Linux not re-run (one removed `print`; no platform-specific code).
- **Design note (not changed):** RR4 masking is a filter on the app's handlers (and Uvicorn's), not on the loggers. A handler added later without `PrivacyFilter` (pytest's own log capture shows this in test output) sees unmasked text. Production configures only those handlers; any future handler (file, external log service) must get the filter.

*Batch 4 worktree (`Desktop/tax-scraper-batch4`, detached at `cef7eae`): inspected; removed afterwards with the user's approval.*
- No stash, no ignored file but `__pycache__`, no file that exists only in the worktree.
- Of its 114 changed/untracked files, 108 are unchanged since the worktree was created (they predate Batch 3, which the shared tree has since changed). The six Batch 4 files are fully in the shared tree: `cache_shadow.py`, `test_batch4_shadow_and_stats.py` and `job_stats.py` are identical; the worktree's `service.py`, `.env.example` and `job_stats.py` are exactly the originals plus `batch4.patch`, whose hunks are in the shared tree.
- **Unique text:** the worktree guide holds 8 lines not found verbatim in the shared guide. Four are older versions of lines the shared guide has since updated (the RR row, two §C.11 checklist lines, the D8 row). Four are Batch 4's own status notes (a header bullet, notes on the Q17 and Q29 rows, a "B4" table row reading "not merged"); the shared guide holds their substance in newer wording (the Batch 4 header bullet, the `RR-B4` row, the Q17/Q29 rows with the user's decisions). Under the user's rule (stop if anything unique exists), the worktree was left in place.
- Archived, nothing deleted: the 114 files with hashes (session scratchpad `batch4_worktree_changed_files.tar`, `.sha256`) and the 8 lines with their shared counterparts (`worktree_guide_unique_lines.md`). Non-force removal was refused (exit 128: modified or untracked files). The user then approved `git worktree remove --force`, which removed it: only the main worktree remains, the main tree's files were unchanged, and the archive and scratchpad files were kept.

#### C.15.16 Server assessment of `192.168.80.52` (2026-12-25; read-only, run by the user)

**The environment (confirmed by the user 2026-12-25).** `192.168.80.53` is the CAT production server. `192.168.80.52` (`tmg-hosting-05`) is called the Scraper Tool staging/test server, but **CAT production calls the Scraper Tool running on `.52`**, so `.52` is production-critical. Binding until the user says otherwise:
- the existing container `scraper-tool-production` stays up: never stop, restart, replace or remove it, never change its image, configuration, ports, volumes or environment;
- never `docker compose up` with the production Compose file;
- nothing resource-intensive runs on `.52`, and no paid Land Registry, PropertyData or IDU operation runs anywhere;
- the replacement (G5) needs the user's separate explicit approval.

**How it was run.** The user ran everything; Claude has no access (SSH user `abdul`, password login; the laptop key is refused; Docker needs `sudo`).
1. `scraper_readonly_checks.sh` (session scratchpad; SHA-256 `ca284af9765aa8fd4e3b51a4176062989658178cee2f5f151b4aa6988ea58fa7`, checked on the laptop and on the server) was copied to `/tmp`, run over SSH, its output copied back, and both files deleted from `/tmp`. The output is on the user's laptop at `C:\Users\abdul.wasay\%USERPROFILE%\Desktop\scraper-staging\scraper_readonly_output.txt` (a folder literally named `%USERPROFILE%`: the commands were run in PowerShell, which does not expand CMD variables).
2. The script's single `docker inspect` call printed nothing: Docker 29 omits an unset `Config.StopTimeout`, and the template error stopped the whole call. A follow-up of separate `docker inspect` calls (using `index` for keys that may be missing), `docker top`, and value-free checks of the stray files supplied the rest. The script was corrected afterwards (see the end of this section).

Nothing was changed on the server, and no environment value, secret or proxy entry was printed.

**1. Host.**

| Item | Value |
|---|---|
| OS, kernel | Ubuntu, kernel 6.8.0-134-generic; up 175 days; 12 login sessions |
| CPU | 4 cores; load average 1.06 / 1.15 / 1.15; idle 48–90% during a 5 s `vmstat` sample |
| Memory | 32,050 MB total, 22,450 MB used, **9,599 MB available**; **swap 4,095 of 4,095 MB used** (no swapping during the sample: `si`/`so` 0) |
| Disk | `/` 392 GB, 157 GB used (42%), 219 GB free; Docker: 58 images 41.5 GB, 74 volumes 45.7 GB, build cache 0 |
| Docker | Engine 29.4.2, Compose v5.1.3; **77 containers of many projects on one daemon**, including `iir-scraper-tool` (ports 3414/7889, image 7 months old) and several other staging and live services |

**2. The Scraper Tool container.**

| Item | Value | Matches the repository? |
|---|---|---|
| Name, Compose project | `scraper-tool-production`, project `tax-scraper`, from `/home/abdul/tax-scraper/docker-compose.yml` | Yes |
| Image | `scraper-tool-production:latest` `sha256:72c7bd3c65a9…`, built 2026-12-09 15:34 UTC (7 minutes after `cef7eae` was committed); 1.72 GB | Runs `cef7eae` (server checkout is `cef7eae`; no commit since the build) |
| Created / started | 2026-12-09 15:37 UTC; 0 restarts; healthy; up 15 days 22 h | – |
| Restart policy | `unless-stopped` | Yes |
| Limits | memory 0, swap 0, CPU 0 (none); `cpu.max` = max; `shm_size` 2 GB | Yes (Compose sets none) |
| Stop | timeout and signal unset: Docker default 10 s, SIGTERM; supervisord `stopwaitsecs` unset (10 s); app grace 8 s | Yes; the 8 s grace is below both |
| Healthcheck | `curl -f http://localhost:3412/` every 30 s, timeout 10 s, start period 40 s, 3 retries | Yes |
| Logging | `json-file` with **no options** (no rotation); container log 22 MB | Yes (Compose sets none) |
| Ports | 3412 and 7887 on all interfaces (IPv4 and IPv6) | Yes |
| Network | `tax-scraper_default` | Yes |
| Mounts | volumes `tax-scraper_scraper_screenshots` → `/app/static/screenshots`, `…_chrome_profile` → `/app/chrome_profile`, `…_output` → `/app/output`, `…_downloads` → `/app/downloads` (all rw); bind `/home/abdul/lr-bg-certs` → `/app/certs` read-only (3 PEM files) | Yes |
| Processes | supervisord, Xvfb, nginx (master + 4 workers), uvicorn parent + resource tracker + **2 workers** (RSS 273 MB and 307 MB); no Chromium while idle | Yes (`--workers 2`) |
| Resources | idle CPU 0.4–0.5% of one core; memory 669–724 MiB (anon 578 MiB); **peak since start 4,530 MiB**; container swap 79 MiB | – |
| Runtime | Debian 13 (trixie), Python 3.12.15; uvicorn 0.56.0, fastapi 0.166.0, starlette 1.10.0, playwright 1.44.0, filelock 4.4.1, pydantic 2.14.4, anyio 4.16.0, playwright-stealth 2.0.3, boto3 1.44.21, lxml 6.2.1, requests 2.34.2, truststore 0.10.5 | Inside the range the suites passed on (uvicorn 0.54.0 and 0.58.0; §C.15.15) |
| Chromium | `chromium-1117`; no missing shared library | Yes |
| nginx | 1.26.3, `nginx -t` OK; access log in the default format (query strings logged); error log empty | `nginx.conf` = `cef7eae` (the path-only format is in the working tree only) |
| Storage in the container | `chrome_profile` 765 MB, screenshots 171 MB, output 7 MB, downloads 5.4 MB, `/var/log` 6.2 MB | – |
| Environment | 22 of the 92 names the code reads are set (21 from `backend/.env`; `CHROMIUM_FLAGS` from the Compose file's `environment:`, which also sets `PYTHONUNBUFFERED`, `PORT` and `HEADLESS`; corrected 2026-12-25, §C.15.17); the five IDU settings unset (defaults, valid); `SCRAPER_CACHE_SHADOW` off | – |

Deployed files compared by SHA-256 with the repository: `Dockerfile`, `docker-compose.yml`, `supervisord.conf` and `backend/requirements.txt` on the server are identical to `cef7eae` and to the working tree; `nginx.conf` on the server is identical to `cef7eae` (the working tree adds the path-only log format, as intended).

**3. Findings.** None is a code defect in the candidate; none needs a code change.

| # | Finding | Status |
|---|---|---|
| S1 | `.52` cannot give an isolated test environment: one kernel, 4 CPUs, 32 GB and one Docker daemon shared by 77 containers and CAT production's traffic. Separate container names, volumes and networks isolate configuration, not resources | **Decision basis:** the candidate is not built or tested on `.52`; see item 4 |
| S2 | Host memory is tight: 9.6 GB available and swap fully used; the scraper container has no memory or CPU limit and peaked at 4.5 GB. Running old and new containers side by side, or a load test, could push the host into swapping and slow CAT and every other service | Open risk; the G5 plan must avoid overlap and watch memory |
| S3 | The Docker log is `json-file` without `max-size`/`max-file`: it grows without limit (22 MB in 16 days, about 1.4 MB a day). It also holds the app's log lines from before RR4 (unmasked request inputs) | Existing; a `logging:` section in Compose (or a daemon default) is a configuration change and needs approval. The old log goes away only if the old container is removed, which the G5 plan does not do |
| S4 | nginx logs query strings today: 5,537 of 51,284 access-log lines (4.8 MB) contain `?`. The log is in the container's writable layer, not a volume | Fixed for new lines by the candidate's path-only format (RR4/S2); history unchanged (no deletion without approval) |
| S5 | The running image contains `/app/.env` (24 names: the credentials as of 2026-12-09), because the `.dockerignore` at `cef7eae` did not exclude it. All 24 names are also in the container's environment, so the candidate (which bakes no `.env`, RR3) loses no setting | No blocker. The old image keeps the baked copy; keep it for rollback. Deleting it and rotating the credentials are separate decisions |
| S6 | `PROXY_FILE_PATH` is set but no proxy file exists in the container or the server checkout: Parkers, Mouseprice and Rightmove connect directly today | Existing; the candidate behaves the same. Providing a proxy file is the user's decision |
| S7 | Untracked files in the server checkout: `env` and `backend/env` (0 bytes, April 2026), `docker-compose.yml.bak` (identical to `docker-compose.yml`), `backend/scrapers/idu/scraper.py.save` (26 KB, an old copy of the IDU scraper; baked into the running image, never imported) | Harmless; no secret; no `.dockerignore` change needed. Left in place (a server change). The candidate is built from the release archive, so none of them reaches it |
| S8 | Three names in the server's `.env` that no code reads: `EIIR_API_KEY`, `FRONTEND_ORIGIN`, `IDU_SESSION_REFRESH_HOURS` (neither `cef7eae` nor the candidate) | No effect |
| S9 | Absent names that matter only if a feature is switched on: the `IDU_API_*` credentials (IDU uses the browser scraper unless `IDU_DEFAULT_METHOD=api`), `LR_BG_USERNAME`/`LR_BG_PASSWORD` (the Business Gateway falls back to `LAND_REGISTRY_*`), `RIGHTMOVE_EMAIL`/`RIGHTMOVE_PASSWORD` | No effect on the current behaviour |
| S10 | The healthcheck fetches nginx's root page (the static frontend); it does not prove the API answers | Existing; post-replacement checks must call an API route |
| S11 | Port 7887 is published on all interfaces and bypasses nginx (§11 L10, PR16). CAT uses 3412 (`INTERNAL_API_BASE`, §C.13) | Existing; unchanged |
| S12 | Dependencies are not pinned (D8 deferred): an image built today resolves newer packages than the server's 2026-12-09 build | The image that is tested is the image that is deployed (moved with `docker save`/`docker load`), never rebuilt on the server |

**4. Building the candidate (conclusion; approved by the user 2026-12-25 and done: §C.15.17).** Not on `.52` (S1, S2), and never on `.53` (CAT production). Recommended: Docker Engine (the free engine from apt, not Docker Desktop) in the laptop's WSL2 Ubuntu 24.04 (systemd on, 12 CPUs, 7.6 GB RAM, 953 GB free; no Docker or Podman today). The base image is pulled by the server's digest (`python@sha256:a0f57064cbdcd6285fa45f51237ab0b35ea8ebaed06a1f5973e89e19dfb86704`, Python 3.12.15, trixie) and tagged `python:3.12-slim` locally, so the Dockerfile stays unchanged and the base matches the server. A `cef7eae` image built the same way is the CPU and RAM baseline, because laptop figures are not production figures. Limit: 7.6 GB is enough for functional checks and moderate concurrency but tight for a peak-load test.

**5. Script correction (scratchpad only).** `scraper_readonly_checks.sh` now reads keys that may be missing (`StopTimeout`, `StopSignal`, a bind mount's `Name`) with `index`, and counts Uvicorn workers by their parent process; the rest is unchanged (new SHA-256 `022cf1b1f862bb866387c0bc1f3c9c1c605c7bd83b1499f1fadeaf4054ec1e8f`; still never reads `.Config.Env`). The worker count was checked in WSL2 (0 with no server; 1 parent and 2 workers with a loopback `uvicorn --workers 2`, stopped afterwards). The `index` template forms are the ones that worked in the user's follow-up on the server; the full script has not run against Docker since the change. It is used again after any replacement.

#### C.15.17 Candidate `scraper-tool:rc-20261225`: local build, verification and the G5 replacement plan (2026-12-25)

**Approval (the user, 2026-12-25):** install Docker Engine in the laptop's WSL2 Ubuntu; build the candidate and a `cef7eae` baseline on the server's base-image digest; test and compare both; preserve the exact candidate image and its digest. Not approved: building or testing on `.52` or `.53`, unnecessary code or configuration changes, Docker log rotation (a separate decision; S3 is a known issue), deleting the old image, volumes, logs or credentials, commit, push, deployment. G5 needs separate explicit approval.

**1. Environment.** Docker Engine 29.1.3 and Buildx 0.30.1 from Ubuntu's own archive (`docker.io`, `docker-buildx`; not Docker Desktop), installed by the user in WSL2 Ubuntu 24.04 (12 CPUs, 7.6 GB, cgroup v2, containerd image store). The WSL user is in the `docker` group (root-equivalent inside that WSL distribution only; undo with `sudo gpasswd -d abdulwasay docker`). A first build attempt was stopped by the user on a slow connection and restarted from the build cache.

**2. Builds.** The Dockerfile is unchanged. The server's base was pulled by digest and tagged locally: `python@sha256:a0f57064cbdcd6285fa45f51237ab0b35ea8ebaed06a1f5973e89e19dfb86704` (Python 3.12.15, Debian 13 trixie), and the build log shows it was used. The frontend stage used `node:20-slim@sha256:2cf067cfed83d5ea958367df9f966191a942351a2df77d6f0193e162b5febfc0` (the server has no cached node image).

| | Candidate | Baseline |
|---|---|---|
| Tag | `scraper-tool:rc-20261225` | `scraper-tool:baseline-cef7eae` |
| Source | the release archive `scraper-rc-src-20261225.tgz` (SHA-256 `62105aa5…8333`; all 180 file hashes re-checked), bytes unchanged (90 files have CRLF line endings; nginx, supervisord and Python accept them, and the image's own `nginx -t`, start-up and test run prove it) | `git -c core.autocrlf=false archive cef7eae` (111 files, LF only: what the server's checkout built from) |
| Image ID (local, containerd store) | `sha256:0c00606e228fa2a5119d220b963ec52a85907c67782a197d57575bcc5af49118` (OCI index) | `sha256:4e0f9260e80093f75169705b8eccf8b681d42d893c033a3716b88191ff4ff21b` |
| linux/amd64 manifest | `sha256:947d16fcf5891b74f9acda368ac31f948027a50d28c5801ad2d0b9eb32c61994` | – |
| Config digest (the image ID a classic-store daemon shows) | `sha256:92f1c03c2048a7afbb0c53a7adfe656aed7e2800ddefe0c4f09ede77914dc84b` | – |
| Size, layers, build time | 427 MB, 15 layers (the 4 base layers identical to the server's base), 582 s | 427 MB, 15 layers, 546 s |
| Runtime | Python 3.12.15, nginx 1.26.3, `chromium-1117` | identical |
| Packages (`pip freeze`) | 43 | 43, **identical to the candidate**: every measured difference comes from code |

Candidate packages against the server's 2026-12-09 build (D8: dependencies are not pinned): identical playwright 1.44.0, pydantic 2.14.4, anyio 4.16.0, playwright-stealth 2.0.3, lxml 6.2.1, requests 2.34.2, truststore 0.10.5; newer uvicorn 0.58.0 (server 0.56.0), fastapi 0.168.4 (0.166.0), starlette 1.11.2 (1.10.0), filelock 4.7.0 (4.4.1), boto3 1.45.8 (1.44.21). The suites passed on both ends of that range (§C.15.15).

**The tested image is the deployment artifact.** Saved with `docker save | pigz` at `~/rc-build/artifacts/scraper-tool_rc-20261225.tar.gz` in the laptop's WSL home (406 MB; SHA-256 `511c6d3d8d5e232a5942cd9ff9d78d934cc0a921cb4aa6dca0b6b19b9a65a659`, stored beside it in `.sha256`; digests in `.digests.txt`; `gzip -t` OK; contains `manifest.json`, so `docker load` reads it). The image's own environment holds no credential (names: `GPG_KEY`, `LANG`, `PATH`, `PLAYWRIGHT_BROWSERS_PATH`, `PYTHONDONTWRITEBYTECODE`, `PYTHONUNBUFFERED`, `PYTHON_SHA256`, `PYTHON_VERSION`) and no `.env` file. Never rebuild on the server for this release: a rebuild resolves packages again and is not the image that was tested.

**3. Code in the image.** The candidate's `/app` holds the release archive's `backend/` exactly: 156 files, none differing, none missing, none extra (the `.dockerignore` exclusions applied).

**4. Automated tests in the candidate's runtime** (the image's interpreter, packages, Chromium and system libraries; the archive's source mounted read-only and copied; `--network none`; pytest 9.2.0 in a derived image, so the candidate is unchanged: ID identical before and after): **1136 passed, 2 skipped (Windows-only), 909 subtests, 0 failed, 170 s.** The same 1138 tests as the WSL2 runs (§C.15.15 plus G1's 6).
- The first run without `--init` had 194 failures, all one cause: pytest ran as PID 1, its parent PID was 0, `/proc/0/stat` does not exist, the capacity-control generation key could not be read, and every pool refused work (fail closed, as designed: "generation key unavailable on Linux: cannot read /proc"). A harness artefact, not a defect: in the image supervisord is PID 1, the Uvicorn master its child, and the workers' parent the master.
- **Deployment rule (new):** never run the app itself as PID 1 (for example `docker run IMAGE uvicorn …` without supervisord or `--init`); it would refuse all scraper work.
- The `cef7eae` baseline has no automated tests (every test is in the uncommitted work); it was compared through the black-box checks below.

**5. Black-box comparison** (each image as a container on an internal Docker network with no route out, no `.env`, no credentials, `shm_size` 2 GB, default settings, `SCRAPER_CACHE_SHADOW` off; a stdlib load client in a second container through nginx on 3412). The browser workload is `/api/scrapers/counciltax` with the sentinel postcode `QX7 4ZJ`: Chromium launches, the site cannot be resolved, the retry and error path runs; nothing external is reached, so nothing paid or live can happen. **Run-to-run variance on the laptop is large (up to ±40% between sessions); only interleaved A/B runs are used for conclusions.**

| Measure | Candidate | Baseline | Verdict |
|---|---|---|---|
| Start-up to healthy | 6.9 s, 7.6 s CPU | 6.5 s, 7.4 s CPU | Same |
| Idle | 0.98% of one core | 0.97% | Same |
| Memory idle / browser peak / after 3 browser rounds | 234 / 665 / 252 MiB | 204 / 634 / 222 MiB | **+30 MiB constant offset** (single run each; more code imported); stable across rounds: **no leak** |
| CPU per council tax request, sequential (A/B ×2) | 2014, 1940 ms | 2018, 1854 ms | Same |
| CPU per request, 4 concurrent (A/B ×2) | 2863, 2872 ms | 2930, 2869 ms | Same |
| Chromium start (scraper start to navigation), sequential / 4 concurrent | 872, 632 / 1082, 1124 ms | 878, 623 / 1112, 1154 ms | Same |
| Chromium launch-render-close cycle (10 rounds ×2, alternating) | ~170 ms launch, 880–890 ms container CPU | ~170 ms, 844–875 ms | Same (same browser build) |
| API `/api/core/health`, 3000 at 20 concurrent, alone (A/B ×3) | 1027 / 993 / 1046 req/s; p50 18.2 / 17.2 / 17.7 ms | 1057 / 1082 / 711 req/s; p50 16.8 / 16.6 / 25.0 ms | About +1 ms p50: the RR4 logging-privacy cost already measured (§C.15.15 section 5) |
| API during 8 browser jobs (A/B ×3), p95 | 32.0 / 34.1 / 33.8 ms | 36.4 / 37.1 / 65.2 ms | Same or better; browser load does not slow the API |
| CPU of the mixed phase (A/B ×3) | 32.3 / 31.8 / 30.0 s | 31.5 / 31.6 / 40.9 s | Same |
| Error handling | every browser request: HTTP 200 with the `error` field (CAT contract) | same | Same |
| Chromium left after load / Uvicorn workers | 0 / 2 | 0 / 2 | Same |
| `nginx -t` | OK | OK | – |
| Sentinel postcode in the app log / nginx log | **0 / 0** | 64 / 32 | **Fixed (RR4, nginx `noquery`)** |
| Request IDs in the app log | on 6,257 lines | none | **New (RR4)** |
| nginx lines with a query string | 0 of 6,038 | 32 | **Fixed** |
| `docker stop` (default 10 s) | 2.1 s, exit 0 | 1.8 s, exit 0 | Graceful in both |

`tools/job_stats.py` from the candidate image summarises the candidate's own log (6,065 timing records, 0 malformed): it works for post-replacement monitoring.

A first, non-interleaved run had shown the candidate using 40–60% more CPU on browser jobs and a slower API under browser load; the interleaved A/B runs above did not reproduce either (the candidate had run first, straight after its build). Recorded so the first figures are not quoted.

**Not tested (and why):** real scraping against live sites, paid Land Registry, PropertyData and IDU operations, the IDU login/OTP, the Business Gateway mTLS, S3 upload (no network and no credentials, by design); a real proxy file (none exists on the server either, S6); CAT connectivity (CAT is never touched); production traffic volume; the production `CHROMIUM_FLAGS`/`HEADLESS` values (set by Compose on the server; both images were measured the same way without them).

**6. Issues.** No defect in the candidate; no code or configuration change was needed or made. Documentation corrections: §C.15.16 (`CHROMIUM_FLAGS` comes from Compose, not the Dockerfile) and the PID 1 rule above. Remaining risks: S2 (host memory; the candidate adds about 30 MiB), S3 (log rotation, a separate decision), S6 (no proxy file), S5 (credentials baked into the old image; deletion and rotation are separate decisions), the server's image store type (decides which digest `docker images` shows), and 15–30 s of unavailability on port 3412 during the replacement.

**7. G5 replacement plan (NOT executed; needs the user's separate explicit approval).** Principle: the server's own Compose file and environment stay unchanged (ports, volumes, `env_file`, `environment:`, healthcheck, restart policy, `shm_size`, network); only the image the `scraper-tool-production` tag points to changes. Compose never builds (`--no-build`), so the tested image runs. Run in a quiet window agreed with CAT users. The user runs every step; Claude has no access.

*Step 0, read-only, just before:* re-run `scraper_readonly_checks.sh` (SHA-256 `022cf1b1…ec1e8f`); confirm the container still runs image `72c7bd3c65a9` and was started 2026-12-09, at least 3 GB free memory (`free -m`), and over 10 GB free disk.

*Step 1, transfer (laptop, WSL prompt; nothing changes on the server but two files in `/tmp`):*
```bash
cd ~/rc-build/artifacts && sha256sum -c scraper-tool_rc-20261225.tar.gz.sha256
scp scraper-tool_rc-20261225.tar.gz scraper-tool_rc-20261225.tar.gz.sha256 abdul@192.168.80.52:/tmp/
```
*Step 2, load (server; the running container is not affected):*
```bash
cd /tmp && sha256sum -c scraper-tool_rc-20261225.tar.gz.sha256
nice -n 19 gunzip -c scraper-tool_rc-20261225.tar.gz | sudo docker load
sudo docker image inspect scraper-tool:rc-20261225 --format '{{.Id}}'
```
Expected ID: `sha256:92f1c03c2048…dc84b` (classic image store) or `sha256:0c00606e228f…49118` (containerd store). Anything else: stop.

*Step 3, backups (no deletion):*
```bash
sudo docker tag scraper-tool-production:latest scraper-tool-production:pre-rc-20261225
mkdir -p ~/scraper-pre-rc-20261225 && chmod 700 ~/scraper-pre-rc-20261225
sudo docker cp scraper-tool-production:/var/log/nginx/access.log ~/scraper-pre-rc-20261225/nginx-access.log
sudo sh -c 'cp "$(docker inspect -f "{{.LogPath}}" scraper-tool-production)" /home/abdul/scraper-pre-rc-20261225/container-json.log'
sudo chown -R abdul: ~/scraper-pre-rc-20261225 && ls -l ~/scraper-pre-rc-20261225
```
The old image stays (tag `pre-rc-20261225`, ID `72c7bd3c65a9`). The two log copies hold personal data (query strings, pre-RR4 lines): folder mode 700; their retention is a separate decision. They are copied because Compose removes the old container, and with it its logs, when it recreates the service (part of what G5 approves).

*Step 4, replace (downtime starts):*
```bash
sudo docker tag scraper-tool:rc-20261225 scraper-tool-production:latest
cd ~/tax-scraper && sudo docker compose up -d --no-build --pull never scraper
```
Compose stops the old container (SIGTERM, up to 10 s; the app's 8 s grace), removes it and creates the new one with the same configuration and volumes. The server checkout is not built and not changed.

*Step 5, checks:*
```bash
sudo docker compose ps        # wait for "healthy" (start period 40 s)
curl -sf http://localhost:3412/api/core/health && echo API-OK
sudo docker inspect scraper-tool-production --format '{{.Image}} {{.State.StartedAt}} restarts={{.RestartCount}}'
bash /tmp/scraper_readonly_checks.sh scraper-tool-production ~/tax-scraper   # copy the script first, as before
sudo docker exec scraper-tool-production sh -c "grep -c '?' /var/log/nginx/access.log; awk '{print \$1}' /var/log/nginx/access.log | sort | uniq -c"
```
Expected: `API-OK`; image ID as in step 2; `nginx -t` OK; access-log format without query strings (0 lines with `?`); 2 Uvicorn workers; no Chromium while idle; requests from CAT (`192.168.80.53`) with status 200 once CAT next calls. A CAT-side smoke test with a free lookup (for example council tax) is the user's choice; Claude does not touch CAT.

*Step 6, rollback (about 20 s, if any check fails or CAT reports errors):*
```bash
sudo docker tag scraper-tool-production:pre-rc-20261225 scraper-tool-production:latest
cd ~/tax-scraper && sudo docker compose up -d --no-build --pull never scraper
```
The volumes are shared by both versions. The candidate adds files there (the lock directory under `output/`, owner records in IDU result files); the old code has no capacity control and reads only the keys it knows, so a rollback is expected to work, but **reading the candidate's files with the old code has not been tested**. Rolling back during a running IDU session may lose that session.

*Step 7, monitoring (first 24–48 h, read-only):* `sudo docker stats --no-stream scraper-tool-production`; `free -m` (swap is already full, S2); `memory.peak` and CPU through the read-only script; error counts and job timings with
```bash
sudo docker logs --since 24h scraper-tool-production 2>&1 | sudo docker exec -i scraper-tool-production python tools/job_stats.py
```
Compare with the server's pre-replacement figures (§C.15.16: idle 0.4–0.5% of one core, 669–724 MiB, peak 4.5 GiB).

*Afterwards, each a separate approval:* commit and push; `git pull` in the server checkout **without** `--build` (so the checkout matches the running code; never `docker compose up --build` for this release); deleting the old image or the log copies; credential rotation; Docker log rotation (S3).

---

## 0. Read this first

### 0.1 Implementation rules for future Claude sessions (binding)

- Read this document completely before making any changes.
- Inspect the relevant existing code before implementing each stage.
- Follow the agreed architecture rather than introducing a different design.
- Do not introduce Redis, Celery, microservices or additional servers unless explicitly approved.
- Do not remove existing browser scrapers.
- Keep browser and API search methods available.
- Preserve existing response formats and integrations.
- Do not make any changes to the CAT repository.
- Do not change CAT's integration or routing configuration without explicit approval.
- Work one **phase** at a time (§C.7). Inside a phase, do its steps in the stated order, with a checkpoint per step. Do not mix in work from another phase or unrelated fixes.
- Run each step's targeted tests while working. Run the full suite at the end of each phase, and before anything is handed over for deployment (§C.6).
- *Revised 2026-12-24 with the consolidation (§C.1). Previously: "Do not combine unrelated fixes into one stage. Implement one stage at a time. Run relevant tests after every stage."*
- Report changed files, test results, remaining risks and anything not completed.
- Stop and ask for approval if implementation requires a significant architectural change or additional infrastructure.

Standing project rules that also apply:

- **Never run a live paid search without asking first.** This covers IDU API `POST /reports`, PropertyData API calls, Land Registry Business Gateway orders, and the IDU browser login (it sends a real OTP email). Tests must use fakes or mocks.
- Secrets live only in `backend/.env` (git-ignored). Never print, log, commit, paste or copy secret values into chat, docs, tests or memory.
- Deploys are manual: `git pull` followed by `sudo docker compose up -d --build` in `~/tax-scraper` on the server. Claude does not deploy, restart or recreate containers. Each stage ends with code plus tests, and the user deploys.
- Do not commit or push unless the user asks.

### 0.2 Repository state when this guide was written

- Branch `master`, HEAD `cef7eae` ("Add PropertyData property valuation").
- **Uncommitted work exists and is part of the baseline.** Do not discard it.
  - Modified: `API_DOCUMENTATION.md`, `backend/.env.example`, `backend/app/scrapers/service.py`, `backend/app/urls.py`, `backend/scrapers/idu/otp_email.py`, `backend/scrapers/idu/otp_guard.py`, `backend/scrapers/idu/scraper.py`, `backend/scrapers/idu/session_keeper.py`, `frontend/src/App.jsx`, `frontend/vite.config.js`.
  - Untracked: `backend/scrapers/idu_api/` (IDU REST v1 integration), `backend/scrapers/rightmove/`, `backend/scrapers/idu/tests/test_login_guard.py`.
- Baseline tests (local Windows venv, Python 3.12.10, pytest 9.2.0, filelock 4.2.10), run from `backend/`:
  ```
  venv/Scripts/python.exe -m pytest -q -p no:cacheprovider scrapers tests
  ```
  Result: **310 passed, 19 subtests passed** (about 3.7 s). Tests are `unittest`-style, so `python -m unittest <module>` also works (e.g. `python -m unittest tests.test_landregistry_bg_service`).
- The commit running on the server is **unknown**. Ask the user before you rely on it.
- Library versions on the server are **unknown** (`backend/requirements.txt` pins only `playwright==1.44.0`). Local venv: uvicorn 0.54.0, fastapi 0.162.5, starlette 1.10.0, filelock 4.2.10. Every statement in this guide about Uvicorn internals (signal handling, shutdown order, worker logging) was checked against **uvicorn 0.54.0 only** (PR14).

### 0.3 Line numbers

Line numbers in this guide were correct when it was written. Code moves, so **always re-locate by searching for the quoted symbol or text**, not by line number alone.

### 0.4 Implementation prerequisites (inspection items)

Some decisions in this guide depend on facts that must be confirmed in the code (or with the user) **before** the stage that relies on them. They are marked **[PREREQ]** where they appear. The full list:

| ID | Prerequisite | Needed before | Status at writing |
|---|---|---|---|
| PR1 | Complete inventory of every Chromium launch path (Appendix A) re-verified by grep | Stage 7 | Inventory taken (Appendix A); re-run the grep before Stage 7 |
| PR2 | IDU browser session storage and the concurrency decision (§2.11) | Stage 8 | Inspected; **decision needs user approval** (Q1 in §11.3) |
| PR3 | Who calls `/scrapers/idu/start`, `/idu/submit-otp`, `/idu/result/{id}` (frontend only, or CAT too) | Stage 8 | Frontend calls all three (`frontend/src/App.jsx` 151, 177, 198). CAT usage **unknown**: ask the user |
| PR4 | Provider-specific concurrency limits for IDU API, PropertyData and LR Business Gateway (§2.4) | Stage 6 | Not documented in the repo. Default policy decided (Q8): the documented limit where one exists, else 8. Ask the user for any documented limits (Q2) |
| PR5 | What each async wrapper (Nationwide `NationwideScraper.__aenter__/__aexit__/scrape`, Rightmove `scrape`/`find_addresses`) does besides `run_in_executor` | Stage 7 | Inspected in the third review: Nationwide `__aenter__`/`__aexit__` do nothing and `scrape` only calls `run_in_executor(_executor, self._sync_scrape, query)`; Rightmove `scrape`/`find_addresses` only call `run_in_executor(_executor, scrape_sync / find_addresses_sync, …)`. Re-check before Stage 7 |
| PR6 | How supervisord/Docker stop the app (signal, `stopwaitsecs`, Docker stop timeout) and whether Chromium child processes are left orphaned when a worker dies | Stage 6 (lifecycle) | `supervisord.conf` sets no `stopwaitsecs` (supervisord default 10 s). Uvicorn 0.54.0 drains in-flight requests **before** the lifespan shutdown, with no timeout (§2.10, H1). Orphan behaviour **not verified** |
| PR7 | Per-scraper internal execution deadlines (how long each job can run in the worst case) | Stage 7–10 | Partly known (EIIR 45 s budget; LR waits up to 120 s per step). Measure with Stage 4 logs |
| PR8 | Per-job memory/CPU of a Chromium job | Stage 14, and every stage in §12 | **Not measured** (§3). Stage 15 (§12.5) is the measurement plan |
| PR9 | Per-scraper definition of a **complete** result (which fields must be present and valid for the result to count as complete; anything less must carry `error`) | Before writing that scraper's response tests (Stages 6–10) | **Written 2026-12-24: §C.12**, pending the user's review. EIIR's rule exists (commit `7f213db`: an error page never reads as a clear) |
| PR10 | Per-scraper browser cleanup on failure at each initialisation step (Playwright start, launch, context, page) | Stage 11f | Two leaks confirmed (P20); the other scrapers not yet inspected |
| PR11 | Artifact inventory: every file type the app writes, where it is stored, and whether CAT or the frontend may depend on its URL | Stage 11e (and before any deletion anywhere) | **Done 2026-12-24: §C.14** (Phase 4 checkpoint 7). CAT depends on the LR register PDFs, the local screenshot fallback, S3 evidence and (copies of) the IDU PDF and IDU/EIIR screenshots |
| PR12 | Whether a filter on the `uvicorn.access` logger set in `main.py` actually applies in each worker under `--workers 2` (Uvicorn configures logging itself) | Stage 1 | Inspected in uvicorn 0.54.0: each worker runs `config.configure_logging()` **before** it imports `main` (`uvicorn/_subprocess.py` `subprocess_started`), so a filter added at import survives. A `TestClient` test cannot prove it (TestClient does not go through Uvicorn, so no access records exist); see Stage 1 step 6 (M2). **Proven at runtime on Windows (2026-12-23)** with a real `--workers 2` subprocess (Stage 1 status block). **Linux run pending** (§11.6) |
| PR13 | Generation key for the configuration record (§2.12) | Stage 5 | **Revised (H2, approved):** the PID alone is not unique, because the record lives on the persistent `scraper_output` volume and a fresh container reuses the same PIDs. The key is now master PID + master start time + Linux boot ID (§2.12). Inspected in uvicorn 0.54.0: workers are `multiprocessing` *spawn* children of the master (`supervisors/multiprocess.py`), so `os.getppid()` is the master. Verify on Linux in Stage 5 |
| PR14 | Uvicorn version on the server, and that its worker signal handling matches 0.54.0 (`Server.capture_signals` installs `handle_exit` with `signal.signal` before the lifespan startup, restores the previous handlers on exit and re-raises captured signals) | Stage 6 (signal hook, §2.10) | Local 0.54.0 inspected. Server version **unknown** (unpinned). Ask the user to read it (`pip show uvicorn` in the container) before Stage 6 is deployed; Claude does not run commands on the server |
| PR15 | How CAT consumes the EIIR result, in particular `truncated` and `not_on_register` (H3) | Before any EIIR verdict/error-contract proposal (D23) | **Inspected read-only** in the local CAT checkout `case-assessment-tool` at `3049625e` (2026-12-21); the CAT version deployed is **not verified**. `eiir_findings` (`case_assesment/assessments/core/aml/findings.py`) never reads `truncated`, and a successful run with no `matched_records` raises no finding, so **a truncated `not_on_register` currently reads as a clear in CAT** (§2.6). CAT is not modified |
| PR16 | Which port CAT calls: 3412 (nginx, 300 s proxy timeout, nginx access log) or 7887 (Uvicorn directly; `docker-compose.yml` publishes both) | Stage 1 (logging), Stage 6+ (timeouts) | **Answered by read-only inspection (2026-12-23): 3412, through nginx.** Evidence: (1) CAT's `settings.py` sets `INTERNAL_API_BASE` with default `http://192.168.80.52:3412`; the prod template `deploy/prod/ENV_BACKEND_PROD.template` leaves it commented out (default applies); the local CAT `.env` does not set it. (2) Structural: CAT builds every call as `{INTERNAL_API_BASE}/api/scrapers/...` (`platform/scrapers.py`, `platform/land_registry.py`, `assessments/core/tasks.py`), and `settings.py` strips a trailing `/api` from the base first. The Scraper Tool serves its routes at `/scrapers/...` with no `/api` prefix (`urls.py` `APIRouter()`, `main.py` `include_router` without prefix); only nginx on 3412 maps `/api/` to them (`nginx.conf` `location /api/ { proxy_pass http://127.0.0.1:7887/; }`). A CAT pointed at 7887 would get 404 on every scraper call. (3) CAT's docs and code comments describe the scraper service "at `:3412`" (`platform/README.md`, `circuit_breaker.py`), and a CAT test fixture holds a real timeout message naming port 3412. **Not verified:** the deployed CAT `.env` (only the template and the local copy were read; any working override would still have to go through an nginx-style `/api/` mapping). Also found: CAT sends no `username`/`password` query parameters |
| PR17 | Whether LR BG `order()` should also refuse a repeated `message_id` (it has no duplicate check today), Q14 | Stage 11g | **Answered 2026-12-24 by the read-only CAT check; the user decided Q14: no.** `order()` stays unchanged |

### 0.5 Stage 0 baseline record (completed 2026-12-23)

Recorded by Claude, with no source, test, configuration or deployment file changed. Only this guide was edited.

| Item | Value |
|---|---|
| Branch | `master` |
| HEAD | `cef7eae98a22f9e8125a9bcc0bf160fa810572c9` (2026-12-09, "Add PropertyData property valuation (API, no browser)") |
| Modified (tracked) | `API_DOCUMENTATION.md`, `backend/.env.example`, `backend/app/scrapers/service.py`, `backend/app/urls.py`, `backend/scrapers/idu/otp_email.py`, `backend/scrapers/idu/otp_guard.py`, `backend/scrapers/idu/scraper.py`, `backend/scrapers/idu/session_keeper.py`, `frontend/src/App.jsx`, `frontend/vite.config.js` (10 files, 842 insertions, 220 deletions) |
| Untracked | `SCRAPER_PERFORMANCE_IMPLEMENTATION_GUIDE.md` (this guide), `backend/scrapers/idu/tests/test_login_guard.py`, `backend/scrapers/idu_api/`, `backend/scrapers/rightmove/` (20 files outside this guide) |
| Fingerprints of the preserved work | SHA-256 (first 16 hex) of `git diff`: `de507741b11feb91`; of the concatenated untracked files other than this guide, sorted by path: `b3f3a7c30ce9e567`. A later stage can recompute both to show the baseline work was not altered by accident (they change, correctly, once a stage edits one of those files) |
| Uncommitted work | Preserved, not committed, not stashed. **Whether to commit it before Stage 1 is the user's decision** (Stage 0 step 1) |
| Environment | Windows 11, local venv, Python 3.12.10, pytest 9.2.0 |
| Command (from `backend/`) | `PYTHONDONTWRITEBYTECODE=1 venv/Scripts/python.exe -m pytest -q -p no:cacheprovider -rfEs scrapers tests` |
| Collected | **310** |
| Passed | **310** (plus **19 subtests passed**) |
| Failed / errors | **0 / 0** |
| Skipped | **0** |
| Duration | 5.15 s |
| `git status` after the run | Identical to before the run |
| Deployed server commit | **Unknown, not verified.** Ask the user before relying on it |
| Server library versions | **Unknown** (PR14) |
| Live calls | None. No paid search, no IDU login, no OTP email, no network-dependent test |

---

## 1. Current system (as built)

### 1.1 Runtime topology (Measured from repo and server)

One Docker container, `scraper-tool-production` (`docker-compose.yml`), built from `Dockerfile`: a python:3.12-slim image with Playwright 1.44.0 (sync API) and Chromium. It runs under supervisord (`supervisord.conf`):

- **nginx** on port 3412 (`nginx.conf`) serves the frontend and proxies `/api/` to `127.0.0.1:7887`. `proxy_read_timeout 300s`, `proxy_connect_timeout 10s` (nginx.conf:13-21).
- **Uvicorn**: `uvicorn main:app --host 0.0.0.0 --port 7887 --workers 2` (supervisord.conf:25), i.e. **two separate Python processes**.
- **Xvfb**, used by headed browser modes.

Compose: `env_file ./backend/.env`, `shm_size 2gb`, `CHROMIUM_FLAGS=--no-sandbox --disable-dev-shm-usage`, `HEADLESS=true`. Volumes are `scraper_screenshots:/app/static/screenshots`, `scraper_chrome_profile:/app/chrome_profile`, `scraper_output:/app/output`, `scraper_downloads:/app/downloads` and `../lr-bg-certs:/app/certs:ro`. There are **no CPU/memory limits and no logging options**. The healthcheck runs `curl localhost:3412/`.

Compose publishes **both** `3412:3412` (nginx) and `7887:7887` (Uvicorn directly, `docker-compose.yml` 11-13). A caller using port 7887 bypasses nginx: its 300 s proxy timeout and its access log do not apply, and only Uvicorn's access log sees the request. Which port CAT uses was found by read-only inspection to be **3412, through nginx** (PR16, answered 2026-12-23; CAT's calls use an `/api/` prefix that only nginx maps). Wherever this guide says "nginx allows 300 s", that holds only for callers on 3412, which includes CAT; other callers on 7887 bypass nginx.

### 1.2 Request path today

```
CAT / frontend ──HTTP──> nginx :3412 ──/api/──> Uvicorn worker (1 of 2)
   → backend/app/urls.py   (all routes are `async def`; scraper_response() always returns HTTP 200, urls.py:22-24)
   → backend/app/scrapers/service.py run_* function
   → loop.run_in_executor(None, <sync Playwright job>)     ← shared DEFAULT ThreadPoolExecutor
        size = min(32, os.cpu_count()+4) per worker; Python 3.12 counts HOST CPUs
   → scraper launches a NEW Chromium per request, scrapes, screenshots, uploads to S3, closes
   → result dataclass .to_dict() → JSON 200 (errors are reported in the result's `error` field)
```

CAT detects failure by the `error` field, not by HTTP status. **This contract must not change.**

**HTTP 500 today (M1, decided: preserve).** `urls.py` has no exception handler. Scraper-internal failures that the scraper catches come back as HTTP 200 with `error`. But an exception that **escapes** the service function becomes FastAPI's plain **HTTP 500** "Internal Server Error". The service functions with an `except` branch that builds an error result are `run_lps_scraper` (`{"error", "results"}`), `run_landregistry_scraper` (`{"error", "traceback", "register_data", "title_plan_data"}`), `run_rightmove_addresses` (`{"postcode", "addresses", "error"}`), `run_idu_scraper` (`{"status", "error", "traceback"}`) and the `/idu/start` background worker (`{"status": "error", "message"}` in the result file). The others (taxman, council tax, Parkers, Mouseprice, Nationwide, Rightmove valuation, PropertyData, EIIR, child maintenance, LR BG order/poll, IDU API) have no such branch. Their scrapers usually catch their own errors (EIIR, IDU API and others never raise by design), but an unexpected exception gives HTTP 500. **That behaviour is preserved** (§2.6).

### 1.3 Problems this guide fixes

| # | Problem | Where |
|---|---|---|
| P1 | No global cap on concurrent Chromium instances: each worker can run up to `cpu_count+4` browser jobs, so up to ~16 or more Chromiums across 2 workers on a 4-vCPU shared host. | every `run_in_executor(None, …)` in service.py (161, 177, 203, 230, 317, 351, 422, 444, 451, 481, 576, 756, 797) |
| P2 | All workloads share one default executor. Slow or blocked jobs (IDU waiting on a lock or an OTP email) starve fast ones (EIIR). This already happened on 2026-11-13 (101 OTPs sent, EIIR starved of threads, nginx 300 s timeouts). | service.py `_run_idu_task` 57-77 holds `_idu_operation_lock` (55) **inside** a pool thread; incident notes in `backend/scrapers/idu/otp_guard.py` 138-143 |
| P3 | `/scrapers/idu/start` spawns an unbounded `threading.Thread` per request. | service.py `run_idu_scraper_start` 580-668 (thread at ~661) |
| P4 | IMAP has no socket timeout, so a stuck mail server blocks a thread forever. | `backend/scrapers/idu/otp_email.py` 161, 163 |
| P5 | Secrets and credentials in logs: the env dump in the LR service redacts only names containing PASSWORD/SECRET/KEY, so `OTP_EMAIL_PASS` is printed in clear (committed since 97bf50b). LR usernames are printed. | service.py ~401-419; `backend/scrapers/landregistry/scraper.py` 149, 154, 160-162 |
| P6 | `backend/.env` is baked into the Docker image (`.dockerignore` only excludes certs/keys). | `.dockerignore`, `Dockerfile` (`COPY backend/ ./`) |
| P7 | Evidence filenames are second-resolution timestamps, so two concurrent jobs can overwrite each other's screenshot (locally and in S3). | see §4 Stage 2 list |
| P8 | EIIR's 45 s page budget starts at thread start, not request arrival. Queue time is therefore invisible, and the CAT 60 s timeout can expire first. | `backend/scrapers/eiir/scraper.py` 39, 103; CAT timeout noted at 36, 51 |
| P9 | Land Registry portal uses one HMLR account and auto-clicks `pkmsdisplace` (it displaces the other session), so two concurrent LR portal jobs kick each other out. Only a process-local guard exists today. | `backend/scrapers/landregistry/scraper.py` 429-431 |
| P10 | Disk leaks: child-maintenance creates a persistent profile `run_{ts}` per run and never deletes it. Debug files accumulate. Writes are non-atomic. | `backend/scrapers/child_maintenance/scraper.py` 228-242; service.py 87-90; `backend/scrapers/idu/session.py` 12-28 |
| P11 | No request/job timing or queue metrics, so capacity cannot be measured. | `backend/main.py` |
| P12 | Many fixed `wait_for_timeout` sleeps (LR ~25, taxman ~13, IDU several) inflate job duration and so the time each browser slot is held. | per scraper |
| P13 | IDU API creates a new HTTP session per search. | `backend/scrapers/idu_api/service.py` 131 (`client = client or IDUApiClient(config)`, which calls `_new_session()` in `client.py` 87-94) |
| P14 | IDU browser jobs in **both** Uvicorn workers share one storage-state file. Today up to 2 IDU browser jobs (1 per worker) can use it at once. A job that finds the session invalid **deletes the shared file outside the login lock**, and the login flow auto-accepts TraceSmart's "concurrent-session" conflict page, which can displace the other worker's in-flight session. `save_session` is non-atomic, so a concurrent `load_session` can read a half-written file, treat it as missing, and start a new login (an OTP). See §2.11. | `scrapers/idu/scraper.py` 33-35 (`_DEFAULT_SESSION_FILE`), 85-94 (delete outside lock), 307-314 (conflict page accept); `scrapers/idu/session.py` 12-28 |
| P15 | `/idu/start` writes `{"status": "processing"}` from inside the background thread, not before returning `session_id`. If a poll arrives first, `/idu/result/{id}` answers `{"status": "error", "message": "Session not found"}` and the frontend stops polling and shows an error. Today the window is milliseconds; once jobs queue for capacity it would be up to the queue timeout. | service.py 630-633, 678-687; `frontend/src/App.jsx` 162-166 |
| P16 | Unbounded waiting: nothing caps how many requests may be waiting for capacity, so a burst creates an unlimited number of waiting coroutines (and, for `/idu/start`, background jobs). | design gap in §2 (original version) |
| P17 | No application lifecycle handling: no FastAPI lifespan, no executor shutdown, no handling of in-flight jobs or pending `/idu/start` sessions on worker stop. | `backend/main.py` (no lifespan/shutdown hooks) |
| P18 | IDU OTP state file (`idu_otp_state.json`) is written non-atomically, while `login_blocked()` reads it **outside** the login lock. A torn read is treated as "no state", which would let a login start during the failure cooldown. | `scrapers/idu/otp_guard.py` 85-98, 189-198 |
| P19 | Credentials can reach logs **outside the application's own logging**. `/scrapers/landregistry` and `/scrapers/idu` accept `username` and `password` as query parameters. Uvicorn's access log (on by default; nothing turns it off) writes the full path **including the query string** to stdout, i.e. the container logs. nginx's default access log also records the request line with its query string. Images built before Stage 1 also contain `backend/.env` (P6). | `app/urls.py` 213-214, 305-306; `supervisord.conf` (no `--no-access-log`); `nginx.conf` (no `log_format`/`access_log` override) |
| P20 | Browser resources leak when a scraper **constructor** fails. `ListenToTaxmanScraper.__init__` and `IDUScraper.__init__` start Playwright and launch Chromium inside `__init__`; if the launch or context/page creation raises, the object is never constructed, so `close()` / `__exit__` never runs and the Playwright driver (and possibly Chromium) is left running. | `scrapers/listentotaxman.py` 183-198 (used via `with ListenToTaxmanScraper(...)`, service.py 158); `scrapers/idu/scraper.py` 65-77 (constructed in `_run_idu_task`, service.py 73, before its `try`) |
| P21 | `/idu/start` result cleanup is age-only. `_cleanup_old_sessions` deletes **any** result file whose mtime is older than 1 h, whatever its status, and runs on every poll and every start in both workers. It does not check whether the job is still running, and a poll that arrives after deletion gets "Session not found", which the frontend shows as an error. | service.py 99-108, 632, 682 |
| P22 | **Parkers jobs share one persistent browser profile** (`chrome_profile/parkers/default`) and every job deletes Chromium's `SingletonLock`/`SingletonCookie`/`SingletonSocket` before launching. Two concurrent Parkers jobs (in one worker or across both) therefore run two Chromiums on one profile, risking a corrupted cookie database and profile. Pre-existing; the global browser cap alone would still allow 4 at once. | `scrapers/parkers/scraper.py` 86-104 (`_cleanup_profile`, `valuate_by_reg`), 139-144 |
| P23 | **LR BG duplicate-order protection is weaker than it looks.** `order()` writes an `in_progress` marker but **never checks it** before ordering. `poll()` checks the stored result for an EPD reply and then writes `in_progress`, but the check and the mark are two separate steps, not atomic across workers: two concurrent EPD polls for the same base id can both pass the check and both place the paid OC1 order. Pre-existing. | `scrapers/landregistry_bg/service.py` 381-408 (`order`), 455-484 (`poll`, check at 474-477, mark at 478-479) |
| P24 | **EIIR returns a truncated "clear".** When the 45 s page budget stops pagination before the last page, the result has `truncated: true`, `verdict: "not_on_register"`, `in_iva: false` and **no `error`**. This is the documented contract (`eiir/models.py` 49-54: "a not_on_register verdict is then only as good as the pages read"), and the inspected CAT consumer does not read `truncated` (PR15), so CAT treats it as a clear. Pre-existing. | `scrapers/eiir/scraper.py` 156-161, 347-362; `scrapers/eiir/models.py` 49-54 |
| P25 | **Uvicorn drains in-flight requests before the app's shutdown runs.** In uvicorn 0.54.0, `Server.shutdown` closes the listeners, waits for every open connection and request task to finish (no timeout unless `--timeout-graceful-shutdown` is set), and only then runs the lifespan shutdown. A request waiting for capacity or running a browser job keeps the lifespan shutdown from starting, while supervisord and Docker send SIGKILL after 10 s. | `uvicorn/server.py` 281-326 (`shutdown`, `_wait_tasks_to_complete`) |

---

## 2. Final agreed architecture

### 2.1 Principles

1. **Same deployment shape.** One container, nginx, supervisord, 2 Uvicorn workers. No Redis, Celery, broker, new container or new server.
2. **Two kinds of work, two pools:**
   - **Browser jobs** launch Chromium (Playwright). They are CPU- and RAM-heavy and limited **globally across both Uvicorn processes**.
   - **API jobs** are HTTP-only (IDU REST API, PropertyData API, LR Business Gateway SOAP). They are light and limited **per worker**, and must never wait behind browser jobs.
3. **Admission before execution.** A job gets its permits (scraper-specific limit, then global slot) *before* it is submitted to a thread. Threads are never parked waiting on locks.
4. **Bounded waiting.** If no permit becomes free within the queue timeout, the request returns the scraper's normal result shape with `error` set to a clear "busy, retry" message. HTTP stays 200.
5. **Crash-safe.** Global slots are OS file locks, so the kernel releases them when a process dies. There are no stale slots and nothing to clean up.
6. **Nothing changes for callers.** Same routes, parameters, response JSON and status codes. In particular an unexpected exception from a job is re-raised unchanged by `run_browser_job`/`run_api_job`, so it reaches the service function exactly as today (HTTP 500 where the function has no `except` branch, M1). Only `CapacityBusy` is converted, into the route's busy result with HTTP 200. Browser and API methods both remain (`/scrapers/idu?method=scraper|api`, `/scrapers/landregistry?method=portal|gateway`).
7. **Bounded waiting capacity.** Not only the wait *time* but the *number* of waiters is capped, per worker and per pool. A request that arrives when the waiting room is full gets the busy result at once. This bounds memory, coroutines, background tasks and held connections under a burst (§2.5, `*_MAX_WAITING_*`).
8. **A slot is owned by the running work, not by the request.** Permits are released only when the executor thread that does the work has finished, never when the HTTP request (or an awaiting coroutine) is cancelled or times out (§2.9).
9. **Queue timeout ≠ execution deadline.** The queue timeout only bounds admission. How long a job may run is a separate, per-scraper deadline enforced inside the scraper; a Python thread cannot be killed from outside (§2.8). Every route records its arrival time and logs its total duration, but a **total** deadline (queue + run) is only *enforced* on routes whose scraper accepts a deadline; §2.8 lists which routes those are. All other routes still rely on their existing scraper-level timeouts.
10. **Clean lifecycle.** Each worker starts its pools in the FastAPI lifespan, marks itself as stopping **the moment it receives a stop signal** (before Uvicorn drains requests, H1), refuses new work when stopping, and shuts its executors down in a defined way (§2.10).
11. **Complete or error, never in between.** A result is either complete by that scraper's definition (PR9) or carries a non-empty `error` in its existing shape. A busy result, a crash caught by the scraper, or a partial extraction must never be returned as a complete result. No new response keys and no new HTTP status codes. **Exception (H3, decided):** EIIR's existing *truncated* result (`truncated: true` with `not_on_register` and no `error`, P24) is today's documented contract and is **kept as it is** for now. It is a known limitation, not a safe clear (§2.6, Stage 10, D23). The busy result and an exhausted budget before the first results page **always** carry `error`.
12. **Validated configuration, never unlimited.** Every concurrency setting is validated at startup; an invalid value logs a clear configuration error and falls back to a safe, bounded default. If the two workers disagree on a pool's settings, only that pool refuses work; other pools keep running (§2.12).

### 2.2 Target request flow

```
CAT / frontend
   │  HTTP (unchanged routes, params, JSON shape, status 200)
   ▼
nginx :3412  (unchanged; proxy_read_timeout 300s)
   ▼
Uvicorn worker A or B  (2 processes, unchanged)
   ▼
backend/app/urls.py  (unchanged signatures)
   ▼
backend/app/scrapers/service.py  run_* function
   │
   ├── API job ──► run_api_job(name, fn, provider_pool=…)     [NEW, concurrency module]
   │                 0. waiting-room check: if this worker already has API_MAX_WAITING
   │                    API requests waiting → busy at once (no coroutine parks)
   │                 1. provider pool (if any), GLOBAL across both workers:
   │                      IDU API → IDU_API_MAX_GLOBAL, PropertyData → PROPERTYDATA_MAX_GLOBAL,
   │                      LR BG   → LR_BG_MAX_GLOBAL
   │                 2. per-worker API permit (API_MAX_PER_WORKER; 2 workers ⇒ up to 2× in total)
   │                    — both steps share ONE deadline (API_QUEUE_TIMEOUT)
   │                 3. submit to API_EXECUTOR (per worker, size API_MAX_PER_WORKER)
   │                 4. release worker permit, then provider slot, from the Future's done-callback
   │
   └── Browser job ─► run_browser_job(name, fn, local_pool=…, extra_pool=…)  [NEW, concurrency module]
                     0. waiting-room check: if this worker already has BROWSER_MAX_WAITING
                        browser requests waiting → busy at once
                     1. scraper-specific limiter (if any):
                          IDU browser → decision pending (§2.11): global file pool of 1
                                        (recommended) or per-worker local pool of 1
                          LR portal   → global file slot pool of size 1
                          Parkers     → global file slot pool of size 1 (shared profile, H4)
                     2. global browser slot: one of N file locks (N = BROWSER_MAX_GLOBAL),
                        shared by both workers
                        — steps 1–2 share ONE deadline (BROWSER_QUEUE_TIMEOUT,
                          or EIIR_QUEUE_TIMEOUT for EIIR)
                     3. submit to BROWSER_EXECUTOR (per worker, size N)
                     4. release global slot, then limiter, from the Future's done-callback
                        (so a cancelled request never frees a slot while Chromium still runs)
                     5. the job itself enforces its own execution deadline (§2.8)
   ▼
result.to_dict()  →  scraper_response()  →  JSON 200
Busy/timeout     →  same result shape with `error` = "Service busy: … please retry"  →  JSON 200
Worker stopping  →  same busy shape (§2.10)                                         →  JSON 200
Unexpected job exception → re-raised unchanged → today's behaviour (HTTP 500 where the
                   service function has no `except` branch; its error result where it has one)  (M1)
```

### 2.3 Browser worker pool

- **`BROWSER_EXECUTOR`**: one `ThreadPoolExecutor` per Uvicorn process, `max_workers = SCRAPER_BROWSER_MAX_GLOBAL` (a single worker may legitimately hold every global slot). Thread name prefix `browser`.
- **Global browser slots**: `SCRAPER_BROWSER_MAX_GLOBAL` lock files `browser_slot_0.lock … browser_slot_{N-1}.lock` in `SCRAPER_LOCK_DIR`. Acquire means trying each file with a **non-blocking exclusive lock**:
  - Linux (production): `fcntl.flock(fd, LOCK_EX | LOCK_NB)`. flock is per open file description, so it works between threads of one process and between the two Uvicorn processes. The kernel releases it when the fd closes or the process dies.
  - Windows (local dev): `msvcrt.locking(fd, LK_NBLCK, 1)` on byte 0. This is also cross-process, and released when the handle closes. *Corrected (L2):* do **not** write a byte into the lock file to make it "at least 1 byte long". Windows byte-range locks are mandatory, so writing to a file whose byte 0 another worker has locked fails, and the pool would then fail closed. Windows allows locking a range beyond the end of the file, so an empty lock file is fine.
  - Use these OS primitives directly, not the `filelock` package. Its re-entrancy and singleton behaviour varies by version, and the server's filelock version is unknown.
  - **Where the primitives live:** the low-level lock helpers (non-blocking exclusive lock and unlock on an fd for both platforms, plus the striped per-path lock of Stage 8/11b) go in one small module, proposed `backend/scrapers/common/locks.py`, next to `atomic.py`. `app/core/concurrency.py` builds its pools on it, and code in `scrapers/` that needs a per-path lock (LR BG, Stage 11g) can import it without depending on the app's executors. This is a file-placement detail, not a new mechanism.
- **File-lock requirements (binding):**
  - **Linux:** use `fcntl.flock` only. **Do not use `fcntl.lockf` / `fcntl.fcntl` (POSIX record locks)**: they are owned by the *process*, so two threads of one worker would not exclude each other, and closing *any* fd for the file drops every lock the process holds on it. Each `try_acquire` must do its own `os.open` (a new open file description); never share or `dup` a slot fd between slots.
  - **Windows:** `msvcrt.locking` locks a byte range starting at the **current file position**. `os.lseek(fd, 0, SEEK_SET)` before `LK_NBLCK` and again before `LK_UNLCK`, and always unlock through the same fd. Windows locks are per handle, so two handles in one process exclude each other (works between threads). When a process dies, Windows releases its locks, but not necessarily instantly: tests must allow a short retry window (e.g. up to 2 s) rather than assert immediate release.
  - **Non-inheritable fds:** slot fds must not be inherited by child processes (Playwright driver, Chromium). Python creates fds non-inheritable by default (PEP 446); keep it that way (never `os.set_inheritable(fd, True)`), and add a test. An inherited flock fd held by an orphaned Chromium would keep a slot locked after the worker died.
  - **No fork while holding slots.** Uvicorn starts workers before any request, so no slot is held at fork/spawn time; do not acquire slots at import time.
  - **Lock directory:** must be on a local filesystem seen by both workers (the container filesystem or a local Docker volume). Network filesystems (NFS/SMB) are not supported. At startup (lifespan, §2.10) the worker creates the directory, **creates every slot lock file of every pool** (`os.open(..., O_RDWR | O_CREAT, 0o660)`, then close; creating an existing file is harmless), checks that it can open them read-write, and verifies that it can lock a probe file. If it cannot, it **logs an error and refuses jobs for the affected pool(s) with a clear error** rather than running uncapped (fail closed, loudly). Other pools that passed the check keep working.
  - **Same settings in both workers:** see §2.12 (configuration record). A worker whose slot count differs from the other worker's would otherwise lock a different set of files and silently raise the effective cap.
  - Lock files are never deleted (deleting a lock file while another process has it open would let a third process lock a *new* file of the same name).
- If every slot is taken, `await asyncio.sleep(0.25–0.5 s + small random jitter)` and retry until the deadline. Waiting happens in the event loop and never holds a thread.
- Fairness is best-effort (not FIFO). That is acceptable at this scale. Document it in code.
- **Async scrapers with their own executor** (Nationwide `scrapers/nationwide/scraper.py` 24/81, Rightmove `scrapers/rightmove/scraper.py` 71/271/275). *Corrected after review.* Wrapping `await scraper.scrape()` in an async context manager is **not safe**: if the request is cancelled, the context manager exits and frees the slot while the scraper's own executor thread keeps running Chromium. Instead, the service route calls the scraper's **synchronous entry point** through `run_browser_job`, so the slot is tied to the thread that does the work:
  - Nationwide: `NationwideScraper._sync_scrape(query)` (or a new public sync wrapper, if calling a private method is not acceptable).
  - Rightmove: `RightmoveScraper.scrape_sync(address, postcode)` and `find_addresses_sync(postcode)`.
  - Their internal executors **stay in the code** (nothing is removed), but the service routes no longer go through them. **[PREREQ PR5]** Before switching, inspect what the async wrappers and `__aenter__/__aexit__` do besides `run_in_executor` and do the same inside the sync job function, so results are identical.
  - `browser_slot()` (async context manager) is kept only for code paths where the browser work runs **on the event loop itself** (none exist today). It must never wrap an `await` that delegates to another thread.
- **Constructors that launch Chromium** (e.g. `ListenToTaxmanScraper.__init__` via `sync_playwright().start()` at `listentotaxman.py` 183-184, `IDUScraper.__init__` 65-70) must be constructed **inside** the job function, so the launch happens under the slot. This is already the case in service.py today; keep it so.
- PropertyData: the valuation API call runs as an **API job**. Only `render_evidence` (which launches Chromium, `scrapers/propertydata/evidence.py` 110-135) runs as a **browser job**. Split the current `_run_sync` (service.py 304-318) into these two steps.
- Every Chromium launch path is listed in **Appendix A**. A path that is not in a slot is a bug.
- **Shared browser profiles need a scraper limiter (H4, decided).** A scraper whose jobs share one persistent profile directory must never run twice at once, whatever the global cap. Parkers is the only such scraper found (P22): it gets `PARKERS_SLOTS = FileSlotPool("parkers", PARKERS_MAX_GLOBAL=1, lock_dir)`, passed as `extra_pool` in Stage 7, the same pattern as the LR portal. Its profile and its `_cleanup_profile` behaviour are not changed. (LR portal: `PROFILE_DIR` is created but not used to launch; child maintenance: a unique per-run profile; Rightmove: a storage-state file, see 11b.) Any new scraper that uses `launch_persistent_context` on a fixed directory must get the same treatment.

### 2.4 API worker pool

- **`API_EXECUTOR`**: one `ThreadPoolExecutor` per Uvicorn process, `max_workers = SCRAPER_API_MAX_PER_WORKER` (default 4). Thread name prefix `api`.
- A per-worker API permit pool of size `SCRAPER_API_MAX_PER_WORKER` with bounded wait `SCRAPER_API_QUEUE_TIMEOUT`.
- **Totals across the container:** the API limit is *per worker*. With 2 Uvicorn workers, `SCRAPER_API_MAX_PER_WORKER=4` means **up to 8 concurrent API jobs** in the container (and up to 8 API threads). This is intentional (API jobs are light) but must not be read as a container-wide cap of 4.
- **Provider-specific limits (global, cross-process).** Because the per-worker limit doubles across workers, each paid/rate-limited provider also gets its own **global** `FileSlotPool` (same implementation as browser slots), acquired **before** the per-worker API permit, under the same deadline:

  | Pool | Env var | Default (decided, Q8) | Covers |
  |---|---|---|---|
  | `IDU_API_SLOTS` | `IDU_API_MAX_GLOBAL` | the provider's documented limit if there is one, else **8** | `run_idu_api_search` |
  | `PROPERTYDATA_SLOTS` | `PROPERTYDATA_MAX_GLOBAL` | the provider's documented limit if there is one, else **8** | PropertyData API step |
  | `LR_BG_SLOTS` | `LR_BG_MAX_GLOBAL` | the provider's documented limit if there is one, else **8** | `run_landregistry_bg` and `run_landregistry_bg_poll` |

  **Decided (Q8):** keep a separate pool per provider. Where the provider documents a concurrency limit, the default is set to stay within it; where it does not, the default is **8**, which matches today's maximum total API concurrency across the two workers (4 per worker × 2), so the pools add no new restriction until a limit is known. All three values are configurable through their env vars. **[PREREQ PR4]** No provider limit is documented in the repo; before Stage 6, ask the user for any documented limits and record the source next to the default in `.env.example`. The provider pool only limits concurrency; rate-limit responses (429 / PropertyData X14, X20) stay handled by the existing clients.
- Used by: IDU API (`run_idu_api_search`, service.py 788-797), PropertyData API step, LR Business Gateway order and poll (`run_landregistry_bg`, `run_landregistry_bg_poll`, service.py 440-451).
- **Paid-API safety lives in the existing clients and must be preserved.** IDU API retries only when the request never reached the server, or on 429 (`scrapers/idu_api/client.py` 197-269). PropertyData retries on 429/503 (X14/X20) after `Retry-After` (`scrapers/propertydata/client.py` 11, 137). The pool adds limits only, never retries.
- **LR BG duplicate orders (corrected, M7).** The earlier text said LR BG "stores `in_progress` per message_id to prevent duplicate orders". That overstated it (P23). `order()` writes an `in_progress` marker but **does not check** it. `poll()` does check the stored result before an EPD poll that could order the OC1 copy, but its check and its `in_progress` mark are not atomic across the two workers. The provider pool (`LR_BG_MAX_GLOBAL`, default 8) does not prevent this. **Decided:** make the `poll()` check-and-mark atomic under the per-path lock. That is a separately approved **code change to the LR BG ordering workflow** (Stage 11g), not a documentation fix. Whether `order()` should also refuse a repeated `message_id` is open (Q14, PR17).
- **Thread-safety of HTTP sessions:** API_EXECUTOR threads run concurrently, so any reused `requests.Session` must be thread-local (Stage 12). The IDU API OAuth token cache is already process-wide and lock-protected (`scrapers/idu_api/provider.py` 44-65); keep it.

### 2.5 Concurrency control: limits and defaults

| Setting (env var, NEW) | Default | Scope | Meaning |
|---|---|---|---|
| `SCRAPER_BROWSER_MAX_GLOBAL` | 4 | both workers | Max concurrent Chromium jobs in the container |
| `SCRAPER_BROWSER_QUEUE_TIMEOUT` | 60 (s) | per request | Max wait for a browser slot before "busy" |
| `EIIR_QUEUE_TIMEOUT` | 20 (s) (10 before 2026-12-29) | per request | EIIR's shorter wait (CAT times out at 60 s) |
| `SCRAPER_API_MAX_PER_WORKER` | 4 | per worker | Max concurrent API jobs per worker |
| `SCRAPER_API_QUEUE_TIMEOUT` | 30 (s) | per request | Max wait for an API permit |
| `IDU_BROWSER_MAX_GLOBAL` | 1 | both workers | **Recommended** IDU browser limit (§2.11). Used if the user approves the global option (Q1) |
| `IDU_BROWSER_MAX_PER_WORKER` | 1 | per worker | Today's one-IDU-browser-per-worker behaviour. Used only if the user chooses to keep the shared session across workers (§2.11 option B) |
| `IDU_QUEUE_TIMEOUT` | 60 (s) | per request | IDU's own queue wait (IDU runs are long; see §2.8). Same as the browser default until measured |
| `LR_PORTAL_MAX_GLOBAL` | 1 | both workers | One LR portal session at a time (single HMLR account; `pkmsdisplace`) |
| `PARKERS_MAX_GLOBAL` | 1 | both workers | One Parkers job at a time (shared persistent profile, P22, H4). Valid range 1..1: a larger value is a configuration error and falls back to 1, because the profile cannot be shared |
| `PROPERTYDATA_EVIDENCE_QUEUE_TIMEOUT` | 10 (s) | per request | Wait for a browser slot for the PropertyData evidence screenshot only (M5). Short because the evidence is optional and the frontend gives the whole request 90 s |
| `IDU_API_MAX_GLOBAL` | documented provider limit, else 8 (Q8) | both workers | Concurrent IDU API searches container-wide |
| `PROPERTYDATA_MAX_GLOBAL` | documented provider limit, else 8 (Q8) | both workers | Concurrent PropertyData API calls container-wide |
| `LR_BG_MAX_GLOBAL` | documented provider limit, else 8 (Q8) | both workers | Concurrent LR Business Gateway orders + polls container-wide |
| `IDU_RESULT_RETENTION_SECONDS` | 3600 (s) | container | How long a **finished** `/idu/start` result file is kept after it finished (today's 1 h, unchanged); see §2.11 and Stage 8 |
| `IDU_RESULT_ORPHAN_SECONDS` | 1800 (s) | container | Fallback age after which a `processing` result is treated as orphaned when its owner's liveness cannot be determined (§2.11, M6). Must exceed the worst-case `/idu/start` job (queue + login + OTP + search); confirm against PR7 before Stage 8 |
| `SCRAPER_STATS_LOG_SECONDS` | 60 (s) | per worker | Interval of the lightweight stats log line (Stage 4); 0 disables it |
| `SCRAPER_BROWSER_MAX_WAITING_PER_WORKER` | 8 | per worker | Max browser requests waiting for capacity in one worker (16 across 2 workers). Beyond this, busy at once |
| `SCRAPER_API_MAX_WAITING_PER_WORKER` | 16 | per worker | Max API requests waiting in one worker (32 across 2 workers) |
| `IDU_START_MAX_PENDING_PER_WORKER` | 4 | per worker | Max `/idu/start` background jobs (waiting + running) in one worker. Value 4 decided (Q5, 2026-12-24); whether it counts waiting only or waiting + running is open (Q5) |
| `SCRAPER_JOB_WARN_SECONDS` | 180 (s) | per job | Log a warning (no kill) when a job has run longer than this; it still holds its slot (§2.8) |
| `SCRAPER_SHUTDOWN_GRACE_SECONDS` | 8 (s) | per worker | How long the lifespan shutdown waits for running jobs before giving up (§2.10). Must stay below supervisord's stop timeout. **Note (H1):** this period starts only after Uvicorn has drained in-flight requests, so in production it may never be reached before SIGKILL (§2.10) |
| `SCRAPER_LOCK_DIR` | `output/locks` (resolved like `otp_guard._SESSIONS_DIR`, relative to the backend package root) | container | Where slot lock files live; both workers must see the same directory |

- Read each value once at startup and **validate** it (§2.12): parse failures, negative values, zero where zero is not allowed (every capacity, every timeout) and values above the documented maximum are **configuration errors**. Each one is logged at ERROR level with the variable name, the rejected value (these are not secrets) and the default used instead; the setting then takes its **safe, bounded default from this table**. Never fall back to "unlimited" and never crash the application (Q9). `*_MAX_WAITING_*` accept 0 (meaning "never wait: busy unless a slot is free now"). Add all of them to `backend/.env.example` with comments, valid ranges and the default. Do not edit `backend/.env`.
- The waiting-room limits are **per worker** because waiting happens in each worker's event loop; they bound that worker's memory and coroutines. They are counted with a plain integer on the event-loop thread (no lock needed; only the loop touches it), incremented before the first acquire attempt and decremented in a `finally` when the wait ends (admitted, busy, or cancelled).
- *Clarified (L7):* the **running** counts (slots held per pool, used by `stats()` and the shutdown wait) are different. They are decremented by `Slot.release()`, which runs in executor done-callbacks on worker threads, so they **must** be protected by a `threading.Lock` (the same lock as the pool's held-slot bookkeeping), never kept as a loop-only integer.
- **Acquire order is fixed:** scraper-specific limiter (or provider pool), then global browser slot (or per-worker API permit), then executor. Release in reverse. This order prevents deadlock: an IDU, LR, Parkers or provider-limited job waiting on its own limiter never holds a global slot or an API permit.
- Existing locks stay as inner safety nets. Do not remove them:
  - `_idu_operation_lock` (service.py 55). With the IDU limiter (§2.11) in front it no longer contends in normal flow. It is also used by `session_keeper.py`, which is currently disabled.
  - `otp_guard.idu_login_lock()`: cross-process FileLock, 180 s timeout (otp_guard.py 67-82). It serialises IDU logins across workers. Keep it, together with the OTP send cooldown (90 s, otp_guard.py 62) and the login-failure cooldown (900 s, otp_guard.py 155).
- **Timeout budget**: queue wait plus job run must stay under the caller's timeout. nginx allows 300 s (callers on port 3412 only, §1.1). Frontend `frontend/src/App.jsx` uses 90–300 s per scraper (default 120 s). CAT waits 60 s for EIIR. Hence `BROWSER_QUEUE_TIMEOUT` is 60 s and `EIIR_QUEUE_TIMEOUT` is 10 s. The queue timeout is **only** the admission bound; the run time is bounded separately (see §2.8). Accepted risk: on routes where the frontend allows 120 s (council tax, Parkers, Nationwide, LPS, Mouseprice, LR portal, child maintenance), a full 60 s queue wait leaves about 60 s to run.
- **PropertyData (M5):** the request runs an API wait (up to `SCRAPER_API_QUEUE_TIMEOUT`, 30 s), the paid API call, then a browser wait for the evidence screenshot. With the default 60 s browser queue this could pass the frontend's 90 s before the valuation is returned, after it was already paid for. So the evidence step uses its own `PROPERTYDATA_EVIDENCE_QUEUE_TIMEOUT` (default 10 s); on busy the valuation is returned without a screenshot (§2.6).

### 2.6 Result processing and response flow

- Successful jobs: unchanged (`result.to_dict()` and then `scraper_response`).
- Busy (no permit within the timeout, waiting room full, stopping, lock directory unusable): return **that route's existing error-shaped result** with HTTP 200. *Corrected (M1):* most service functions have **no** `except` branch to copy (§1.2), so the busy result is built explicitly per route. Every result dataclass below was checked to be constructible with only keyword fields (third review): the ones with required fields are noted.

  | Route / service function | Busy result (keys and types as today; only `error` set, plus any field noted) |
  |---|---|
  | taxman `run_tax_scraper` | `TaxResult(config=asdict(<the request's ScrapeConfig>), scraped_at=<now, same format>, url=ListenToTaxmanScraper.URL, error=msg).to_dict()`. `config` (a dict), `scraped_at` and `url` are required, built as in `listentotaxman.py` 224-228 |
  | council tax `run_counciltax_scraper` | `CouncilTaxResult(postcode=postcode, scraped_at=<now>, error=msg).to_dict()` (both required) |
  | Parkers `run_parkers_scraper` | `ParkersResult(error=msg).to_dict()` |
  | Mouseprice `run_mouseprice_scraper` | the plain dict that `scrape_postcode` returns on failure (inspect `scrapers/mouseprice_scraper.py` 596+ in Stage 7 and copy its exact keys) |
  | Nationwide `run_nationwide_scraper` | `NationwideResult(scraped_at=<now>, error=msg).to_dict()` |
  | Rightmove `run_rightmove_scraper` | `RightmoveResult(scraped_at=<now>, query_address=address, postcode=postcode, error=msg).to_dict()` |
  | Rightmove `run_rightmove_addresses` | `{"postcode": postcode, "addresses": [], "error": msg}` (its existing `except` shape) |
  | PropertyData API step | `PropertyValuation(error=msg).to_dict()`; evidence step: see the PropertyData bullet below (never an error) |
  | LPS `run_lps_scraper` | `{"error": msg, "results": []}` (its existing `except` shape) |
  | LR portal `run_landregistry_scraper` | `{"error": msg, "traceback": "", "register_data": {}, "title_plan_data": {}}` (its existing `except` shape, `traceback` empty) |
  | LR BG `run_landregistry_bg` / `_poll` | `_fail(_empty_result(customer_reference), <code>, msg)` with the existing helpers in `scrapers/landregistry_bg/service.py` (61-77). Existing codes: `config`, `fault`, `invalid`, `multiple_titles`, `no_document`, `no_title`, `rejected`, `transport`, `unexpected`, `wrong_document`. Choose in Stage 6 (with the user, after a read-only check of how CAT reads `code`) a code that tells the caller **nothing was sent to HMLR**, and never `in_progress`. **Corrected 2026-12-24 (§C.13): use `unreachable` with `stage: ""`, which CAT reads as "nothing bought". The earlier example, `transport`, is unsafe: CAT can read it as FAILED or UNKNOWN.** A busy request writes **nothing** to the stored result, so a later `stored_result`/poll is not misled |
  | EIIR `run_eiir_scraper` | `EiirResult(search_term=…, forename=…, surname=…, dob=…, scraped_at=<now>, error=msg).to_dict()` (never a verdict) |
  | child maintenance | `ChildMaintenanceResult(error=msg).to_dict()` |
  | IDU sync `run_idu_scraper` | `{"status": "error", "error": msg, "traceback": ""}` (see below, L6) |
  | IDU API `run_idu_api_search` | the IDU API's own failure answer: `_answer(IDUResult(config=…, scraped_at=…, error=msg), <code>)` from `scrapers/idu_api/service.py`, with a code chosen in Stage 6. **Checked 2026-12-24 (§C.13): CAT never reads `code`, so `"busy"` is safe and recommended (Q26)** |
  | `/idu/start` | the result file gets `{"status": "error", "message": msg}` (below) |

  `error` defaults: `None` for most dataclasses, `""` for `LpsResult`.
- **Unexpected exceptions keep today's behaviour (M1, decided).** `run_browser_job`/`run_api_job` re-raise any exception from the job function unchanged (and `CancelledError` as cancellation). The service function then behaves exactly as today: HTTP 500 where it has no `except` branch, its existing error result where it has one. The busy constructors above are used **only** for `CapacityBusy`. Do not add new `except Exception` branches to service functions as part of this work.
- **Do not add new top-level keys** to responses. Do not change HTTP status codes. CAT keys off `error`.
- Busy message text (stable, human-readable): `"Service busy: no capacity became free within {N}s. Please retry."` Use a separate message for API waits, one for a full waiting room (`"Service busy: too many requests are already waiting. Please retry."`) and one for a stopping worker (`"Service restarting. Please retry."`).
- The IDU browser sync route's existing error shape is a plain dict `{"status": "error", "error": …, "traceback": …}` (service.py 750-759). Its busy result uses the same keys with `"traceback": ""`. *Corrected (L6):* both existing error branches always include `traceback`, so omitting it would change the key set. That existing `traceback` value is returned to the caller, so Stage 1 must confirm it cannot contain credentials (§Stage 1 step 6).
- **Complete vs partial (PR9).** Before writing response tests for a scraper, write down in the test module what a *complete* result is for that scraper (required fields, and what makes them valid). Anything that does not meet it is returned in the existing shape **with `error` set**, never as complete. Existing contracts stay exactly as they are: same keys, same types, same HTTP 200. Where today's code already returns a documented partial (e.g. IDU API "incomplete, so it cannot be relied on as clear", `scrapers/idu_api/service.py` 137-141), keep it.
- **PropertyData evidence** (already safe today): `render_evidence` catches its own failures and returns `None`, so the valuation is kept with `screenshot_url: null` (`scrapers/propertydata/evidence.py` 120-137, service.py 310-313). When the evidence browser job gets **busy**, do the same: keep the valuation, `screenshot_url` stays null, log a warning, and do not set `error` and do not claim evidence exists. This matches the current non-fatal behaviour and adds no keys. The evidence step waits at most `PROPERTYDATA_EVIDENCE_QUEUE_TIMEOUT` (default 10 s, M5), not the general browser queue timeout.
- **EIIR truncated results (H3, decided: contract preserved for now).** The EIIR response keeps its current contract: same keys, and `truncated` **stays in the response** (it is already there, because `EiirResult.to_dict()` is `asdict`). It must never be removed or renamed, and every EIIR change must keep it accurate (true whenever more results existed than were read). **Known limitation, not a safe clear:** a result with `truncated: true` and `verdict: "not_on_register"` has no `error`, and the CAT consumer inspected (PR15, local checkout `3049625e`; deployed version not verified) does not read `truncated` and raises no finding for a successful run with no matched records. **So CAT currently treats a truncated `not_on_register` as a clear.** This guide does not claim that is safe. Any change to the verdict or error contract (e.g. setting `error` when truncated with no match) is deferred (D23). It requires a fresh read-only inspection of the deployed CAT consumer first, then a proposal to the user. CAT is not modified by this work.
- `/scrapers/idu/start` keeps `{"session_id", "status": "processing"}` and its result-file polling via `/scrapers/idu/result/{id}`. If no permit is obtained (queue timeout, waiting room full, `IDU_START_MAX_PENDING_PER_WORKER` reached, or worker stopping), the result file gets `{"status": "error", "message": <busy message>}`, the shape the background worker already writes on exceptions (service.py ~650-653). The immediate response shape does **not** change in any of these cases: the caller learns about busy through the normal poll.

### 2.7 Proposed new file (the only new production module)

`backend/app/core/concurrency.py`: **NEW (proposed)**. `backend/app/core/` already contains `router.py` and `s3.py`. Public surface (names are part of this agreement):

```python
class CapacityBusy(Exception):        # raised when admission fails
    kind: str                         # "browser" | "lr_portal" | "idu_browser" | "parkers" | "api" | provider pool name
    reason: str                       # "timeout" | "waiting_room_full" | "stopping" | "lock_dir_unusable"
    waited_s: float

class FileSlotPool:                   # N cross-process slots backed by lock files
    def __init__(self, name: str, capacity: int, lock_dir: Path): ...
    def try_acquire(self) -> "Slot | None": ...       # non-blocking
    async def acquire(self, timeout_s: float) -> "Slot": ...   # polls with jitter; raises CapacityBusy
class LocalSlotPool:                  # N slots within ONE process (replaces asyncio.Semaphore, see below)
    def __init__(self, name: str, capacity: int): ...
    def try_acquire(self) -> "Slot | None": ...       # non-blocking, threading.Lock-protected counter
    async def acquire(self, timeout_s: float) -> "Slot": ...
class Slot:
    index: int
    def release(self) -> None: ...    # idempotent AND thread-safe (called from executor done-callbacks)

async def run_browser_job(name: str, fn, *args,
                          arrival: float | None = None,           # time.monotonic() at request entry (§2.8); None = now
                          queue_timeout_s: float | None = None,
                          extra_pool: FileSlotPool | None = None,     # e.g. LR portal / IDU global pool
                          local_pool: LocalSlotPool | None = None,    # e.g. IDU per-worker (option B only)
                          **kwargs): ...
async def run_api_job(name: str, fn, *args,
                      arrival: float | None = None,
                      queue_timeout_s: float | None = None,
                      provider_pool: FileSlotPool | None = None,      # IDU_API_SLOTS / PROPERTYDATA_SLOTS / LR_BG_SLOTS
                      **kwargs): ...

@asynccontextmanager
async def browser_slot(name: str, queue_timeout_s: float | None = None): ...
    # ONLY for browser work running on the event loop itself. Never wrap an await that
    # hands work to another thread (see §2.3, §2.9). No current caller.

async def start() -> None: ...        # lifespan startup: validate settings, create executors, lock dir
                                      # check, configuration record (async: the record lock is polled
                                      # with asyncio.sleep, L1), install the stop-signal hook (§2.10)
def request_stop() -> None: ...       # sets stopping = True; idempotent, no I/O, no logging, no locks;
                                      # safe to call from a signal handler (H1, §2.10)
async def shutdown(grace_s: float) -> None: ...   # lifespan shutdown (§2.10); calls request_stop() first
def stats() -> dict: ...              # running/waiting counts per pool, for logs and tests (no PII)

BROWSER_SLOTS, LR_PORTAL_SLOTS, IDU_BROWSER_SLOTS, PARKERS_SLOTS: FileSlotPool
IDU_API_SLOTS, PROPERTYDATA_SLOTS, LR_BG_SLOTS: FileSlotPool
API_PERMITS: LocalSlotPool
BROWSER_EXECUTOR: ThreadPoolExecutor; API_EXECUTOR: ThreadPoolExecutor   # created in start()
```

*Change after review:* the per-worker limiters are `LocalSlotPool` (a lock-protected counter polled the same way as the file pools), **not** `asyncio.Semaphore`. Reasons: (1) `Slot.release()` is called from executor done-callbacks on a worker thread, and `asyncio.Semaphore.release` is not thread-safe (it would need `call_soon_threadsafe`, which fails once the loop is closed during shutdown); (2) `asyncio.wait_for(sem.acquire(), t)` has a known edge case where the timeout or a cancellation races a successful acquire and a permit can be lost; (3) one polling mechanism for every pool keeps one deadline and one code path. If the implementer prefers `asyncio.Semaphore`, they must prove points (1) and (2) are handled, with the tests in Stage 5.

Rules for `run_browser_job` and `run_api_job`:

- **Admission** (on the event loop): check `stopping` → busy. Check the pool's waiting room → busy at once if full. Then acquire the limiter/provider slot, then the global slot / API permit, all under **one** monotonic deadline. Wrap the whole admission in `try/except BaseException` (this includes `asyncio.CancelledError`): on *any* failure or cancellation before submit, release every slot already taken, decrement the waiting count, and re-raise.
- **Submit** with `executor.submit(...)`, then attach `future.add_done_callback(release_all)` **immediately** (no `await` between `submit` and `add_done_callback`, so a cancellation cannot land in between). Then `await asyncio.wrap_future(future)`.
- **Submit failure:** `executor.submit()` itself can raise (e.g. `RuntimeError: cannot schedule new futures after shutdown` while the worker stops, or if the executor was never started). The `submit` call is inside the same `try/except BaseException` as admission: if it raises, no Future exists, so every slot already taken is released there, the waiting count is decremented, and the failure is reported. A `RuntimeError` from a shut-down or not-started executor becomes `CapacityBusy(reason="stopping")`, so the caller returns the busy "Service restarting" result. Any **other** exception is re-raised unchanged, so the route behaves as today (M1: HTTP 500 where the service function has no `except` branch). Test both.
- **Cancellation after submit:** when the awaiting coroutine is cancelled, `wrap_future` calls `future.cancel()`. That succeeds only if the job has not started (then the done-callback runs and releases at once, correctly, because no Chromium was launched); if the job is running, `cancel()` returns False and the slot stays held until the thread finishes. Never use `asyncio.shield` plus a separate release path; the done-callback is the **only** release path after submit.
- `release_all` releases in reverse order and must never raise (log and continue), because an exception in a done-callback is swallowed and could leave the next slot held.
- **Waiters re-check `stopping` on every poll** (before each `try_acquire` and after each `asyncio.sleep`), so a stop signal (H1) turns every current waiter into `CapacityBusy(reason="stopping")` within one poll interval (≤ 0.5 s). A slot acquired in the same iteration that `stopping` is seen is released again before raising.
- **Job results and exceptions pass through unchanged** (M1): the value returned by the job function is returned as is, and an exception raised by it is re-raised as is. `run_browser_job`/`run_api_job` never wrap, convert or swallow a job's exception. They raise only `CapacityBusy` (admission) or `CancelledError` (cancellation).
- Measure and log `queue_wait_ms` and `run_ms` (see Stage 4 for the log format). Log `outcome=cancelled_while_running` when the request went away but the job continued.
- If a job's `run_ms` passes `SCRAPER_JOB_WARN_SECONDS`, log one warning with the job name and slot (no PII). Nothing is killed (§2.8).

### 2.8 Timeouts and deadlines: three different things

| Term | What it bounds | Who enforces it | Can it stop running Chromium? |
|---|---|---|---|
| **Queue timeout** (`*_QUEUE_TIMEOUT`) | Time a request waits for admission (limiter + slot) | `run_browser_job` / `run_api_job`, on the event loop | Not applicable: nothing is running yet |
| **Execution deadline** | Time a job may run once admitted | **The scraper itself**: per-step Playwright timeouts, EIIR's page budget, IDU's OTP poll limit, HTTP client timeouts | Yes, but only cooperatively: the scraper checks it and closes its browser in `finally` |
| **Caller deadline** | Time the caller waits for the HTTP reply: CAT (60 s for EIIR), frontend (90–300 s), nginx (300 s) | The caller | No. When the caller gives up, the server job keeps running and keeps its slot |

Consequences that every stage must respect:

- **A Python thread cannot be killed.** The only real bound on how long a slot is held is the scraper's own execution deadline. Where a scraper has no overall deadline, its worst case is the sum of its step timeouts and retries **[PREREQ PR7]**: record each scraper's worst case from code inspection and its p95 from the Stage 4/5 logs before tuning queue timeouts.
- **Queue timeout + execution deadline should be ≤ caller deadline**, otherwise the caller may time out while the job still runs and the result is thrown away (the slot is still consumed). Where this is impossible (LR portal, IDU: long runs), report the tension to the user instead of raising timeouts silently.
- Where a scraper accepts a deadline (EIIR in Stage 10), pass the **remaining** budget after queueing (`deadline = arrival + budget`), not a fresh budget from thread start.
- Do not add a watchdog that kills threads, processes or browsers from outside. Out of scope; a future change would need approval.
- Internal retries and retry delays (sleeps between attempts) count against the job's time. Where a scraper accepts a deadline, its retry loop must stop starting new attempts once the deadline has passed. Do not add new retries anywhere as part of this work.

**One arrival deadline, enforced only where implemented.** Every service function records `arrival = time.monotonic()` on entry and passes it to `run_browser_job` / `run_api_job`, which log `total_ms` (arrival to reply) beside `queue_wait_ms` and `run_ms`. Whether that arrival time is turned into an **enforced total deadline** depends on the route:

| Route(s) | Total deadline status | What bounds the run |
|---|---|---|
| EIIR (`run_eiir_scraper`) | **Partly enforced after Stage 10** (*corrected, M8*): admission within `EIIR_QUEUE_TIMEOUT`; the **pagination** budget (`PAGE_TIME_BUDGET_SECONDS`, 45 s) is measured from arrival; if the budget is already used up before the first search, the EIIR error shape is returned. The first search step (`_submit_search`: goto 45 s + selector 20 s + networkidle 20 s, attempted twice with a 2 s pause) and the case-detail pages (`_enrich_with_details`: 20 s + 10 s each, every DOB match plus up to 10 near hits) keep their **existing** timeouts and are **not** capped by the budget. A budget-truncated result keeps today's contract (`truncated: true`, P24, §2.6) | Scraper's own budget for pagination, measured from arrival; existing step timeouts otherwise |
| PropertyData evidence step | Not a deadline: busy (after `PROPERTYDATA_EVIDENCE_QUEUE_TIMEOUT`, 10 s) or failure leaves `screenshot_url` null (§2.6) | `render_evidence` Playwright timeouts |
| All other routes (taxman, council tax, Parkers, Mouseprice, LPS, child maintenance, Nationwide, Rightmove, IDU browser, `/idu/start`, LR portal, IDU API, PropertyData API, LR BG) | **Not enforced.** Arrival is recorded and `total_ms` logged; admission is bounded by the queue timeout; after admission the job runs under its **existing scraper-level timeouts only** | Existing per-step timeouts, retry limits and HTTP client timeouts |

- Do not describe any route in the second or third row as having full deadline enforcement until a change for that scraper has been implemented, tested and approved. Each such change is a separate, later sub-stage (one scraper per change, like Stage 13), listed as D21.
- Optional admission check, only for routes with a **known** caller budget: if the time left before the caller gives up is less than that scraper's minimum useful run time, return busy instead of starting a job whose answer nobody will read. Today the only known caller budget is CAT's 60 s for EIIR (Stage 10). Do not invent caller budgets for other routes.

### 2.9 Cancellation and slot ownership

- A slot belongs to the **work**, not the request. It is released by exactly one path: the executor Future's done-callback (after submit), or the admission `except BaseException` block (before submit).
- Request cancellation happens when the client disconnects (Starlette/Uvicorn may cancel the handler), when a middleware times out, or when the worker shuts down. In every case the rule above holds: Chromium still running means slot still held.
- Async scrapers (Nationwide, Rightmove) are called through their synchronous entry points inside `run_browser_job` (§2.3) so this rule also covers them. Their own internal executors would otherwise run work that no slot can see.
- `/idu/start` background tasks are `asyncio` tasks that call `run_browser_job`. Cancelling such a task (e.g. at shutdown) follows the same rule, and the result file is set to the "restarting" error (§2.10).
- Tests in Stage 5 must cover: cancel while waiting (slot released at once, waiting count back to 0), cancel between admission and submit (no leak), cancel while running (slot held until the job ends), and many rapid cancel/timeout races (no permit lost; final free count equals capacity).

### 2.10 Application lifecycle and executor shutdown

Today `backend/main.py` has no lifespan or shutdown handling (P17). Add a FastAPI `lifespan` (each Uvicorn worker runs its own):

- **Startup:** `await concurrency.start()` (async, L1) installs the stop-signal hook (below), validates the settings (§2.12), creates `BROWSER_EXECUTOR` and `API_EXECUTOR` (not at import, so tests and tools that import the module do not spawn threads), creates `SCRAPER_LOCK_DIR` and every pool's lock files, probes one lock, and checks the configuration record (§2.12). If a check fails for a pool: log an error and make **that pool** refuse with a clear error (fail closed, §2.3); pools that passed keep working, and the application still starts.
- **Background `/idu/start` tasks are not durable.** They live in one worker's memory. A worker restart ends them (step 3 below marks their results); they are not resumed, and nothing replays them. This is a stated limitation, not a bug to fix in this work (durable jobs would need a queue, excluded by D2).
- **Why the lifespan shutdown alone is not enough (H1, P25).** Inspected in uvicorn 0.54.0 (`uvicorn/server.py`): on SIGTERM, `Server.handle_exit` only sets `should_exit`. `Server.shutdown` then closes the listeners, asks open connections to close, **waits for every open connection and request task to finish** (`_wait_tasks_to_complete`, no timeout because `--timeout-graceful-shutdown` is not set) and only **then** runs `lifespan.shutdown()`. So while any request is waiting for capacity or running a job, `concurrency.shutdown()` has not started, `stopping` is still False, and waiters keep waiting (up to 60 s) while supervisord and Docker send SIGKILL after 10 s.
- **Stop-signal hook (H1, decided).** `stopping` is set **the moment the worker receives the stop signal**, before Uvicorn starts draining, without replacing or changing Uvicorn's own signal handling:
  - **What Uvicorn does (0.54.0, inspected):** `Server.serve()` enters `capture_signals()`, which installs the bound method `Server.handle_exit` with `signal.signal` for `SIGINT`, `SIGTERM` (and `SIGBREAK` on Windows) and remembers the handlers that were there before. Inside that block it runs `_serve()` → `startup()` → **lifespan startup**. On exit from the block it restores the remembered handlers and then re-raises every captured signal with `signal.raise_signal`, so the process ends with the signal's normal behaviour. `handle_exit` records the signal, sets `should_exit`, and turns a second `SIGINT` into `force_exit`. The Uvicorn **master** (`supervisors/multiprocess.py`) never imports the app; it has its own handlers and, on SIGTERM, terminates each worker (`process.terminate()`: SIGTERM on Linux; CTRL_BREAK → SIGBREAK on Windows), which is what reaches the worker's `handle_exit`.
  - **The hook:** in `concurrency.start()` (which runs inside the lifespan startup, i.e. inside Uvicorn's `capture_signals()` block), for each of `SIGTERM`, `SIGINT` and, on Windows, `SIGBREAK`: read `prev = signal.getsignal(sig)`. Install a wrapper **only if** `prev` is Uvicorn's handler (a bound method named `handle_exit`) and the code is running on the main thread. Otherwise log one WARNING ("stop-signal hook not installed for <sig>: …") and leave that signal untouched. This covers `TestClient`, which runs the app off the main thread (`signal.signal` would raise there), and unknown Uvicorn versions. The wrapper is `def _on_stop_signal(signum, frame): request_stop(); return prev(signum, frame)`.
  - **Rules for the wrapper:** it calls `request_stop()`, which only sets a module-level boolean: no I/O, no logging, no locks, no asyncio calls. A signal can interrupt any bytecode in the main thread (the event-loop thread), including one holding the logging lock. It then **always** calls `prev` with the same arguments and returns its result, and lets any exception from `prev` propagate unchanged. So Uvicorn's `handle_exit` still sees every signal, in the same order and thread: `_captured_signals`, `should_exit`, the second-SIGINT `force_exit` and the re-raise after exit all behave exactly as before. The wrapper is marked (an attribute plus `__wrapped__ = prev`) so a second `start()` never wraps twice. "Stop requested" is logged once, later, from the event loop (by the first waiter or the stats task that sees the flag), not from the handler.
  - **Removal:** `concurrency.shutdown()` puts `prev` back if the current handler is still the wrapper. Uvicorn's own `capture_signals()` exit restores the pre-Uvicorn handlers anyway, which removes the wrapper in every case, including when `shutdown()` never runs.
  - **Effect:** every current waiter sees `stopping` on its next poll (≤ 0.5 s, §2.7) and returns the busy "Service restarting" result. Its request then completes, so Uvicorn's drain is held up only by **running** jobs. `/idu/start` tasks still waiting for admission get `CapacityBusy(reason="stopping")` and write the "Service restarting" error through the guarded writer themselves (§2.11), without waiting for the lifespan shutdown. Running jobs are not shortened. If they outlast the 10 s stop timeout the worker is SIGKILLed, the kernel releases its slot locks, the lifespan shutdown never runs, and their `/idu/start` results are handled by the orphan rule (§2.11, M6).
  - **No configuration change.** supervisord, Docker, Compose, nginx and the Uvicorn command line are unchanged; D14 stays deferred.
  - **Version caveat (PR14):** verified against uvicorn 0.54.0 only. Because the wrapper installs itself only over a handler that is recognisably Uvicorn's `handle_exit`, a different server version fails safe (no hook and a WARNING, i.e. today's behaviour), never broken signal handling. The Linux integration test in Stage 6 must run against the server's Uvicorn version.
- **Shutdown** (`await concurrency.shutdown(SCRAPER_SHUTDOWN_GRACE_SECONDS)`). It runs only after Uvicorn's drain, so in production it may not run at all (see above):
  1. Call `request_stop()` (already set if the signal hook fired; needed for the no-signal paths such as `TestClient`): new admissions and current waiters return the busy "Service restarting" result at once.
  2. Wait up to the grace period for running jobs to finish (polling `stats()`), logging how many are still running. `/idu/start` jobs that finish in this window write their own `complete`/`error` result as usual (the completion write happens in the job's thread or its Future's done-callback, not in the awaiting asyncio task, so it does not depend on the task surviving; Stage 8).
  3. Then, for every `/idu/start` session of this worker that is still pending: cancel its task (a task still waiting for admission never started a job) and write `{"status": "error", "message": "Service restarting. Please retry."}` **only through the guarded result writer** (§2.11; built in Stage 8 on the Stage 5 atomic writer). Step 3 only exists once Stage 8 is implemented; before that there are no `/idu/start` tasks for the lifespan to handle. The guarded writer works like this: under the per-file lock, re-read the file and write only if it is not already terminal (`complete` or `error`). **First terminal write wins**: a job that completed first keeps its `complete` result, and a shutdown error can never replace it. If a job's thread is still running after the grace period and finishes later, before the process exits, its completion write is refused by the same rule and logged (the caller has already been told to retry).
  4. Call `executor.shutdown(wait=False, cancel_futures=True)` on both executors. Running threads cannot be stopped; when the process exits the kernel releases their file locks, and Playwright's driver normally ends its Chromium processes when its parent pipe closes (**[PREREQ PR6]**: verify no Chromium orphans remain after a worker restart).
  5. Close thread-local HTTP sessions that were registered (Stage 12).
- **Interpreter exit:** `ThreadPoolExecutor` threads are joined at interpreter exit, which can hang a stopping worker until browser jobs end. The shutdown step above runs first, and the grace period must be shorter than the process manager's stop timeout. supervisord's default `stopwaitsecs` is 10 s (not set in `supervisord.conf`), and Docker's default stop timeout is 10 s; hence the 8 s default grace. Changing `stopwaitsecs`, Uvicorn's `--timeout-graceful-shutdown` or the compose stop timeout is a **configuration change that needs approval** (D14).
- **Background tasks owned by the lifespan (L7):** the periodic stats task (Stage 4 step 4) is started by `concurrency.start()` and cancelled and awaited by `concurrency.shutdown()`. It therefore exists only from Stage 6, the first stage that wires the lifespan. In Stage 5 it is tested by calling `start()`/`shutdown()` directly.
- The disabled IDU session keeper and its import-time starter thread (service.py 23-41) are not changed by this work.

### 2.11 IDU browser sessions across the two Uvicorn workers

**Inspection findings (at writing; re-verify before Stage 8, [PREREQ PR2]):**

- One storage-state file for the whole container: `IDUScraper._DEFAULT_SESSION_FILE` = `backend/output/sessions/idu_session.json`, resolved from the module path (`scrapers/idu/scraper.py` 33-35). Both workers read and write it.
- Every IDU job creates its own Chromium and loads that file (`_run_idu_task`, service.py 57-77; `_ensure_logged_in`, scraper.py 79-150). Today one IDU job per worker can run, so **two jobs can share one TraceSmart session at the same time**.
- If a job finds the session invalid, it **deletes the shared file outside the login lock** (scraper.py 93-94), then logs in under `otp_guard.idu_login_lock()` and auto-accepts TraceSmart's "conflict / concurrent-session" page (scraper.py 307-314). That accept can end the session that the other worker's job is using mid-search.
- `save_session` writes in place (non-atomic, `session.py` 22-23); a concurrent `load_session` can read a partial file, which it treats as "failed to load" and goes on to a full login: a new OTP request.
- `active_idu_sessions` (service.py 47) is a per-process dict. It is written and deleted by `/idu/start` but **not read** by anything: `/idu/submit-otp` is deprecated and returns an error without touching it (service.py 671-675). The OTP comes from the mailbox (`otp_email.py`), which is shared by both workers, and the OTP send cooldown is file-backed.
- `/idu/result/{id}` reads files from `SESSION_RESULT_DIR` (service.py 81), which is cwd-relative but resolves to the same directory for both workers (both run with `directory=/app`), so polling works whichever worker answers. Files are lost when the container is recreated (Stage 11d).

**Options:**

| Option | What | Assessment |
|---|---|---|
| **A (recommended)** | **One IDU browser job container-wide**: `IDU_BROWSER_SLOTS = FileSlotPool("idu_browser", IDU_BROWSER_MAX_GLOBAL=1)` as `extra_pool`, for both the sync route and `/idu/start` | Removes concurrent use of the shared session and any displacement during re-login. Same pattern as LR portal. Cost: IDU browser throughput drops from up to 2 to 1 concurrent; the second request waits up to `IDU_QUEUE_TIMEOUT` and may get busy. `method=api` is unaffected |
| B | Keep one per worker (2 total) sharing the session, made safer: atomic `save_session` (11b), delete only under the login lock, re-read once on a torn/corrupt load before deciding to log in | Keeps today's throughput, but concurrent use of one TraceSmart session by two browsers, and displacement when one re-logs in, remain. Needs a **supervised live test with approval** to show TraceSmart tolerates it |
| C | Isolated per-worker sessions (one session file per worker) | **Not viable with one TraceSmart account**: each worker would log in separately (more OTP emails), and each login accepts the conflict page, displacing the other worker. Would need a second account: an infrastructure/business decision (deferred, D15) |

Decision: **the user chooses** (Q1). Until then the guide assumes **option A**. Whichever option is chosen, the hardening in option B (atomic writes, delete-under-lock, torn-read retry) is worth doing as part of Stage 11b, because it also protects the single-job case against the session keeper or a crash mid-write.

**`/idu/start` behaviours stated explicitly (decided, Q10):**

- **Duplicate requests are allowed**, as today. Two `/idu/start` calls with the same search details create two sessions and two searches. No deduplication is introduced; each call still counts against `IDU_START_MAX_PENDING_PER_WORKER` and the IDU limiter like any other.
- **Task exceptions are logged.** The task's done-callback discards it from the task set (so completed tasks never stay there) and logs any unexpected exception with the session id and job name only (no search details). The result file then gets `{"status": "error", "message": …}` through the guarded writer.
- **A frontend that stops polling** does not stop the job: it runs to completion (holding its slot) and writes its result, which is later removed by the retention rule below.
- **Result-file cleanup must be safe (fixes P21).** Replace the age-only rule with:
  - never delete a file whose status is not terminal (`processing`), whatever its age: its job may still be queued or running, possibly in the other worker;
  - *Corrected (M6):* **orphans are detected by owner liveness, not by a 24 h age.** The frontend polls every 3 s with **no timeout of its own** (`frontend/src/App.jsx` 148-171), so a 24 h bound would keep a browser tab polling for a day after a worker crash. Today the file would disappear after 1 h ("Session not found" stops the polling). Rule:
    - every `/idu/start` result write stores a reserved owner record **inside the file** under the key `_owner`: the configuration-record generation key (§2.12) plus the writing worker's PID and that PID's start time (Linux `/proc/<pid>/stat` field 22);
    - `run_idu_scraper_get_result` **removes the top-level `_owner` key before returning** (only that key; nested result data is untouched), so the poll response keys are exactly today's (no new response keys). Test it;
    - a `processing` file is an **orphan** when its owner is provably gone: a different generation key, or (same generation) the owner PID no longer exists or has a different start time. Both workers share one PID namespace in the container, so either can check;
    - if liveness cannot be determined (no `/proc`, e.g. Windows dev), fall back to age: a `processing` file whose last write is older than `IDU_RESULT_ORPHAN_SECONDS` (default 1800 s, longer than any real `/idu/start` job; confirm against PR7) is an orphan;
    - an orphan is **rewritten** through the guarded writer as `{"status": "error", "message": "Service restarting. Please retry."}`, not deleted, and is then subject to normal retention, so the next poll stops the frontend with that message;
  - delete a terminal file only when it has been terminal for longer than `IDU_RESULT_RETENTION_SECONDS` (default 3600, today's 1 h), measured from the terminal write (mtime of that write), so a frontend that polls late still gets the result for at least that long after the job finished;
  - deletion and the guarded writer use the same per-file lock, so a file is never deleted between a re-read and a write;
  - *Added (L4):* **a missing file is never recreated by a terminal write.** The guarded writer has two modes: `create` (the initial `processing` write, which must find no file) and `update` (every later write, which must find an existing **non-terminal** file). An `update` that finds the file missing (deleted by retention after a shutdown/orphan error, while a slow job thread was still running) is refused and logged, like a write over a terminal status. Otherwise a late completion could resurrect a result the caller was told to retry;
  - *Added (L5):* **cleanup never blocks the event loop.** `_cleanup_old_sessions` runs today on every poll and every start, on the event loop. The new version takes per-file locks, so it must run off the loop (`asyncio.to_thread`, or a small dedicated single-thread executor) and at most once per 60 s per worker (a monotonic "last run" timestamp), not on every 3 s poll. Until Stages 9 and 10 have moved the LR portal and EIIR off the default executor, `asyncio.to_thread` can queue behind them, so a dedicated one-thread executor (created and shut down with the others in `start()`/`shutdown()`) is preferred for the cleanup and for guarded writes made from the loop;
  - a poll for a file that no longer exists still answers `{"status": "error", "message": "Session not found"}` (unchanged contract).

### 2.12 Configuration validation and cross-worker consistency (decided, Q9)

**Validation.** All settings in §2.5 are validated once per worker at startup (§2.5 rules). An invalid value is a logged configuration error and the setting uses its safe, bounded default. The application never crashes because of a bad concurrency setting, and no setting can result in unlimited concurrency (there is no "0 = unlimited" anywhere).

**Configuration record (both workers must agree).** Both workers read the same `.env`, but a worker restarted later (or a hand-edited environment) could disagree, and a different slot count changes which lock files are used. So:

- `start()` computes, for each cross-process pool (`BROWSER_SLOTS`, `LR_PORTAL_SLOTS`, `IDU_BROWSER_SLOTS`, `PARKERS_SLOTS`, `IDU_API_SLOTS`, `PROPERTYDATA_SLOTS`, `LR_BG_SLOTS`), its validated capacity, plus the resolved lock directory.
- The record is `SCRAPER_LOCK_DIR/pool_config.json`, holding those values and a **generation key** that identifies one run of the Uvicorn master.
- **Generation key (corrected, H2, approved).** *Why the PID alone is wrong:* the lock directory is on the persistent `scraper_output` volume, and every new container starts a fresh PID namespace in which supervisord (PID 1) starts its programs in a fixed order. So the Uvicorn master often gets the **same PID** after a redeploy. An old record would then be compared instead of replaced, and after a settings change (e.g. lowering `SCRAPER_BROWSER_MAX_GLOBAL`, §3) both workers would refuse that pool on every restart. The key is therefore the triple:
  1. `master_pid = os.getppid()` (inspected in uvicorn 0.54.0: workers are `multiprocessing` *spawn* children of the master, so the parent is the master);
  2. `master_start = field 22 (starttime, clock ticks since boot) of /proc/<master_pid>/stat`, parsed **after the last `)`**, because field 2 (the command name) may contain spaces or parentheses;
  3. `boot_id = /proc/sys/kernel/random/boot_id` (stripped).
  
  A redeploy changes `master_start` even when the PID repeats; a host reboot changes `boot_id` (starttime restarts from zero after a reboot, so it alone is not enough). Both workers of one master compute the same triple; a worker restarted by the same master (Uvicorn replaces dead workers) computes the same triple and joins the existing record.
  - **Linux, cannot read `/proc`:** treat it like a lock-directory fault: every cross-process pool fails closed with a logged reason (below). Never fall back to the PID alone in production.
  - **Windows (local dev only):** there is no `/proc`. Use the parent PID plus the parent's creation time (`GetProcessTimes` via `ctypes`), with no boot ID. If that cannot be read, log a WARNING and treat any existing record as stale (overwrite it). On Windows the cross-worker mismatch check is best-effort, which is acceptable for development only.
  - **Dev limitation:** under `uvicorn --reload` the reloader stays the parent across reloads, so changing a capacity and reloading gives a mismatch with the record written before the reload. Restart the reloader. Documented, not worked around.
  - Verify the triple on Linux in Stage 5 (two spawned processes under one parent compute the same key; a new parent gives a new key).
- **Created atomically, and checked under a lock**, so two workers starting together can never both initialise it with different settings:
  1. Take an exclusive lock on a dedicated `pool_config.lock` file in the lock directory, using the same `flock`/`msvcrt` primitives as the slots, with non-blocking attempts and short `asyncio.sleep`s (so the event loop is never blocked) up to a short timeout, e.g. 10 s. Only one worker at a time can be in steps 2–3.
  2. Read `pool_config.json`. If it is missing, unreadable, or has a different generation key (left over from the previous run, because the lock directory is on the persistent `scraper_output` volume), write this worker's record with the unique-temp atomic writer (`atomic_write_json`, **created in Stage 5** for this purpose and reused by Stages 8 and 11b: write a uniquely named temp file in the same directory, fsync, `os.replace`). The file therefore appears complete or not at all.
  3. If it has the same generation key, compare pool by pool.
  4. Release the lock.
  
  **Atomic initialisation (H2, binding):** steps 2–3 happen only while holding `pool_config.lock`; the record is only ever written with `atomic_write_json` (unique temp file in the same directory, fsync, `os.replace`), so a reader sees either no record or a complete one; a record that exists but does not parse, or lacks the generation key, is treated as stale and replaced under the lock (never compared); the lock is taken with non-blocking attempts and `await asyncio.sleep` between them (this is why `start()` is `async`, L1), up to 10 s; nothing outside steps 1–4 reads or writes the record. Two workers starting together therefore end with exactly one record, written by whichever took the lock first.
- **On a mismatch for a pool:** log an ERROR naming the pool and both values, and make **only that pool** refuse work with a clear error until the app is restarted with consistent settings. Independent pools keep working (decided, Q9). On a lock timeout or an unreadable directory: treat every cross-process pool as unusable (fail closed, §2.3) and log why. This is a lock-directory fault rather than a settings disagreement: no cross-process pool can be enforced safely, so every route that needs one refuses with a clear error until it is fixed, instead of running uncapped. The application itself keeps running.
- Per-worker settings (`SCRAPER_API_MAX_PER_WORKER`, waiting-room caps, timeouts) do not need to match across workers for safety, but they are included in the record and a difference is logged as a WARNING.

---

## 3. Resource considerations

| Item | Value | Label |
|---|---|---|
| Host | 4 vCPU, 32 GB RAM, 4 GB swap (fully used, but si/so = 0), 392 GB disk with 200 GB free | Measured |
| Host load | load average ~2.0; CPU 69–81 % idle; iowait 0; steal 0 | Measured |
| Neighbours | 77 containers, 67 with no limits; their memory peaks sum to ~39.8 GB (more than RAM); staging workloads are the main memory pressure | Measured |
| Scraper idle | ~848 MiB, 0.4 % CPU, 4 Python processes, 0 browsers | Measured |
| Scraper peak (cgroup memory.peak, includes page cache) | ~4.5 GiB | Measured |
| Memory per concurrent Chromium job | ~300–600 MB, ~0.5–1 vCPU while navigating | **Estimated: not measured** (PROVISIONAL) |
| 4 concurrent browser jobs | ~0.85 + 4 × 0.6 ≈ 3.3 GB, *if* each job stays within the estimate | **Estimated: not measured** (PROVISIONAL) |

Implications (**all provisional until per-job memory and CPU are measured, PR8**):

- A global cap of **4 browser jobs** is the main protection for CAT and the neighbouring apps: it bounds the *number* of Chromium instances. It does **not** bound their *size*. The ≈ 3.3–3.5 GB figure is an estimate, **not a guaranteed memory ceiling**. A single job can exceed 600 MB (heavy pages, PDF rendering, persistent profiles, several renderer processes per browser, retries that relaunch before the old browser is fully gone), and page cache adds to the container's cgroup figure (the measured 4.5 GiB peak already includes page cache).
- It is **not claimed that 4 concurrent jobs are always safe** on this host. The host's swap is already fully used and its neighbours' peaks exceed RAM (see table), so memory pressure can come from outside the scraper regardless of the cap. Treat 4 as a starting value to be confirmed, and lower it (e.g. to 3) if the measurements show it is needed. The cap is an env var precisely so it can be changed without a code change.
- The per-job numbers are **not measured**. A read-only monitor (`~/scraper-monitor.txt` on the server) was set up to capture real jobs. Container limits (Stage 14) must not be set until that data, or another measurement, confirms the estimates. If no browser job was observed, report "not measured". Never present estimates as measurements.
- On the estimates, no hardware upgrade appears necessary for ≤ 4 concurrent browser jobs; confirm with measurements. Raising the cap beyond 4 needs measured data and, likely, +4 vCPU / +8 GB or a separate VM. That is an infrastructure decision requiring approval.
- `shm_size: 2gb` together with `--disable-dev-shm-usage` is fine. Leave it alone. (Stage 20 in §12 reopens this only as a measured proposal that needs approval.)
- §12 proposes spending RAM to save CPU. Because of the swap and neighbour figures above, every item there counts against a RAM budget set from new measurements (Stage 15, Q18).

---

## 4. Implementation stages

**Ordering superseded (2026-12-24).** These stages are now executed as the consolidated phases of Part C (mapping in §C.4, order in §C.5, working method in §C.6). The text below stays the **detailed technical specification** for each phase step, with the completion records of Stages 0–5. Where §C.8 corrects a proposal, §C.8 wins.

*Original text:* Each stage is small, independently testable and independently deployable. Do them **in order** unless the user says otherwise. Stages 1–4 are independent hardening and can be reordered among themselves. Stages 15–21 (resource use and code optimisation, RAM for CPU) are in §12, with their own order in §12.8.

For every stage, the reporting format at the end is: **changed files, tests run with results, remaining risks, anything not completed.**

---

### Stage 0: Baseline (no code changes)

**What:** confirm the starting point.

1. `git status` and `git log -1`. Confirm the uncommitted work listed in §0.2 is still present. Ask the user whether it should be committed before you start. Do not commit it yourself unless asked.
2. Run the full suite (command in §0.2). Expect 310 passed plus any tests added since. Record the number.
3. Ask the user which commit is deployed on the server, if a stage depends on it.
4. Re-read §0.4 and get answers to the open questions in §11.3 that block the next stages (at least Q1 before Stage 8, Q2 before Stage 6, Q3 before Stage 8).

**Acceptance:** the baseline test count is recorded, the suite is green, and the working tree is understood.

**Status: completed 2026-12-23** (record in §0.5). Branch `master`, HEAD `cef7eae`, the uncommitted work listed in §0.2 present and untouched; **310 collected, 310 passed, 0 failed, 0 skipped, 19 subtests passed**. Deployed server commit: **unknown**. Still open from step 1: whether the user wants the uncommitted work committed before Stage 1. Still open from step 4: Q1 (before Stage 8), Q2 (before Stage 6), Q3 and Q4 (before Stage 8), Q5 and Q6 (before Stage 5 acceptance), Q14–Q17 (§11.3).

---

### Stage 1: Stop leaking secrets and credentials (security, no behaviour change)

**Why:** P5, P6. The plaintext `OTP_EMAIL_PASS` is in container logs today.

**What:**

1. `backend/app/scrapers/service.py`, `run_landregistry_scraper` (~358-430): delete the "Print all env vars for debugging" loop (~401-407) entirely. Replace the username prints (~409-419) with a single log line that says only *where* the credentials came from (`request` or `env`). No username, no password length.
2. `backend/scrapers/landregistry/scraper.py` 149, 154, 160-162: same treatment. Log only the source (`env` or `query`), never the username or password length.
3. Search the rest of the backend for similar leaks and fix them in the same way: `grep -rnE "print\(.*(user|pass|token|secret|cookie)" backend --include=*.py` **and** (*added, L8*) `grep -rnE "(logger|logging)\.\w+\(.*(user|pass|token|secret|cookie|otp)" backend --include=*.py` (exclude tests and `venv`). Fix only logging lines. Do not change logic. Lines that log only a length (e.g. "Auto-injecting the emailed one-time code (%d digits)") are not leaks of the value, but password **lengths** are removed (step 1).
4. `.dockerignore` (repo root): add `backend/.env`, `**/.env`, `backend/venv/`, `**/__pycache__/`. Before adding output/data directories (`backend/output/`, `backend/downloads/`, `backend/chrome_profile/`, `backend/debug/`), check that nothing in the image build or runtime needs files from them. Do **not** exclude `backend/webshare_100_proxies.txt` or other runtime inputs. Before excluding `.env`, confirm that code reading env vars works with the compose `env_file` alone (`load_dotenv()` with a missing file is a no-op).
5. **Operational (the user does this, not Claude):** rotate `OTP_EMAIL_PASS`, because it has been in logs since 97bf50b. Tell the user. Do not do it.
6. **Uvicorn access log (P19).** In `backend/main.py`, add a `logging.Filter` on the `uvicorn.access` logger that removes the query string from the logged path (the access record passes the path in `record.args`; rewrite that argument to the path without `?…`). This is a code change only: no supervisord or Uvicorn flag is changed. **[PREREQ PR12]** Prove with a test that the filter applies to records emitted by Uvicorn's access logger as configured under `--workers` (Uvicorn sets up its own logging config in each worker); if it cannot be made to apply, stop and report, because the alternative (`--no-access-log` or a log config file) is a configuration change needing approval. *Corrected (M2):* **a `TestClient` test cannot prove this.** `TestClient` calls the ASGI app directly and never goes through Uvicorn's HTTP protocol, so no `uvicorn.access` record is ever emitted and such a test passes even with no filter. Two tests are required instead:
   - **unit:** import `main`, then log through `logging.getLogger("uvicorn.access")` a record built exactly as uvicorn 0.54.0 does (`h11_impl.py`/`httptools_impl.py`: format `'%s - "%s %s HTTP/%s" %d'`, args `(client_addr, method, full_path, http_version, status)`, with `full_path` = path plus `?username=SENTINEL_U&password=SENTINEL_P`). Capture with a handler and assert the formatted message contains the path but neither sentinel. Also assert the filter leaves a record with unexpected `args` (wrong length or type) unchanged rather than raising;
   - **process:** start `uvicorn main:app --workers 2 --port <free port>` as a subprocess (bound to 127.0.0.1 only), send one request with sentinel query parameters to a route that returns quickly without a scrape (e.g. an unknown path, which gives 404 but is still access-logged), capture the subprocess's stdout/stderr, assert neither sentinel appears and that an access line was logged, then stop the subprocess. This proves PR12 under `--workers`. It starts no browser and makes no external call.
7. **nginx access log: NOT fixed by step 6.** The Uvicorn filter has no effect on nginx, which logs the request line (including the query string) in its default access log. Changing nginx's log format (e.g. a `log_format` that logs `$uri` instead of `$request`) is a change to `nginx.conf` and **requires the user's approval**. Report it to the user as an open risk; do not edit `nginx.conf`. The root fix (credentials out of the query string) is D6.
8. **Tracebacks and error responses.** Check every place a traceback or exception text is logged or returned:
   - The IDU sync route returns `traceback.format_exc()` to the caller (service.py 750-759) and logs it. Confirm (by inspection and a test with sentinel credentials) that neither the traceback nor the exception message can contain the username, password, OTP or session cookies, e.g. Playwright errors that echo a `fill()` value, or URLs with credentials. If one can, redact it in the returned/logged text **without** changing the response keys.
   - *Added (M3):* the **LR portal route** also returns `traceback` to the caller and prints it (`run_landregistry_scraper`, service.py 425-437, `"traceback": tb` and `print(f"[LR-SERVICE] TRACEBACK:\n{tb}")`), and that route takes `username`/`password` as query parameters. Same check, same treatment.
   - *Added (M3):* the `/idu/start` background worker writes `"message": str(e)` to the result file, which the poll returns to the caller (service.py 650-654). Same check.
   - *Added (M3):* **redact unconditionally, do not rely only on the sentinel test.** A test with a fake scraper controls the exception text itself, so it cannot prove what real Playwright error messages contain (e.g. a URL or a call log). So wherever a traceback or exception text is returned or logged on these three routes, pass it through one small redaction helper that replaces the request's own `username`, `password` and any OTP value (and the env fallbacks `LAND_REGISTRY_USERNAME`/`_PASSWORD`, `IDU_USERNAME`/`_PASSWORD`, when non-empty) with `***`. Keys and structure stay as they are; only the text changes.
   - `logger.exception` / `exc_info=True` call sites in the LR, IDU and IDU API code paths: same check.
   - HTTP debug logging: `urllib3`/`botocore` are already capped at WARNING (`main.py`); confirm no code turns on request/response dumps (e.g. `http.client` debuglevel) and that `IDUApiClient._redact` (`scrapers/idu_api/client.py` 137-147) still covers tokens and client secrets.
9. **Images already built.** Excluding `.env` in `.dockerignore` only affects **future** builds. Images built before the change still contain `backend/.env` in a layer. Tell the user: rebuild with their normal deploy, then remove old images and build cache that contain it (e.g. `docker image prune`, `docker builder prune`), and rotate the secrets that were in it. Claude does not run any of these.

**Inspect first:** `backend/main.py` (logging setup), `Dockerfile`, `docker-compose.yml` (`env_file`), any `load_dotenv` call sites, `nginx.conf`, `supervisord.conf` (read only).

**Tests:** full suite. Add a unit test that calls the LR service path with a fake scraper and asserts that captured stdout/log output contains neither a sentinel password nor the username (monkeypatch `LandRegistryScraper`). Add: the two access-log tests of step 6 (unit record test and `--workers 2` subprocess test; *not* a `TestClient` capture, M2); the IDU sync error path, the LR portal error path and the `/idu/start` error result, each with sentinel credentials in the request **and** a fake exception whose message contains the sentinels, asserting that neither the response nor the logs contain them (this exercises the redaction helper, M3); and a unit test of the redaction helper itself.

**Acceptance:** no env-dump code remains. Application logs, the Uvicorn access log (proven under `--workers 2`, not via `TestClient`) and the IDU sync, LR portal and `/idu/start` error responses never contain a username, password or password length (proven with sentinels). If CAT calls port 7887 directly (PR16), the Uvicorn filter is the only access-log protection; report that to the user. `.dockerignore` excludes `.env`. The nginx access-log risk and the old-image cleanup are reported to the user, not changed. The suite is green.

**Not in scope:** moving LR or IDU credentials out of query params (`urls.py` 213-214, 305-306). That changes the CAT integration and needs approval (see Deferred D6).

**Status: implemented and tested on Windows, 2026-12-23. Linux run PENDING. Not committed, not deployed.**

- **Files changed (Stage 1 only):**
  - `backend/app/scrapers/service.py`: environment dump and username / password-length prints removed (one "credentials source" line instead); error and traceback text masked on the LR portal route, the IDU sync route (including the scraper's own `error` field) and `/idu/start` (`message`, `result.error`). Keys unchanged.
  - `backend/scrapers/landregistry/scraper.py`: five credential prints replaced by one "credentials source" line.
  - `backend/main.py`: installs the `uvicorn.access` filter. No Uvicorn or supervisord flag changed.
  - `backend/app/core/redaction.py` (new): `redact`, `redact_fields`, `StripQueryFromAccessLog`, `install_access_log_filter`. It masks the request's username and password and the non-empty values of `LAND_REGISTRY_USERNAME`/`_PASSWORD`, `IDU_USERNAME`/`_PASSWORD` and `OTP_EMAIL_PASS`, each as given, stripped and URL-encoded, if at least 4 characters.
  - `.dockerignore`: excludes `backend/.env`, `**/.env`, `backend/venv/`, `**/__pycache__/`, `backend/output/`, `backend/downloads/`, `backend/chrome_profile/`, `backend/debug/`. Checked first: `.env` reaches the container through Compose's `env_file`; the four data folders are volumes or created at runtime; the proxies file stays in the build.
  - `backend/scratch/debug_idu_address.py`, `backend/scratch/test_bg_epd.py` (manual scripts, not routes): stopped logging the OTP code and the LR BG username.
  - `backend/tests/test_stage1_secrets.py` (new): 21 tests.
- **Step 8 inspection, no change needed:** the IDU API code already masks its client secret and tokens (`IDUApiClient._redact`, `add_secret`), and its catch-all returns no exception text; no code enables `http.client` debug output; `urllib3`/`botocore` stay capped at WARNING. Log lines *inside* the IDU and LR scrapers are not passed through `redact`: inspected, Playwright errors do not echo filled-in values and no URL carries credentials (residual risk below).
- **Tests:** the 21 Stage 1 tests pass, with pytest and with plain `python -m unittest tests.test_stage1_secrets`. They use sentinel credentials, fake scrapers, `load_dotenv` disabled and 127.0.0.1 only: no real credentials, no paid calls, no browser, no IDU login/OTP, no external service. Proof they catch the leaks: run against a scratch copy holding the pre-Stage-1 `service.py`, `landregistry/scraper.py` and `main.py`, all 10 leak tests failed and the 11 helper/unit tests passed.
- **Full suite after Stage 1:** 331 collected, **331 passed, 0 failed, 0 skipped, 19 subtests** (310 baseline + 21). This is the new regression baseline.
- **Access log under `--workers 2` (PR12), Windows:** a real `uvicorn main:app --host 127.0.0.1 --workers 2` started two workers; 8 requests with sentinel credentials in the query string gave 8 path-only access lines, with no query string and no sentinel in the process output; no process was left running. Against the pre-Stage-1 `main.py` the same test failed (0 of 8 path-only lines).
- **Linux: PENDING.** *(Superseded 2026-12-25: verified in WSL2 in batch V, §C.15.10.)* This machine has no Linux environment (WSL has no distribution installed; no Docker CLI). The user then approved the §11.6 throwaway-container run (2026-12-23). Claude's attempt stopped at SSH: `abdul@192.168.80.52` refused key login (`Permission denied (publickey,password)`), and a password cannot be entered non-interactively. Nothing reached the server: no file copied, no container started. The test package is prepared on the laptop; the user runs §11.6. **Deferred by the user's decision (2026-12-23):** Linux verification is skipped for now, and work proceeds to Stage 2. No further SSH, WSL or Docker Desktop attempts are made for it. It stays PENDING, not passed.
- **Existing uncommitted work:** features A (IDU login guard), B (IDU REST API) and C (Rightmove) unchanged; each of their files' diffs is byte-identical to before Stage 1, and the untracked files' fingerprint is unchanged. Stage 1 shares only `service.py` with B and C, in separate parts of the file. Pre-Stage-1 copies are kept outside the repository so Stage 1's own diff can be shown separately. The OTP-code logging fix lives in feature A, so it reaches the server only with A.
- **Remaining risks (user actions, not done by Claude):**
  1. **Historical logs may contain exposed credentials.** The old dump masked only variable names containing PASSWORD, SECRET or KEY, so `OTP_EMAIL_PASS`, the LR/IDU usernames and any other such value were printed on every LR portal request. Rotate `OTP_EMAIL_PASS` (step 5) and decide what to do with existing container/supervisord logs.
  2. **Old Docker images may contain `backend/.env`.** After the next normal deploy, remove old images and build cache and rotate what they held (step 9).
  3. **nginx still logs query strings** (step 7, D20, Q13). CAT calls through nginx (PR16, answered), and CAT's query strings carry personal data: names, date of birth, address, email, phone. nginx's access log records all of it on every CAT request. Uvicorn's access log no longer does.
  4. **Redaction covers known credentials only:** the request's own values and the five env variables above, at least 4 characters. Other secrets, and text logged inside the scrapers, are not masked.
- **Correction found while checking PR16:** CAT sends **no** `username`/`password` query parameters (IDU and LR use the server's env credentials), and neither does this repo's frontend. The routes still *accept* them, so the access-log filter and the redaction remain needed for any caller that does. Two code comments written in Stage 1 (`main.py`, `app/core/redaction.py`) said CAT sends credentials as query parameters. **Corrected 2026-12-23 (approved, comments only):** they now say the LR and IDU routes *accept* credentials as query parameters, CAT does not send them but other callers may, and CAT's query strings carry personal data. No logic changed; afterwards the 21 Stage 1 tests and the full suite (331 passed, 19 subtests) still pass.
- **Outstanding before Stage 1 is closed:** the Linux run (§11.6), deferred by the user on 2026-12-23 (work continues meanwhile); the user's decision on committing A, B and C before Stage 1; the user's actions 1–3 above.

---

### Stage 2: Unique evidence filenames

**Why:** P7. Under concurrency, two jobs in the same second overwrite each other's screenshot or PDF, locally and in S3.

**What:** add a tiny helper (in `backend/scrapers/common/`, e.g. a NEW `backend/scrapers/common/naming.py`, proposed) that returns `f"{prefix}_{YYYYmmdd_HHMMSS}_{uuid4().hex[:8]}{ext}"`. Use it at every evidence/output filename site that currently uses only `strftime("%Y%m%d_%H%M%S")`:

- `scrapers/counciltax/scraper.py` 194
- `scrapers/eiir/scraper.py` 220-221 (`eiir_{ts}.png`)
- `scrapers/idu/scraper.py` 760, 858, 989 (**deferred by the user, 2026-12-23**, with the IDU integration; also the `IDU-{_ts}.pdf` fallback at 818 and `IDU-{search_id}.pdf`)
- `scrapers/landregistry/scraper.py` 583, 637, 657
- `scrapers/landregistry_bg/service.py` 182, 236
- `scrapers/listentotaxman.py` 278, 1100 (also `output/taxman_{salary}.json` at ~1108-1110 collides on equal salaries: **left unchanged by the user's decision, 2026-12-23; recorded for Stage 11**)
- `scrapers/lps/scraper.py` 103
- `scrapers/mouseprice_scraper.py` 413, 432
- `scrapers/nationwide/scraper.py` 206
- `scrapers/parkers/scraper.py` 393, 427
- `scrapers/propertydata/evidence.py` 141 (currently embeds the postcode slug. Keep the slug if CAT relies on it, but append the uuid)
- `scrapers/rightmove/scraper.py` 731, 741 (**deferred by the user, 2026-12-23**)
- `scrapers/child_maintenance/scraper.py` 561, 621 (230 already uses `%f` for the profile dir and is handled in Stage 11)

**Rules:** keep each existing prefix and extension, so URLs stay recognisable to CAT. Only the suffix gains `_xxxxxxxx`. Do not change how URLs are returned. Leave `app/scrapers/base.py` (dead code) alone.

**Tests:** unit-test the helper (format, uniqueness across 1000 calls in the same second). Run the full suite. If existing tests assert exact filenames, update their expected pattern only.

**Acceptance:** no evidence filename depends only on second-resolution time. The suite is green.

**Stage 2 status: implemented and tested on Windows, 2026-12-23. Not committed, not deployed. Linux not run (pure Python; same deferral as Stage 1).** Approved decisions applied: 8-hex suffix; IDU and Rightmove deferred; `taxman_{salary}.json` unchanged (Stage 11); `API_DOCUMENTATION.md` not modified; features A, B and C unchanged.

- **Helper (new): `backend/scrapers/common/naming.py`.**
  - `evidence_name(prefix, ext, utc=False)` returns `f"{prefix}_{YYYYmmdd_HHMMSS}_{8 hex}{ext}"`.
  - `unique_stamp(utc=False)` returns `YYYYmmdd_HHMMSS_{8 hex}`. Call it **once per job** when several files of that job must share a name stem.
  - The suffix is `uuid.uuid4().hex[:8]`, drawn from `os.urandom`. There is no shared state and no lock, so it is safe from many threads and from both Uvicorn workers.
  - `utc=True` stamps with `datetime.now(timezone.utc)`; the default stamps with local `datetime.now()`. Each site keeps the clock it used before.
  - The timestamp text (`%Y%m%d_%H%M%S`) and every prefix and extension are unchanged; only `_xxxxxxxx` is added before the extension.
  - No new dependency.
- **Sites changed (11 files, 18 sites):**

  | File | Site | Clock | Before → after (example) |
  |---|---|---|---|
  | `counciltax/scraper.py` | screenshot | local | `counciltax_20261223_120000.png` → `counciltax_20261223_120000_3fa9c2d1.png` |
  | `eiir/scraper.py` | `_capture_screenshot` | local | `eiir_…_120000.png` → `eiir_…_120000_xxxxxxxx.png` |
  | `lps/scraper.py` | screenshot | local | `lps_…png` → `lps_…_xxxxxxxx.png` |
  | `nationwide/scraper.py` | screenshot | local | `nationwide_…png` → `nationwide_…_xxxxxxxx.png` |
  | `parkers/scraper.py` | result screenshot; `_take_error_screenshot` | local | `parkers_…png`, `{name_prefix}_…png` → same with suffix |
  | `landregistry/scraper.py` | register and title plan PDFs | **UTC**, one `unique_stamp(utc=True)` per job, shared by both | `{title}_register_20261223_110000.pdf` → `{title}_register_20261223_110000_xxxxxxxx.pdf`; the title plan carries the same stamp |
  | `landregistry/scraper.py` | result screenshot; `_take_error_screenshot` | local | `landregistry_…png`, `{name_prefix}_…png` → same with suffix |
  | `landregistry_bg/service.py` | `_save_documents` | local, one `unique_stamp()` per order, shared by every document | `BG_DN100_register_{ts}.pdf`, `BG_DN100_title_plan_{ts}_1.pdf` → `{ts}` gains the suffix |
  | `landregistry_bg/service.py` | `_render_preview` | local | `landregistry_bg_DN100_…png` → same with suffix |
  | `listentotaxman.py` | inline screenshot; `_take_screenshot` | local | `taxman_…png`, `taxman_30000_…png` → same with suffix |
  | `mouseprice_scraper.py` | `save_html`; `_save_screenshot` | local | `{label}_…html`, `mouseprice_{label}_…png` → same with suffix |
  | `propertydata/evidence.py` | `render_evidence` | local | `propertydata_SW1A1AA_…png` → same with suffix |
  | `child_maintenance/scraper.py` | screenshot; PDF | **UTC** | `child_maintenance_…png` / `.pdf` → same with suffix |

  - Files that were separate before stay separate, each with its own stamp: Child Maintenance screenshot vs PDF; Mouseprice HTML vs PNG; LR portal screenshot vs its PDFs.
  - URL and response formats are unchanged: S3 key `screenshots/{filename}`; local `/api/files/landregistry/…`, `/api/files/screenshots/…` and `/static/screenshots/…`.
  - `app/core/s3.py` is unchanged. The now-unused inline `import time as _time` lines were left in place to keep the diff minimal.
- **Deferred (approved):**
  - `scrapers/idu/scraper.py` (760, 818 `IDU-{_ts}.pdf` fallback, 858, 989) and `IDU-{search_id}.pdf`, with the IDU integration.
  - `scrapers/rightmove/scraper.py` (731, 741).
  - Neither file was modified (SHA-256 unchanged).
- **Excluded:**
  - `output/taxman_{salary}.json`: unchanged; recorded for Stage 11.
  - `app/scrapers/base.py`: dead code.
  - Child Maintenance `run_id` (230; it has `%f` and names a temp profile, Stage 11a).
  - `debug/*_last.html` (11c).
- **Tests: `backend/tests/test_naming.py` (new, 29 tests).** All clocks (the helper's, each scraper module's `datetime`, and `time.strftime`) are frozen to one second: local 12:00:00, UTC 11:00:00, so the clock used is visible. No browser, network, S3 or login: Playwright, S3 and `requests` are mocked, `load_dotenv` is disabled, and all files go to temp dirs.
  - **Helper (9):**
    - exact format;
    - prefix and extension preserved;
    - timestamp text unchanged;
    - 1,000 calls in one frozen second are unique;
    - 16 threads × 250 calls are unique;
    - local vs UTC (frozen and real clocks);
    - no unsafe characters.
  - **Per site, through the real code (15):**
    - EIIR `_capture_screenshot`;
    - Council Tax `_fetch_council_tax_html`;
    - LPS `scrape`;
    - Nationwide `_sync_scrape`;
    - Parkers `valuate_by_reg` and `_take_error_screenshot`;
    - LR portal `_take_error_screenshot`;
    - LR BG `_save_documents`: one order shares one stamp, two orders differ, nothing is overwritten;
    - LR BG `_render_preview`: S3 and local fallback;
    - PropertyData `render_evidence`: S3 and local fallback;
    - Taxman `_take_screenshot`, plus `taxman_{salary}.json` unchanged;
    - Mouseprice `save_html`: no overwrite;
    - Mouseprice `_save_screenshot`.

    Each test makes two jobs in the same second and asserts different names in the expected format.
  - **Structural (5, AST):** for steps a mocked browser cannot reach:
    - Child Maintenance screenshot and PDF (`utc=True`);
    - the LR portal result screenshot;
    - the LR register and title plan sharing one `unique_stamp(utc=True)`;
    - Taxman's inline screenshot;
    - a scan showing no bare `%Y%m%d_%H%M%S` is left under `scrapers/` outside `naming.py` and the deferred IDU and Rightmove files.
- **Results:**
  - New tests: 29 passed (pytest and `python -m unittest tests.test_naming`).
  - Relevant existing tests (EIIR, LR BG service, PropertyData): 78 passed, 19 subtests.
  - **Full suite (`scrapers tests`): 360 collected, 360 passed, 0 failed, 0 skipped, 19 subtests** (331 + 29). This is the new regression baseline.
- **Regression proof:** the same tests were run against a scratch copy holding the pre-Stage-2 versions of the 11 files. Result: **19 failed, 10 passed**.
  - The 10 that pass are the 9 helper tests and the unchanged taxman JSON check.
  - The 14 behavioural failures are the collision itself, e.g. `names collided: ['eiir_20261223_120000.png', 'eiir_20261223_120000.png']`; LR BG: `orders collided` (the second order overwrote the first order's PDFs).
  - The 5 structural tests fail because the old code does not use the helper.
- **Working tree:**
  - The per-file diffs of every feature A/B/C file are byte-identical to the pre-Stage-2 snapshot.
  - The untracked-file fingerprint (excluding this guide and the files created in Stages 1–2) is still `b3f3a7c30ce9e567`.
  - `idu/scraper.py` and `rightmove/` SHA-256 are unchanged.
  - Line endings are preserved.
- **Incident during Stage 2 testing (2026-12-23), reported to the user.** One full-suite run was started as a bare `pytest` from `backend/` instead of `pytest scrapers tests`. Bare `pytest` also collects `backend/scratch/test_*.py`, which are manual scripts that act at import:
  - `scratch/test_taxman.py` ran a **live, visible (`headless=False`) listentotaxman.com scrape** using the script's own dummy input (£2,200/month, no personal data). It wrote `backend/output/taxman_2200.json` (gitignored; left in place). With `screenshot=True` it **may have uploaded one screenshot to the S3 bucket configured in `backend/.env`**, named `taxman_20261223_1918xx_xxxxxxxx.png` (local time, about 19:18–19:19). This was not checked, because checking would need another S3 call. Thanks to the suffix it could not overwrite an existing object.
  - `scratch/test_bg_epd.py` opened a connection to the LR Business Gateway **test** stub (`bgtest.landregistry.gov.uk`). It failed at TLS certificate verification (laptop antivirus interception) before any request was sent: no enquiry, no order, no charge.
  - Collection then stopped, so no other scratch code ran (`scratch/test_child_maintenance.py` only defines a function).
  - **Safeguard (approved and implemented 2026-12-23):** a new `backend/pytest.ini` with `testpaths = scrapers tests`. There was no earlier pytest configuration anywhere in the repo. A bare `pytest` run from `backend/` now collects the same 360 tests as `pytest scrapers tests` and never imports `scratch/`. This was proved first in a throwaway tree whose `scratch/test_*.py` only writes a marker file.
    - **Limit:** `testpaths` applies only when pytest is run from `backend/` with no paths. Bare `pytest` from the **repo root**, or `pytest backend`, still collects `backend/scratch/`. Closing that gap needs a further approved change, e.g. `collect_ignore = ["scratch"]` in a `backend/conftest.py`.
- **Remaining risks:**
  1. Three steps are covered only by structural tests, because a mocked browser cannot reach them: the Child Maintenance screenshot and PDF, the LR portal register/title plan/result screenshot, and the Taxman inline screenshot. Each is a one-line change, but none was exercised end to end (no live runs, by decision).
  2. S3 evidence URLs stay public and unauthenticated (CAT fetches them without auth). A 32-bit suffix makes names harder to guess, but it is **not** access control.
  3. Names still carry personal or case data, because prefixes are preserved by decision: the salary (`taxman_{salary}`), the postcode (PropertyData; Mouseprice labels), the title number (LR, LR BG).
  4. IDU and Rightmove evidence can still collide under concurrency until their deferred change is made.
  5. `output/taxman_{salary}.json` is still overwritten by two jobs with equal salary (Stage 11).
  6. Collision odds: with 32 random bits, n names with the same prefix in one second collide with probability ≈ n²/2³³ (about 1 in a million at 100 per second).
  7. Not verified on Linux. The code is pure Python and platform-independent.

---

### Stage 3: IMAP socket timeout (IDU OTP)

**Why:** P4. A hung IMAP server blocks an IDU thread indefinitely.

**What:** `backend/scrapers/idu/otp_email.py` 161 and 163: pass `timeout=` to `imaplib.IMAP4_SSL(host, port, timeout=…)` and `imaplib.IMAP4(host, port, timeout=…)` (supported since Python 3.9). Use a NEW env var `OTP_IMAP_TIMEOUT` (default 30 s), added to `.env.example`. Make sure a timeout (`socket.timeout` / `TimeoutError` / `OSError`) is treated like an existing IMAP failure, so the current 120 s OTP poll loop (`scrapers/idu/scraper.py` 180-258) continues or fails as it does today, not with a new exception type escaping.

**Tests:** mock `imaplib.IMAP4_SSL`, assert `timeout` is passed, and assert that a raised `TimeoutError` follows the existing failure path. **Do not connect to the real mailbox.** Run the full suite, including `scrapers/idu/tests`.

**Acceptance:** both constructors receive a timeout, failure handling is unchanged, and the suite is green.

**Stage 3 status: implemented and tested on Windows, 2026-12-23. Not committed, not deployed. Linux: PENDING (not run).**

- **Scope approved by the user (2026-12-23):** this touches feature A's uncommitted files, by explicit exception.
  - **(A)** `backend/scrapers/idu/otp_email.py`: timeouts, a monotonic budget, each operation capped by what is left of it, and safe cleanup.
  - **(B)** One line in feature A's untracked `scrapers/idu/tests/test_login_guard.py`: the fake mail class accepts `**kwargs`.
  - **(C)** `OTP_IMAP_TIMEOUT=30` in `backend/.env.example`.
  - **(D)** Tests and this note.
- **What changed in `otp_email.py`:**
  - `_imap_timeout()` reads `OTP_IMAP_TIMEOUT` and requires a positive, finite number of seconds; the default is 30. A missing or empty value gives 30 silently. Text, 0, negative, `nan` and `inf` give 30 with one WARNING, which never contains the raw value.
  - The 120 s budget is now measured on `time.monotonic()`.
  - `_time_left(limit, deadline)` returns `min(limit, deadline − now)`. The constructors get `timeout=_time_left(...)`, keyword-only for `IMAP4_SSL`. Nothing connects when that value is 0 or less.
  - The real `imaplib.IMAP4` / `IMAP4_SSL` are used through a small mixin, `_BudgetedIMAP`, which overrides imaplib's documented override points `read`, `readline` and `send`. Before every send and every read it sets the socket timeout to `_time_left`, and it raises `TimeoutError` instead of starting I/O once the budget is spent.
  - STARTTLS keeps the bound: its handshake runs under the timeout set for the STARTTLS reply.
  - `_close()` replaces the bare `logout()`. LOGOUT is bounded like any operation and is not sent after the deadline; if it fails, the socket is closed locally. After a failed LOGIN, or a failed STARTTLS, the socket is closed locally **without** LOGOUT. Before, no LOGOUT was sent after a failed login either; the socket was simply left for Python to close later.
  - Unchanged: a timeout is a `TimeoutError`/`OSError`, caught by the existing `except Exception` in the poll loop, which logs, sleeps `poll_interval` and retries; after the budget, the function returns `None` with the same "OTP not found" explanation.
    - Callers are untouched. `IDUScraper._full_login` still raises the same `LoginFailedError`.
    - Also unchanged: OTP search and extraction (`_poll_once`, `_code_folders`, `_headers`, the patterns, sender rules, `\Seen` marking), the function signature, poll intervals, the login guard, cooldowns and the cross-process login lock.
    - `socket.setdefaulttimeout` is not used.
- **Proof that feature A's content is intact:** the privacy plugin blocks copying this file, because it contains a personal address. So the pre-change git blob hash was recorded (`0268c0be`). Undoing only the Stage 3 edits gave exactly that hash, twice, and re-applying them gave `df2abacb`.
- **Tests: `backend/tests/test_stage3_imap_timeout.py` (new, 29).** No real mailbox; the only network use is a scripted IMAP server on 127.0.0.1.
  - Config: missing, empty, invalid, zero, negative, `nan` and `inf` values; valid values.
  - Constructor timeouts: `IMAP4_SSL` and `IMAP4`, with STARTTLS still called before LOGIN; the cap by the remaining budget; `_time_left`; per-I/O arming.
  - Nothing starts after the deadline: no connect, no send/read, no new poll, no LOGOUT.
  - Mocked timeouts at connect, login, poll and logout, a rejected login, STARTTLS failure, and cleanup errors. Each checks retry or return, and which of `logout` and `shutdown` was called.
  - Real imaplib over local sockets:
    - the full exchange still returns the code;
    - "no TraceSmart email" is still explained;
    - stalls at the greeting, the TLS handshake, the STARTTLS handshake, LOGIN, SELECT and LOGOUT are each bounded, with no network operation after the deadline;
    - the code is kept when LOGOUT stalls;
    - a budget shorter than the limit caps every operation.
  - The real `_full_login` with a mailbox that only times out raises the same `LoginFailedError` message, and its call to `fetch_otp_from_email(poll_interval=5.0, timeout=120.0)` is unchanged.
  - Every test also checks that the default socket timeout stays `None` and that no password or code reaches the log.
- **Results:**
  - Stage 3 tests: 29 passed, three runs in a row (about 12.5 s each), and under `python -m unittest`.
  - IDU + IDU API + Stage 1 tests: 219 passed.
  - **Full suite (`scrapers tests`): 389 collected, 389 passed, 0 failed, 0 skipped, 19 subtests** (360 + 29). This is the new regression baseline. A bare `pytest` (with `pytest.ini`) gives the same result.
- **Regression proof against the pre-Stage-3 code** (restored in place by hash, then re-applied):
  - 13 of the 19 non-socket tests fail.
  - The 6 that pass are the behaviour-preservation tests (retry after connect timeout, rejected login, logout-and-retry after a poll timeout, cleanup errors, no poll after the budget, and `LoginFailedError`); they must pass on both versions.
  - A single stalled-LOGIN test with a 1.2 s budget was still blocked after 25 s and was killed (exit 124). That is the indefinite hang this stage removes.
- **Why the one-line test change was needed:** with the Stage 3 code and the fake's old strict signature `(host, port)`, all 6 of feature A's mail tests fail (shown in memory, without editing the file). With `**kwargs` all 96 IDU tests pass, and their assertions are unchanged.
- **Working tree:**
  - Apart from the approved changes, every tracked per-file diff is identical to the pre-Stage-3 snapshot.
  - `.env.example` gained only the two `OTP_IMAP_TIMEOUT` lines; feature B's and C's blocks are untouched.
  - `test_login_guard.py` differs by one line. With its pre-Stage-3 copy substituted, the untracked fingerprint is still `b3f3a7c30ce9e567`.
  - `idu/scraper.py` and Rightmove are unchanged.
- **Behaviour at the edge (intended, approved):**
  1. A poll still running when the 120 s budget ends is now cut off at the deadline, because nothing starts after it. Before, a poll started at 119 s could run past 120 s and still return a code.
  2. When the budget runs out mid-poll, the existing warning reads `Unexpected error reading email: OTP email time budget used up — retrying...` before the usual "OTP not found" line. That is the existing log path, with a new reason text.
- **Limits (documented, not fixed):**
  - A socket timeout bounds each blocking call (connect, one `recv`, one `send`), not a whole reply. A server trickling bytes can stretch one reply within the limit per call, though no new operation starts after the deadline.
  - The DNS lookup before connecting is not covered by socket timeouts.
  - The worst case after the deadline is about one in-flight blocking call, at most `min(OTP_IMAP_TIMEOUT, time left)`, plus `poll_interval`.
  - Pre-existing and out of scope: `imaplib.starttls()` uses a default SSL context that does not verify the server certificate (plain-IMAP + STARTTLS deployments only; production uses SSL on port 993 per `.env.example`).
- **Linux:** not run. The code uses only the standard library and is platform-independent. The 29 tests are local-only and can join the §11.6 throwaway-container run.

---

### Stage 4: Observability (request and job timing)

**Why:** P11. Needed to size limits from evidence and to verify Stages 5–10.

**What:**

1. `backend/main.py`: add an HTTP middleware that logs one line per request: method, **path without query string** (query strings contain credentials and personal data), status, duration in ms. Skip `/static` and `/files` to limit noise.
2. Job-level timing is added in Stage 5 inside `run_browser_job` / `run_api_job`: `job=<name> kind=<browser|api> queue_wait_ms=… run_ms=… total_ms=… outcome=<ok|error|busy|timeout|cancelled_while_running> slot=<i>`. `outcome=error` means the result carried `error` (not only exceptions), so success, failure, timeout and busy can be counted per scraper.
3. Use the existing `logging` setup (`main.py` basicConfig). Never log names, postcodes, addresses, NI numbers, plates or salaries.
4. **Periodic stats line (lightweight, added with Stage 5's `stats()`):** every `SCRAPER_STATS_LOG_SECONDS` (default 60, 0 = off), each worker logs one line: running and waiting counts per pool, and the number of Chromium processes in the container (counted cheaply from `/proc/*/comm` on Linux; skipped on Windows). It runs as one small asyncio task started by `concurrency.start()` and stopped by `concurrency.shutdown()` (§2.10). *Clarified (L7):* it is therefore **built in Stage 5** (tested by calling `start()`/`shutdown()` directly) and **runs in production only from Stage 6**, the first stage that wires the lifespan. Stage 4 itself delivers only steps 1, 2 (format), 3 and 5. No new dependency unless already installed, no PII.
5. **Percentiles offline:** a small script (proposed `backend/tools/job_stats.py`) that reads the log lines from a file or stdin and prints count, p50, p95, p99 and max of `queue_wait_ms`, `run_ms` and `total_ms`, and outcome counts, per job name. Averages alone are not reported. It is run by hand on a copy of the logs; it is not a service.
6. **Constraints:** no Redis, no metrics server, no new container, no new monitoring service or endpoint. Container CPU/memory stay with the existing read-only server monitor (§3).

**Tests:** use the FastAPI `TestClient` against a trivial route (or `/` if one exists). Assert that the log line has method, path, status and duration, and that it **excludes** the query string. Test the stats script on a fixture log (percentiles and counts correct). The stats line is tested in Stage 5. Run the full suite.

**Acceptance:** each API request produces one timing log line with no query string or PII; the offline script produces per-job percentiles. The suite is green.

**Stage 4 status: implemented and tested on Windows, 2026-12-23. Not committed, not deployed. Linux: PENDING (not run).**

- **Decisions approved by the user (2026-12-23):**
  1. Direct ASGI tests and a Uvicorn subprocess test; `httpx` not installed. The "Tests" paragraph above names the FastAPI `TestClient`; that needs `httpx`, which is not installed, so it was replaced as approved. There is also no `/` route: `/core/` and `/core/health` are the trivial routes.
  2. Log Starlette route templates, never raw request paths.
  3. `<unmatched>` when no route matched.
  4. `job_stats.py` reads both the Stage 4 request lines and the Stage 5 job format of step 2.
  5. No environment-variable off switch; removing it is one line in `main.py`.
  6. This status block.
- **Files:**
  - New: `backend/app/core/request_timing.py`, `backend/tools/job_stats.py`, `backend/tests/test_stage4_request_timing.py` (37 tests), `backend/tests/test_job_stats.py` (24 tests).
  - Follow-up: `backend/tests/test_stage1_secrets.py`, test harness only (see the Windows note below).
  - Changed: `backend/main.py`, 6 added lines after the CORS block (blank line, two comment lines, import, `app.add_middleware(RequestTimingMiddleware)`, blank line). Nothing else in it changed.
  - Not touched: `urls.py`, `service.py`, scrapers, features A/B/C, frontend, `.env.example`, Docker, Compose, supervisord, nginx, CAT.
- **The line** (logger `app.request_timing`, level INFO, through the existing `basicConfig`). A real sample from `uvicorn main:app --workers 2` on 127.0.0.1:
  ```
  2026-12-23 20:47:33,235 - app.request_timing - INFO - request method=GET route=/core/health status=200 duration_ms=34 outcome=ok
  2026-12-23 20:47:33,262 - app.request_timing - INFO - request method=GET route=<unmatched> status=404 duration_ms=1 outcome=ok
  ```
  - `route`: the matched route's template (`/scrapers/idu/result/{session_id}`), never the request path; `<unmatched>` otherwise.
  - `method`: one of the standard HTTP methods, otherwise `OTHER`, because the method is free text from the client.
  - `status`: what the app sent. It is `500` when the app raised before sending (Starlette's `ServerErrorMiddleware` then sends that 500), and `0` when cancelled before a response started.
  - `outcome`: `ok`, `error` (raised) or `cancelled`.
  - `duration_ms`: from the request reaching the middleware until the app returns.
  - Never logged: query string, path values, headers, body, client address.
  - Not timed: `/static`, `/static/…`, `/files`, `/files/…`, with exact boundaries (`/staticx`, `/files-old` are timed).
- **Design:**
  - It is plain ASGI, not `@app.middleware("http")`. It never reads or changes a message: it only notes the status from `http.response.start` and forwards the same message object.
  - Exceptions and cancellations are re-raised unchanged. A logging failure is swallowed, so it never fails a request and never replaces the app's exception.
  - No shared state, lock, thread or task: each worker logs its own requests.
  - It is the outermost user middleware (outside CORS). FastAPI 0.162 puts its own `ExceptionTelemetryMiddleware` between it and `ServerErrorMiddleware`.
  - Uvicorn's access line is unchanged and still comes first; the Stage 1 filter is untouched.
- **Route templates and included-router prefixes (found in Stage 4, fixed in the Stage 4 follow-up the same day).**
  - FastAPI 0.162.5 keeps an included router nested, so the matched route's own `scope["route"].path` lacks its router's include prefix. The first version therefore logged the four routes of the prefixed routers as `/`, `/health`, `/login`, `/register`.
  - **Fix:** the full template comes from the public `app.url_path_for(route.name, **{p: "{p}"})`. Each path parameter is given its own `{name}` placeholder, so only the route's name and parameter names, both from the code, are used. No private FastAPI internals; nothing from the request.
  - It is resolved once per route and cached (keyed by `id(route)`, because Starlette routes define `__eq__` and are unhashable).
  - **Fallback:** if the lookup fails, or its result does not end with the route's own template (two routes sharing a name), the route's own template is used. It is never the request path.
  - Now: `/core/`, `/core/health`, `/auth/login`, `/auth/register`, and all scraper routes unchanged (e.g. `/scrapers/idu/result/{session_id}`).
  - **Limits:**
    - A route whose parameter has a non-string convertor (`{id:int}`) falls back to its own template; none exists here.
    - Two routes sharing a name *and* a template suffix under different prefixes would both get the first one's prefix. In this app only `serve_landregistry_file` is registered twice, with the same path, and `/files` is not timed.
    - In a plain Starlette `Mount`, a path that enters the mount but matches nothing in it is recorded with the `Mount` as its route, so its prefix (code) is logged. Here the only `Mount` is `/static`, which is not timed; FastAPI's included routers give `<unmatched>`.
  - `url_path_for` behaves the same whether a FastAPI version nests included routers (0.162) or flattens them (older), so the logged names do not depend on that difference.
- **Edge behaviour (documented, not changed):** a client that leaves before the reply (nginx gives up after 300 s) does not stop the job. Uvicorn silently drops the late response, so the line shows the app's status and full duration, which the client never saw. The job-level `cancelled_while_running` outcome (Stage 5) is where this is counted.
- **Pre-existing, out of scope:** Uvicorn's own access line still shows the raw path (for example the text of a mistyped URL) and the client address, as it always has. The new line adds neither.
- **Offline script:**
  - Usage: `python tools/job_stats.py api.log` or `docker logs <container> 2>&1 | python tools/job_stats.py`.
  - It groups request lines per method and route (`duration_ms`) and job lines per job name (`queue_wait_ms`, `run_ms`, `total_ms`).
  - Extra `key=value` fields are allowed (Stage 10's `truncated`, `pages_read`). A timer missing from a line is left out of that timer's numbers, not counted as 0.
  - It prints count, outcome counts and nearest-rank p50/p95/p99/max, with no averages.
  - It skips other lines, counts malformed timing lines, and handles empty input and single samples.
  - It uses the standard library only and runs under `python -I`; it reads only its input, with no network.
- **Tests (all local; no scraper, browser, mailbox, paid API or external call):**
  - Real `main.app` driven through ASGI, imported with `load_dotenv` and `basicConfig` disabled:
    - registration and order;
    - the line for `/core/health` and `/core/`;
    - the four prefixed-router routes (`/core/`, `/core/health`, `/auth/login`, `/auth/register`) called for real log their full templates;
    - the template lookup runs once per route (cached);
    - query, header, cookie and client-address sentinels never logged;
    - the path-parameter route logs its template (service file access mocked);
    - every scraper route logs its full template (route handlers stubbed, every `run_*` service entry point replaced by a raising stub as a fail-safe, and a probe proving interception first);
    - unmatched paths, including under the `/core`, `/auth` and `/scrapers` prefixes and slash redirects, give `<unmatched>`;
    - an unusual method gives `OTHER`;
    - `/static` and `/files` are not timed, look-alike prefixes are;
    - 9 request shapes (including CORS preflight, allowed and refused origins, 404, 405, 307, HEAD) give identical ASGI messages with and without the middleware.
  - Template resolution: placeholders passed to `url_path_for`; each fallback (lookup error, a same-named route, a result with a space, no `app` in scope) gives the route's own template, not the request path; no route gives `<unmatched>`; the cache works with unhashable Starlette routes; a plain Starlette `Mount` (full template under the mount, shared name, `int` parameter).
  - In-test apps:
    - the body reaches the app unread;
    - streaming chunks pass unchanged;
    - message objects are forwarded as-is;
    - lifespan and websocket pass through silently;
    - an exception before or after response start;
    - `ServerErrorMiddleware` still sends its 500;
    - cancellation;
    - `HTTPException`;
    - a raising `logger.info` or log handler never fails the request or replaces its exception;
    - three overlapping requests (async, and `run_in_executor` threads like the scrapers) are each timed independently and overlap in wall time.
  - `uvicorn main:app --workers 2` on 127.0.0.1:
    - the real format and logger;
    - one line per request from two worker processes;
    - no line for `/files` or `/static`;
    - no sentinel or `?` in timing lines;
    - Stage 1 access lines still present and query-free;
    - no worker left running;
    - `job_stats.py` reads that real output with no malformed lines and one group per template.
  - `job_stats.py`: full templates of prefixed routes group separately; exact percentiles and outcome counts on a fixture log, malformed lines, a hostile 20 000-token line parsed in under 2 s, empty input, file, stdin and `-`, several files, undecodable bytes, a standalone `python -I` run, and imports limited to the standard library.
- **Results (Windows, Python 3.12.10, FastAPI 0.162.5, Starlette 1.10.0, Uvicorn 0.54.0):**
  - Baseline before any change: 389 passed, 19 subtests.
  - New tests: 53 passed.
  - With the middleware registration blocked in memory, 12 of the 13 real-app tests fail (33 failures counting subtests); the 13th checks that `/static` and `/files` produce no line, which holds either way.
  - Stage 1–4 tests plus the IDU, IDU API and Rightmove suites: 350 passed, 32 subtests.
  - First version: full suite 442 collected, 442 passed, 51 subtests (389 + 53), three complete runs.
  - **After the follow-up: 450 collected, 450 passed, 0 failed, 0 skipped, 65 subtests** (389 + 61), three complete runs of the unchanged command in the normal shared console, none interrupted. All 442 earlier test IDs are still present; 8 were added. This is the new regression baseline.
  - Follow-up checks:
    - The 7 new route-template tests plus the existing scraper-route test, run against the pre-fix template logic loaded in memory: 5 of the 6 run fail; the scraper-route test passes on both (scraper names unchanged).
    - Stage 1's two-worker test passed 10 times in a row and Stage 4's 5 times, each in the shared console, the runner surviving every time.
    - Stage 1–4 tests plus the IDU, IDU API and Rightmove suites: 358 passed, 46 subtests.
- **Windows test-runner hazard (production unaffected; fixed in the tests):**
  - Uvicorn on Windows stops a worker with `os.kill(worker_pid, CTRL_BREAK_EVENT)`. A worker is not a process-group leader, so the break can reach every process on the console, including the pytest runner and the shell that started it.
  - Seen as runs killed with no summary (exit 58 / `STATUS_CONTROL_C_EXIT`), including one baseline attempt before any Stage 4 change, during Stage 1's `UvicornAccessLogProcessTest`.
  - Both two-worker tests (Stage 4's from the start; Stage 1's in the follow-up, approved) now give the server its own hidden console (`CREATE_NO_WINDOW`) and stop it with `taskkill /T /F`, never a console break. Stage 1's assertions are unchanged; only its start flags and its shutdown call changed.
  - Linux uses SIGTERM and is not affected.
  - The first version's three complete runs had to be run in a separate hidden console with the runner ignoring `SIGBREAK`. That is no longer needed.
  - In one of the killed runs, Stage 1's `IduStartTests::test_complete_result_error_field_is_masked` showed one failure whose details were lost with the run. It has not reproduced since: 15 repeats of the Stage 1 file and every later full run passed. It is timing-sensitive (a background thread polled for up to 10 s), and no Stage 4 code runs before it.
- **FastAPI version policy (read-only investigation, follow-up):**
  - Local: FastAPI 0.162.5, Starlette 1.10.0, Uvicorn 0.54.0, installed 2026-11-13.
  - `requirements.txt` lists `fastapi` and `uvicorn` with no versions; FastAPI only requires `starlette>=0.46.0`. The image runs `pip install -r requirements.txt` on `python:3.12-slim`, and `deploy.sh` runs `docker build` on the server each deploy. The installed versions are therefore whatever pip resolved when that layer was last built (re-resolved whenever `requirements.txt` changes or the build cache is gone).
  - Production versions: unknown. Can be read without changing anything: `docker exec <container> pip show fastapi starlette uvicorn`.
  - Route names no longer depend on the version (public `url_path_for`).
  - Not pinned in this stage (no `requirements.txt` change was approved).
- **Working tree:**
  - Tracked files: only `main.py` (6 lines) differs from the pre-Stage-4 diffs. The `otp_email.py` blob is unchanged (`df2abacb`).
  - Untracked files are unchanged except this guide, the four new Stage 4 files and, in the follow-up, Stage 1's untracked `tests/test_stage1_secrets.py` (harness only: start flags and shutdown call of its two-worker test).
  - No dependency installed; nothing committed, pushed, deployed or restarted.
- **Linux:** not run. The middleware and the script are pure Python and platform-independent. The 61 tests can join the §11.6 throwaway-container run.

---

### Stage 5: Concurrency module (built and tested, NOT wired)

**Why:** foundation for P1–P3 and P9, delivered separately so it can be tested in isolation.

**What:** create `backend/app/core/concurrency.py` exactly as specified in §2.3–§2.7, plus the env vars in §2.5 (add them to `backend/.env.example`). Nothing in `service.py` uses it yet.

Implementation notes:

- `FileSlotPool.try_acquire`: iterate slots starting at a random offset (spreads lock-file use). For each slot, open the file (`os.open(path, os.O_RDWR | os.O_CREAT, 0o660)`) and try the non-blocking lock (Linux `fcntl.flock`, Windows `os.lseek(fd, 0, 0)` then `msvcrt.locking(fd, LK_NBLCK, 1)`; see the binding requirements in §2.3). On success, keep the fd in a `Slot` and return it. On failure, close the fd and continue. Any unexpected `OSError` other than "already locked" (`EWOULDBLOCK`/`EAGAIN` on Linux, `EACCES`/`EDEADLOCK` from msvcrt) is logged and treated as "slot unavailable", never as "acquired".
- `Slot.release`: unlock and close the fd. Idempotent and thread-safe (a `threading.Lock` plus a `released` flag); it is called from executor done-callbacks. On Windows, `lseek(fd, 0)` before `LK_UNLCK`.
- `LocalSlotPool`: a counter protected by a `threading.Lock`; `try_acquire` / `Slot.release` behave like the file pool. No asyncio primitives (§2.7).
- `acquire(timeout_s)`: loop `try_acquire` with `await asyncio.sleep(0.25 + random.uniform(0, 0.25))` until monotonic deadline, then raise `CapacityBusy(reason="timeout")`.
- `run_browser_job` / `run_api_job`: implement exactly the admission, submit and release rules in §2.7 (stopping check, waiting room, one deadline, `except BaseException` release before submit, done-callback release after submit).
- `start()` / `shutdown()` / `stats()` as in §2.10. Executors are created in `start()`, not at import. For tests, `start()` must accept overrides (capacities, lock dir) or tests construct their own pools and executors.
- Settings validation and the configuration record exactly as in §2.12 (lock-protected, atomically created, per-pool refusal on mismatch, generation key from the parent PID after PR13 is verified).
- Create the shared helper `atomic_write_json(path, data)` (proposed `backend/scrapers/common/atomic.py`) with the rules in Stage 11b (unique temp name in the same directory, fsync, `os.replace`, temp removed on failure). Stage 5 is its first user (the configuration record); Stage 8 and Stage 11b reuse it. Creating it here does not change any existing writer.
- The periodic stats line of Stage 4 step 4.
- Create the lock directory with `mkdir(parents=True, exist_ok=True)`. Lock files are never deleted. Stale files are harmless because lock state is held by the kernel, not the file.
- *Added (third review):*
  - `start()` is `async` (L1) and installs the **stop-signal hook** exactly as specified in §2.10 (H1); `request_stop()` only sets the flag.
  - The **generation key** is the triple of §2.12 (H2).
  - Lock files are created **empty** and never written to (L2).
  - `PARKERS_SLOTS` (capacity 1, valid range 1..1) is defined with the other pools (H4).
  - The low-level lock helpers and the **striped per-path lock** live in `backend/scrapers/common/locks.py` (proposed, §2.3). The stripe is chosen with a **stable** hash, `zlib.crc32(os.fsencode(os.path.abspath(path))) % 16`, never Python's built-in `hash()`, which is salted per process (L3): two workers would pick different stripes for the same file and not exclude each other.
  - Running counters are lock-protected (L7, §2.5).

**Tests** (NEW `backend/tests/test_concurrency.py`, proposed; use a temp dir for `lock_dir`; no network, no browsers):

- Unit: capacity N allows exactly N `try_acquire`; the (N+1)th returns None; release frees a slot; release is idempotent.
- Bounded wait: with all slots held, `acquire(0.5)` raises `CapacityBusy` after ~0.5 s. If a slot is released mid-wait, `acquire` succeeds.
- Executor integration: `run_browser_job` with a dummy `time.sleep` job. Run 3×N concurrent calls and assert that the peak number of concurrently running jobs is ≤ N (a counter protected by a lock).
- Cancellation: cancel the awaiting task while the job runs, and assert the slot stays held until the job finishes, then is released.
- Limiter ordering: with the IDU limiter held, a second IDU job waiting does **not** hold a global slot (assert that free global slots stay available to a non-IDU job). Same for a provider pool and the per-worker API permits.
- **Queue capacity (waiting room):** with all slots held and `MAX_WAITING=k`, start k+3 concurrent requests; exactly k wait and 3 get `CapacityBusy(reason="waiting_room_full")` **immediately** (well under the queue timeout). After the waits end (admitted, timed out or cancelled), the waiting count is back to 0. `MAX_WAITING=0` gives busy at once when no slot is free.
- **Cancellation** (in addition to the case above):
  - cancel while waiting: slot never taken, waiting count back to 0, no slot held afterwards;
  - cancel injected between admission and submit (monkeypatch a hook to raise `CancelledError` there): every slot taken is released;
  - cancel while running: slot held until the job function returns, then released exactly once;
  - stress: 500 iterations of tiny timeouts and random cancellations against capacity 2; afterwards free count == capacity for every pool (no lost or double-released permit);
  - a job that raises: slot released, exception reaches the caller.
- **Done-callback robustness:** make one slot's `release` raise; the other slots are still released and the error is logged.
- **Shutdown:** after `shutdown()` starts, new requests and current waiters get `reason="stopping"` at once; a running dummy job is waited for up to the grace period; executors are shut down; `shutdown()` returns within grace + a small margin even if a job is still running.
- **Lock dir unusable:** point `lock_dir` at an unwritable path; `start()` logs an error and browser jobs return a clear error (fail closed), not run uncapped.
- **Submit failure:** make `executor.submit` raise; every slot taken is released and the waiting count returns to 0. A `RuntimeError` (shut-down executor) gives `CapacityBusy(reason="stopping")`; any other exception is re-raised unchanged (M1).
- **Exceptions pass through (M1):** a job that raises `ValueError("x")` makes `run_browser_job`/`run_api_job` raise that same exception object (identity and type preserved), never `CapacityBusy` and never a wrapped error.
- **Settings validation:** for each setting, a non-integer, a negative value, 0 where not allowed and a value above the maximum each log one ERROR naming the variable and result in the table default; no setting can produce unlimited concurrency; the app still starts.
- **Stop-signal hook (H1):**
  - installed over a fake previous handler that mimics Uvicorn (a bound method named `handle_exit`), invoking the wrapper sets `stopping` and calls the previous handler **exactly once with the same `(signum, frame)`**, returns its result, and propagates its exception unchanged;
  - not installed (one WARNING, handler unchanged) when the previous handler is `SIG_DFL`, `SIG_IGN`, `None` or a callable that is not `handle_exit`, or when called off the main thread;
  - a second `start()` does not double-wrap;
  - `shutdown()` restores the previous handler only if the wrapper is still installed;
  - with all slots held and three waiters, calling the wrapper makes all three return `CapacityBusy(reason="stopping")` within 1 s, with every waiting count back to 0;
  - **integration (Linux, local container or WSL, Q6):** a minimal test app with this lifespan under `uvicorn --workers 2` and one request waiting for a held slot. SIGTERM to the master gives that request the busy "Service restarting" response within ~1 s, and the process exits. Sending SIGINT twice still force-exits (Uvicorn's behaviour preserved). Run it against the server's Uvicorn version once PR14 is known.
- **Generation key (H2):** parse `/proc/<pid>/stat` correctly when the command name contains spaces and `)`; two spawned children of one parent compute the same key; children of a new parent get a different key; a record whose PID matches but whose start time or boot ID differs is **replaced, not compared** (the redeploy case); `/proc` unreadable on Linux makes cross-process pools fail closed with a logged reason.
- **Lock files never written (L2):** after `start()`, every lock file has size 0. On Windows, `start()` run by a second process while the first holds slot 0 succeeds without error.
- **Stable stripe (L3):** two spawned processes compute the same stripe for the same path; a fixed path maps to a fixed, recorded stripe index (guards against `hash()`).
- **Configuration record:** (a) two processes (spawn) starting at the same moment with the **same** settings: exactly one record, both workers operational; (b) same moment with **different** `SCRAPER_BROWSER_MAX_GLOBAL`: the record holds one value, the other worker refuses browser jobs with a clear error, and its API/provider pools still work; (c) a record with an old generation key is replaced, not compared; (d) an interrupted write (mock `os.replace` failing) leaves no partial `pool_config.json`; (e) a lock timeout makes the cross-process pools fail closed with a logged reason.
- **Lock files created at startup:** after `start()`, every pool's lock files exist; existing files are not truncated or deleted.
- **Stats line:** emitted at the configured interval with per-pool counts and no PII; disabled when the interval is 0; stopped by `shutdown()`.
- **Atomic writer helper:** the tests listed under Stage 11b for the helper itself (unique temp names, no partial file, no leftover temp file, concurrent writers).
- **File-lock semantics (both platforms):**
  - two `try_acquire` calls in the **same process** on a pool of capacity 1: the second returns None (proves per-open-file-description/per-handle behaviour, not per-process);
  - releasing one slot does not release another slot held by the same process (guards against accidental `lockf` use);
  - Windows: acquire and release after moving the fd's file position (proves the `lseek` before lock/unlock);
  - the slot fd is non-inheritable (`os.get_inheritable(fd) is False`); and a child process started with `subprocess` while a slot is held does not keep the slot after the parent releases it.
- **Cross-process:** use `multiprocessing` (spawn) with 2 processes × many jobs against one lock dir. Assert the global peak is ≤ N (record intervals to a shared file or `multiprocessing.Value`).
- **Crash release:** a child process acquires a slot and is killed with `terminate()` (and, on Linux, also `SIGKILL`); the parent can then acquire that slot (allow up to ~2 s of retries on Windows, see §2.3).
- Run on Windows locally (msvcrt path). If possible, also on Linux: e.g. the user runs `docker exec … python -m pytest tests/test_concurrency.py` **only with the user's approval**, because it executes in the production container. Better, run it in a local Linux container or WSL if available.

**Acceptance:** all new tests pass on Windows, and the fcntl path, the generation-key triple and the stop-signal integration test are exercised on Linux at least once. If not, report them as not yet verified, and then **Stage 6 (and every later stage) must not be deployed** until they are. *Corrected (M4):* Stage 6 is the first stage that runs file locks in production (provider pools, the PropertyData evidence browser slot, the configuration record), so the gate starts there, not at Stage 7. PR13 (generation key) is verified or reported. No production code calls the module yet. The full suite is green.

**Stage 5 status: implemented and tested on Windows, 2026-12-23/24. NOT wired (no production code imports it). Not committed, not deployed. Linux: PENDING (not run) — the M4 gate: Stage 6 must not be deployed until the Linux items below are verified.**

- **Files:**
  - New production: `backend/app/core/concurrency.py`; `backend/scrapers/common/locks.py` (flock/msvcrt primitives, striped per-path lock); `backend/scrapers/common/atomic.py` (`atomic_write_json`).
  - New tests: `backend/tests/test_concurrency.py` (111 tests, 2 of them Linux-only; 4 `FailClosedTests` added 2026-12-24), `backend/tests/test_atomic_write.py` (12 tests), `backend/tests/_concurrency_child.py` (entry points for spawned processes; not collected).
  - Changed: `backend/.env.example`, 45 lines appended at the end (every §2.5 setting, commented out with its default and valid range). No existing line changed.
  - Not touched: `main.py`, `urls.py`, `service.py`, every scraper, features A/B/C, frontend, `requirements.txt`, Docker, Compose, supervisord, nginx, CAT, `backend/.env`.
- **As specified (§2.3–§2.12):** public surface of §2.7; `LocalSlotPool` (lock-protected free list, no asyncio primitive); admission order stopping → waiting room → limiter/provider → global slot/API permit under one deadline, `except BaseException` release before submit, done-callback release after submit (no `await` between `submit` and `add_done_callback`); `RuntimeError` from `submit` → `CapacityBusy("stopping")`, other errors re-raised; job results and exceptions passed through as the same objects; waiters re-check `stopping` before every attempt and after every sleep; executors created in `start()`; stop-signal hook only over a bound `handle_exit` on the main thread, marked with `__wrapped__`, never double-wrapped, restored by `shutdown()` only if still installed; `request_stop()` only sets a flag; generation key triple on Linux, parent PID + `GetProcessTimes` creation time on Windows; configuration record under `pool_config.lock` (non-blocking attempts with `asyncio.sleep`, 10 s), written only with `atomic_write_json`, per-pool refusal on mismatch, per-worker differences a WARNING; lock files created empty, never written or deleted; stripe `zlib.crc32(os.fsencode(abspath)) % 16`; stats line every `SCRAPER_STATS_LOG_SECONDS` (Chromium count from `/proc/*/comm` on Linux only); shutdown waits up to the grace period, then `shutdown(wait=False, cancel_futures=True)`, cancels and awaits the stats task.
- **Choices where the guide left a detail open (review before Stage 6):**
  1. **Valid ranges** (the guide gives no maximums): capacities 1..32 (browser, API per worker), 1..4 (IDU browser, LR portal), 1..1 (Parkers), 1..64 (provider pools); queue timeouts >0..300 s (nginx limit), decimals allowed; waiting rooms 0..256; `/idu/start` pending 1..64; retention/orphan 1..604800 s; stats 0..3600 s; job warning 1..86400 s; shutdown grace >0..9 s (below supervisord's 10 s). Documented in `.env.example`.
  2. **Full waiting room with a free slot:** admitted at once if every slot it needs is free *right now*; otherwise busy at once. This is what makes `MAX_WAITING=0` mean "busy unless a slot is free now" (§2.5). Fairness stays best-effort.
  3. **One refusal reason for every fail-closed pool:** `lock_dir_unusable` covers a lock-directory fault, unusable lock files, a record-lock timeout, unreadable `/proc` on Linux, a record that cannot be written, and a cross-worker mismatch. The specific cause is in that pool's ERROR line. Busy text (the guide gives none): `"Service busy: capacity control is unavailable on this server. Please retry later."`
  4. **Additive helpers:** `CapacityBusy.job_kind` and `.timeout_s`, `busy_message(exc)` (the four §2.6 texts plus item 3), `settings()`, `is_stopping()`, `running_jobs()`, `stats_line()`, `IDU_BROWSER_LOCAL_SLOTS` (the option B local pool, size `IDU_BROWSER_MAX_PER_WORKER`), `start(environ=…, overrides=…)` for tests.
  5. **Job lines:** exactly the Stage 4 format. A busy or timed-out request logs `queue_wait_ms` and `total_ms` only (no `run_ms`, no `slot`). A request cancelled *before its job started* (while waiting, or queued in the executor) logs no job line; its request line (`outcome=cancelled`) covers it. `outcome=error` for a raised exception as well as a result carrying `error`. The queue timeout counts from the start of admission; `total_ms` from `arrival`.
  6. **Probe file:** the §2.3 lock probe uses a dedicated empty `lock_probe.lock` (never deleted); a probe held by the other worker counts as "locking works".
  7. **Record write failure** (e.g. `os.replace` fails) fails every cross-process pool closed, like an unreadable directory.
  8. **Windows-only `os.replace` retry** in `atomic_write_json` (up to 2 s, `PermissionError` only): the concurrent-writer test needs it, as §Stage 11b allows. Linux never retries (tested).
  9. **Settings not used yet** (`IDU_START_MAX_PENDING_PER_WORKER`, `IDU_RESULT_*`, the IDU/EIIR/PropertyData-evidence timeouts) are validated and recorded now and used from Stages 6–10.
  10. **Q5:** waiting-room defaults are the table values (8 / 16 / 4); decided 2026-12-24 (below).
- **Review of these choices (2026-12-24).** Status: **A** = needs the user's approval (left unresolved), **R** = resolved by a 2026-12-24 decision, **N** = follows from the guide or is internal (no approval needed).
  - 1 Valid ranges: **A**. Recommend approving as listed; check 32 browser slots against the container's RAM (§3). Stage 6 enforces the API and provider ranges.
  - 2 Full waiting room still admits when every slot is free now: **N** (the §2.5 definition of `MAX_WAITING=0`). Keep.
  - 3 One refusal reason for every fail-closed pool: **R** (fail closed). The busy *text* is shown to callers in `error`: **A**. Recommend approving it; Stage 6 puts it into each route's existing shape.
  - 4 Additive helpers: **N**. `IDU_BROWSER_LOCAL_SLOTS` matters only if Q1 chooses option B.
  - 5 Job-line details (no line for a request cancelled before its job started; queue timeout counted from admission): **N**. Keep; the request line covers those cancellations.
  - 6 `lock_probe.lock`: **N**. One more empty, never-deleted runtime file.
  - 7 Record write failure fails closed: **R** (fail closed).
  - 8 Windows-only replace retry: **N** (§Stage 11b allows it; Linux unchanged).
  - 9 Settings validated before use: **N**.
  - 10 Waiting-room defaults: **R** (Q5), except the `/idu/start` meaning (waiting only vs waiting + running): **A**, before Stage 8.
  - Also for the user: runtime loss of locking gives the busy *timeout* (and recovers by itself) rather than an immediate refusal until restart. Recommend keeping it, since it fails closed and needs no restart; switching would be a design change. Stage 6: none.
- **Results (Windows, Python 3.12.10, FastAPI 0.162.5, Starlette 1.10.0, Uvicorn 0.54.0):**
  - Baseline before any change: 450 passed, 0 skipped, 65 subtests.
  - New tests: 121 pass, 2 skipped on Windows (Linux-only: the `flock`-not-`lockf` check and the real `/proc` key).
  - Full suite: **573 collected, 571 passed, 0 failed, 2 skipped (Linux-only, new), 305 subtests** (with the 2026-12-24 fail-closed tests); every one of the 450 earlier test IDs is still present and passing.
  - Fault injection (in memory, not committed): disabling the waiting room, using `hash()` for the stripe, a release loop without `try`/reverse order, a non-idempotent `Slot.release`, and dropping the done-callback release each make the targeted tests fail.
- **Test stability findings (2026-12-24):**
  - **Pre-existing race, root cause found (not fixed; Stage 8 scope):** Stage 1's `IduStartTests` (`test_complete_result_error_field_is_masked`, `test_error_message_is_masked`) failed together in 1 of 10 full runs with `JSONDecodeError` on an empty string. `_save_idu_result` (service.py 88-91) truncates and rewrites the result file in place, and the test polls `run_idu_scraper_get_result` while the background thread writes, so a poll can read the empty file. This is the Stage 4 "unexplained" failure. The same race exists in production: a `/idu/result` poll that lands mid-write can raise (HTTP 500 for that poll). The Stage 8 guarded writer on `atomic_write_json` removes it. The test passes 15/15 alone; no Stage 5 code runs in it, and no production code was changed. Fixing `service.py` or loosening the Stage 1 test was not in Stage 5's scope.
  - **Machine stalls on the Windows laptop:** one full run had a 0.3 s timer fire after more than 3 s and all eight concurrent atomic writers refused by Windows for more than the 2 s replace retry (consistent with a virus scanner holding the new file; Avast is installed). Timing assertions that only mean "fast compared with the queue timeout" now use wider margins, and on Windows the concurrent-writer test counts an OS-refused replace as a lost write (most writes must still succeed; a partial read still fails the test; Linux stays strict). The guide's own bounds (waiters released within 1 s, shutdown within grace plus a small margin) are unchanged.
- **Not verified (pending; the M4 gate before deploying Stage 6):** the Linux `fcntl.flock` path; the real `/proc` generation-key triple (PR13; the parsing and the stale-record logic are tested with fake readers, and spawn children agree on Windows); SIGKILL crash release; the Linux `uvicorn --workers 2` stop-signal integration test; the server's Uvicorn version (PR14/Q16).
- **Linux verification attempt (2026-12-24, approved: WSL2 on the laptop): BLOCKED, nothing run.** *(Superseded 2026-12-25: done in batch V, §C.15.10.)*
  - `wsl --status`: default version 2; "Windows Subsystem for Linux has no installed distributions." `wsl -l -v`: the same, exit code -1. `wsl --version`: WSL 2.6.3.0, kernel 6.6.87.2-1. No `Lxss` distribution is registered for the user.
  - As instructed, no distribution was installed and no other environment was used. Next step, with the user's approval: install a distribution (e.g. `wsl --install Ubuntu-24.04`), then in it a Python 3.12 virtual environment with `backend/requirements.txt` minus Playwright browsers (no browser, network service or credential is needed), copy or mount the repo, and run from `backend/`: `python -m pytest -q -p no:cacheprovider tests/test_concurrency.py tests/test_atomic_write.py` (all Stage 5 tests, including the two Linux-only ones and the SIGKILL crash-release variant), then the full suite `python -m pytest -q -p no:cacheprovider scrapers tests`. The Uvicorn stop-signal integration test (§Stage 5 tests, H1) still has to be written; it is part of the M4 gate.
- **Decisions recorded 2026-12-24 (user-approved):**
  - **Waiting-room limits (Q5): keep the defaults, per worker:** browser jobs 8 waiting requests (`SCRAPER_BROWSER_MAX_WAITING_PER_WORKER`), API jobs 16 (`SCRAPER_API_MAX_WAITING_PER_WORKER`), `/idu/start` 4 (`IDU_START_MAX_PENDING_PER_WORKER`). Unchanged in code and `.env.example`.
    - **Waiting room ≠ execution limit.** A waiting-room limit caps how many requests may *wait* for capacity in one worker; a request beyond it gets the busy result at once. An execution limit caps how many jobs may *run*. They are separate settings:

      | | Execution limit (jobs running) | Waiting room (requests waiting, per worker) |
      |---|---|---|
      | Browser jobs | `SCRAPER_BROWSER_MAX_GLOBAL` = 4, container-wide (file locks), plus scraper limiters (IDU browser 1, LR portal 1, Parkers 1) | `SCRAPER_BROWSER_MAX_WAITING_PER_WORKER` = 8 |
      | API jobs | `SCRAPER_API_MAX_PER_WORKER` = 4 per worker (8 with 2 workers), plus provider pools of 8 container-wide | `SCRAPER_API_MAX_WAITING_PER_WORKER` = 16 |
      | `/idu/start` | the IDU browser limit (Stage 8) | `IDU_START_MAX_PENDING_PER_WORKER` = 4 |

    - **Open (needs the user, before Stage 8):** §2.5 defines `IDU_START_MAX_PENDING_PER_WORKER` as background jobs "waiting + running", while the decision speaks of "4 waiting requests". The value 4 is kept; which meaning applies is not decided. Stage 5 only validates the setting; nothing uses it until Stage 8.
  - **Capacity-control failure: fail closed (confirms §2.3/§2.12).** If capacity control is unavailable, no job runs uncapped; the caller gets `CapacityBusy`, which Stage 6 onwards turns into that route's existing error shape with HTTP 200 (§2.6); the failure is logged without request data (pool name, exception type, errno only).
    - At startup (lock directory or lock files unusable, record lock timeout, record not writable, `/proc` unreadable on Linux, cross-worker mismatch): the affected pools refuse at once with `reason="lock_dir_unusable"` ("Service busy: capacity control is unavailable on this server. Please retry later.") until the worker restarts. The per-worker API permit pool needs no files and keeps bounding API jobs without a provider pool.
    - After startup (the directory disappears, or a lock call fails unexpectedly): the slot counts as unavailable, never as acquired. Requests wait and get the normal busy timeout (or waiting-room-full); the pool works again by itself once locking works. A WARNING with errno only is logged at most once a minute per pool.
    - Tests: `FailClosedTests` (4 tests, 5 startup causes as subtests): for every cause, bursts of 10 concurrent browser, provider and limiter jobs are all refused, the job function is never called, refusal is immediate, the busy text is the agreed one, logs contain no request data; runtime loss of the lock directory and an unexpected lock error at runtime never run a job and recover; per-worker API permits stay bounded. Two injected fail-open versions (an unexpected lock error treated as acquired; pools never marked refusing) make these tests fail.
  - **IDU result-file race: stays in Stage 8** (guarded writer on `atomic_write_json`); not fixed now. Inspection for Stage 6 (2026-12-24): Stage 6 changes only `run_idu_api_search`, `run_landregistry_bg`/`_poll`, `run_propertydata_valuation` and the lifespan. None of them, nor `scrapers/idu_api`, `scrapers/propertydata` or `scrapers/landregistry_bg`, reads or writes `SESSION_RESULT_DIR`, calls `_save_idu_result`/`_load_idu_result`/`_cleanup_old_sessions`, uses `active_idu_sessions`, or takes `_idu_operation_lock`/the IDU login lock. `/idu/start` keeps its own daemon thread and the sync IDU route the default executor until Stage 8; `concurrency.shutdown()` does not touch them (its `/idu/start` step is Stage 8). So Stage 6 adds no access to the IDU result files. Stage 6 lowers, not raises, the possible concurrency of LR BG and PropertyData (default executor → 4 per worker + provider pools); their temp-file naming stays a Stage 11b item. Pre-existing races in the same code, also left for Stage 8: (1) in-place rewrite (empty read, seen in tests); (2) `/idu/start` replies `processing` before its thread writes the file, so an immediate poll can answer "Session not found"; (3) `_cleanup_old_sessions` calls `stat()` outside its `try`, so a file deleted by the other worker between `glob` and `stat` raises in a poll.

---

### Stage 6: Wire the API pool

**Why:** P2. API searches stop competing with browser jobs for threads.

**Prerequisites:** *(added, M4)* the Stage 5 Linux checks done (fcntl path, generation key, stop-signal integration). This is the first stage that runs file locks in production, so **do not deploy it until they are verified**. [PREREQ PR14] the server's Uvicorn version known, or the user told that the stop-signal hook is verified only for 0.54.0 and fails safe otherwise; [PREREQ PR4] any documented provider limits obtained from the user (Q2; if none are documented, the decided default of 8 applies, Q8); [PREREQ PR6] stop behaviour checked for the lifecycle step; [PREREQ PR9] complete-result definitions written for IDU API, PropertyData and LR BG before their response tests.

**What:**

- `backend/main.py`: add the FastAPI `lifespan` that calls `await concurrency.start()` (which also installs the stop-signal hook, H1) and `await concurrency.shutdown(SCRAPER_SHUTDOWN_GRACE_SECONDS)` (§2.10). This is the first stage that wires the module, so the lifecycle goes in here. Keep everything else in `main.py` (logging, CORS, static mount, Windows event-loop policy) unchanged.
- `backend/app/scrapers/service.py`:
  - `run_idu_api_search` (~788-797): `run_in_executor(None, search, config)` becomes `await run_api_job("idu_api", search, config, provider_pool=IDU_API_SLOTS)`.
  - `run_landregistry_bg` / `run_landregistry_bg_poll` (~440-451): use `run_api_job("lr_bg_order"| "lr_bg_poll", …, provider_pool=LR_BG_SLOTS)`. **Do not add retries. Keep the `in_progress` logic untouched in this stage** (its atomic check-and-mark is the separate Stage 11g, M7). A busy LR BG request writes nothing to the stored result (§2.6).
  - `run_propertydata_valuation` (~304-318): split `_run_sync` into (a) the API valuation via `run_api_job("propertydata_api", …, provider_pool=PROPERTYDATA_SLOTS)` and (b) `render_evidence` via `run_browser_job("propertydata_evidence", …)`. Order and the result shape must stay identical. Evidence failure is already non-fatal today (`render_evidence` catches its errors and returns `None`, so `screenshot_url` stays null and the valuation is returned); a **busy** evidence slot is handled the same way (§2.6): valuation kept, `screenshot_url` null, warning logged, `error` not set, no new keys. Note that the API step's slot is released **before** the browser step waits for its slot, so no API permit is held while waiting for a browser slot.
  - The evidence step's `run_browser_job` uses `queue_timeout_s=PROPERTYDATA_EVIDENCE_QUEUE_TIMEOUT` (default 10 s, M5).
  - Busy: catch `CapacityBusy` (and only it) and return the route's busy result from the §2.6 table. Every other exception propagates as today (M1).
- Document in code and in `.env.example` that `SCRAPER_API_MAX_PER_WORKER` is per worker (8 in total with 2 workers by default) and that the provider pools are the container-wide limits.

**Inspect first:** `scrapers/idu_api/service.py` 143-174, `scrapers/idu_api/client.py` 197-269, `scrapers/landregistry_bg/service.py` 332-408, `scrapers/propertydata/lookup.py` 83/131, `scrapers/propertydata/evidence.py` 110-141, and the existing tests in `scrapers/idu_api/tests`, `scrapers/propertydata/tests`, `tests/test_landregistry_bg_service.py`.

**Tests:** with mocked clients (no paid calls):

- The result JSON is byte-for-byte the same shape as before for success and error.
- Busy returns the error shape with the busy message (timeout, waiting room full, stopping).
- 10 concurrent fake API jobs per worker run with concurrency ≤ `SCRAPER_API_MAX_PER_WORKER`.
- **Cross-process provider cap:** with `IDU_API_MAX_GLOBAL=2` set in the test (the default of 8 would not bind), two processes (spawn) each run 5 fake IDU API jobs; the container-wide peak is ≤ 2 even though each worker's API limit is higher. Same idea for one other provider pool.
- A provider pool that is full does not consume per-worker API permits (another provider's job in the same worker still runs).
- A blocked browser pool does not delay API jobs.
- Lifespan: `TestClient(app)` used as a context manager runs startup and shutdown without error; after shutdown, executors are shut down. (TestClient runs the app off the main thread, so the stop-signal hook logs its "not installed" WARNING there. That is expected; the hook itself is proven by the Stage 5 tests.)
- PropertyData timing (M5): with the browser pool full, the evidence step gives up after `PROPERTYDATA_EVIDENCE_QUEUE_TIMEOUT` (test with 0.3 s), not the general browser queue timeout, and the valuation is returned.
- Unexpected exceptions (M1): a fake API client that raises an unexpected exception behaves exactly as before Stage 6: IDU API still returns its own `unexpected` answer (its `search()` never raises), and LR BG order/poll and PropertyData give the same HTTP status and body as they do today for that exception (capture today's behaviour first).
- PropertyData: valuation succeeds and evidence fails, and valuation succeeds and the evidence slot is busy: in both, the valuation fields are returned unchanged, `screenshot_url` is null, `error` is not set by the evidence step, and the key set equals today's.
- **Response-compatibility matrix** for the three API routes: busy, timeout, provider failure (mocked HTTP errors) and partial results each return the existing shape with `error` set, never as complete (per the PR9 definitions); key sets and types equal today's; HTTP 200. Unexpected exceptions follow the previous bullet (today's behaviour, M1).

Run the full suite.

**Acceptance:** API routes no longer use the default executor, provider caps hold across processes, the lifespan is wired, response shapes are unchanged, no partial result is returned as complete, no paid call happens in tests, and the suite is green.

---

### Stage 7: Global browser slots for the quick browser scrapers

**Why:** P1. Caps total Chromium processes across both workers.

**Prerequisites:** [PREREQ PR1] re-run the Appendix A grep and reconcile any new launch path; [PREREQ PR5] inspect the Nationwide and Rightmove async wrappers; [PREREQ PR9] complete-result definition written for each scraper in scope; the Linux fcntl path verified (Stage 5 acceptance).

Constructor-failure cleanup fixes (P20, PR10) are **not** part of this stage; they are Stage 11f, one scraper per commit. This stage only moves each job under a slot.

**Scope:** taxman (`run_tax_scraper` ~110-161), council tax (~165-177), Parkers (~181-203), Mouseprice (~207-230; it launches Playwright in three places, `scrapers/mouseprice_scraper.py` 229-233, 330-331, 438-439, so treat the whole job as a browser job), LPS (~321-351), child maintenance (~485-576), Nationwide (~234-260, async: call `_sync_scrape` through `run_browser_job`, see §2.3), Rightmove valuation and addresses (~288-300, async: call `scrape_sync` / `find_addresses_sync` through `run_browser_job`; `find_addresses_sync` does launch a browser via `_with_retries` → `_run_in_browser`, so both are wrapped). **Excluded here:** EIIR (Stage 10), IDU browser (Stage 8), LR portal (Stage 9). PropertyData evidence was done in Stage 6.

**What:** replace each `loop.run_in_executor(None, _run_sync)` (and, for Nationwide and Rightmove, the call through their internal executor) with `await run_browser_job("<name>", <sync fn>)`. Catch `CapacityBusy` and return the existing error shape. **Exactly one browser slot per request**, even where a scraper internally retries launches (taxman 3 attempts, council tax retries, Parkers, Rightmove proxy routes, Mouseprice fallbacks): the slot covers the whole job. This is valid only if each job launches its browsers **sequentially** (one alive at a time). Appendix A records which jobs were verified and which still need checking; check the unverified ones as part of this stage. If a job keeps two browsers alive at once, stop and report it.

**Parkers limiter (H4, decided).** `run_parkers_scraper` passes `extra_pool=PARKERS_SLOTS` (capacity `PARKERS_MAX_GLOBAL=1`), so at most one Parkers job runs container-wide. Its jobs share `chrome_profile/parkers/default` and delete Chromium's Singleton lock files before launching (P22). The Parkers limiter is acquired before the global browser slot, like the LR portal's. A second Parkers request waits up to `SCRAPER_BROWSER_QUEUE_TIMEOUT` and then gets the Parkers busy result. This adds no new mechanism; it is the LR portal pattern applied to a second scraper. Parkers' profile handling, `_cleanup_profile`, proxy choice and retries are **not** changed.

**Busy vs exceptions (M1).** Catch `CapacityBusy` only, and return the route's busy result from the §2.6 table. Any other exception from the job propagates exactly as today (HTTP 500 for these routes except LPS and Rightmove addresses, which keep their existing `except` shapes). Do not add `except Exception` branches.

Mouseprice note: it may also spend long periods in plain HTTP requests and request spacing (constructor default `min_delay=18`) while holding the slot. Wrapping the whole job is the simple, safe choice now; narrowing the slot to just the Playwright fallback would be a separate, later change.

**Tests:** fake `_run_sync` implementations (monkeypatch the scraper classes):

- With `SCRAPER_BROWSER_MAX_GLOBAL=2` and 6 mixed concurrent requests, at most 2 run at once and the others queue then complete.
- With a 0.5 s queue timeout and all slots held, the response is the busy error shape, HTTP 200.
- Waiting room: with `SCRAPER_BROWSER_MAX_WAITING_PER_WORKER=1` and all slots held, a third request gets busy at once.
- **Nationwide/Rightmove cancellation:** cancel the request while the fake sync job runs; the slot stays held until the fake job ends (proves the work is not hidden in the scraper's own executor).
- Each route's success JSON is unchanged (Nationwide and Rightmove included, since their call path changes).
- **Parkers (H4):** two concurrent Parkers requests in **two processes** never overlap (record intervals); the second waits and then runs, or gets the Parkers busy result after the queue timeout; a non-Parkers browser job still runs while Parkers holds its limiter; `PARKERS_MAX_GLOBAL=2` is rejected by validation and 1 is used.
- **Response-compatibility matrix** per route in scope: busy (timeout and waiting room) returns the route's busy result from §2.6 with HTTP 200. Partial extraction (fake returns a result missing a field required by the PR9 definition) returns the existing shape with `error` set and never as complete. *Corrected (M1):* a **browser crash that escapes the job** (fake raises mid-job) gives **exactly today's behaviour**: HTTP 500 for routes without an `except` branch, the existing error dict for LPS and Rightmove addresses. Capture today's status and body with the unmodified code first and assert they are unchanged. Key sets and types equal today's. For Mouseprice (plain dict) and Rightmove addresses (`{"postcode", "addresses", "error"}`) use their existing dict shapes. Check the frontend's handling (`frontend/src/App.jsx`) of each case by reading it; CAT keys off `error` (§1.2) and is not changed.

Run the full suite.

**Acceptance:** each function migrated in this stage (taxman, council tax, Parkers, Mouseprice, LPS, child maintenance, Nationwide, Rightmove valuation, Rightmove addresses) no longer calls `run_in_executor(None, …)` or its scraper's internal executor. `grep -n "run_in_executor(None" backend/app/scrapers/service.py` is **expected still to show** exactly the calls not yet migrated: the IDU browser sync route `run_idu_scraper` (Stage 8), the LR portal call in `run_landregistry_scraper` (Stage 9) and `run_eiir_scraper` (Stage 10). Check that every remaining hit belongs to one of those three functions and none to this stage's scope. (API calls were removed in Stage 6.) The browser concurrency cap is enforced in tests, at most one Parkers job runs container-wide (H4), busy results match §2.6, unexpected exceptions behave exactly as before (M1), shapes are unchanged, and the suite is green.

---

### Stage 8: IDU browser path (sync route and `/idu/start`)

**Why:** P2, P3, P14, P15. IDU must stop parking threads on `_idu_operation_lock`, stop spawning unbounded threads, and stop two workers using one TraceSmart session at once (if option A is chosen).

**Prerequisites:** [PREREQ PR2] the IDU concurrency option chosen by the user (Q1, §2.11); [PREREQ PR3] whether CAT calls `/idu/start` / `/idu/result` (Q3). Do not start this stage without both. Also [PREREQ PR9]: the complete-result definition for IDU browser results before writing its response tests.

**What:**

1. IDU limiter, per the decision in §2.11:
   - **Option A (recommended, assumed until Q1 is answered):** `IDU_BROWSER_SLOTS = FileSlotPool("idu_browser", IDU_BROWSER_MAX_GLOBAL, lock_dir)`, passed as `extra_pool`. One IDU browser job container-wide.
   - Option B: `IDU_BROWSER_LOCAL = LocalSlotPool("idu_browser", IDU_BROWSER_MAX_PER_WORKER)`, passed as `local_pool` (today's one-per-worker behaviour), plus the 11b IDU hardening done **before** this stage.
   Define the pool in `concurrency.py` next to the other pools.
2. Sync IDU (`run_idu_scraper` ~690-756, `method=scraper`): `await run_browser_job("idu_browser", _run_idu_sync, …, queue_timeout_s=IDU_QUEUE_TIMEOUT, extra_pool=IDU_BROWSER_SLOTS)` (or `local_pool=…` for option B). `_run_idu_task` and `_idu_operation_lock` stay as they are (inner safety net). Busy returns the existing IDU error dict shape (§2.6).
3. `/idu/start` (`run_idu_scraper_start` ~580-668):
   - **Write `{"status": "processing"}` to the result file before returning** the `session_id` (fixes P15). Today it is written inside the background thread; once jobs queue, a poll that arrives first would get "Session not found" and the frontend would stop with an error.
   - Check `IDU_START_MAX_PENDING_PER_WORKER` (waiting + running `/idu/start` jobs in this worker). If full, write the busy error to the result file and still return `{"session_id", "status": "processing"}`; do not create a task.
   - Replace `threading.Thread(...).start()` with `asyncio.create_task(...)`, keeping a module-level `set` of task references so tasks are not garbage-collected; the same set is what shutdown uses (§2.10). A done-callback on each task **discards it from the set** and **logs any unexpected exception** (session id and job name only, no search details). The task calls `run_browser_job("idu_browser_async", _background_logic, …, same limiter as step 2)`. The immediate response stays `{"session_id", "status": "processing"}`.
   - **Who writes the result:** the `complete` result (or the job's own error) is written **by the job itself**, at the end of `_background_logic` in its thread (or in the Future's done-callback), so it is written even if the awaiting task was cancelled. The task writes `{"status": "error", "message": …}` only for failures before the job started (`CapacityBusy`, cancellation while waiting, submit failure).
   - **Guarded result writer (built here, reused by shutdown):** every write of a `/idu/start` result goes through one function that takes a per-file lock (a **striped** lock: one of a fixed set of lock files, e.g. `file_lock_0.lock … file_lock_15.lock` in `SCRAPER_LOCK_DIR`, chosen by a stable hash of the target path, using the Stage 5 primitives so both workers are covered; a fixed set, because lock files are never deleted, §2.3), re-reads the current file, refuses to overwrite a terminal status (`complete` or `error`; first terminal write wins), and writes with the Stage 5 `atomic_write_json`. The initial `processing` write uses the same function. The lock is held only for the read-check-write (milliseconds); when the writer is called on the event loop (the `/idu/start` handler, shutdown), run it with `asyncio.to_thread` or acquire the lock with non-blocking attempts, so the loop never blocks on it. This makes the shutdown "Service restarting" write and the job's completion write mutually safe (§2.10).
   - **Result cleanup (P21):** replace the age-only `_cleanup_old_sessions` rule with the safe rule in §2.11 (never delete a non-terminal file; delete terminal files only after `IDU_RESULT_RETENTION_SECONDS` from the terminal write; rewrite very old non-terminal orphans as the restarting error; use the same per-file lock). Keep calling it where it is called today, but never while holding a browser slot (call it before admission).
   - **Duplicates (Q10):** do not add any deduplication. Two identical `/idu/start` calls produce two sessions, as today.
   - *Added (third review), binding details for the writer and cleanup:*
     - the stripe is chosen with the **stable** hash from Stage 5 (`zlib.crc32`, never `hash()`, L3);
     - the writer has `create` and `update` modes, and an `update` that finds the file missing is refused and logged (L4, §2.11);
     - every write stores the `_owner` record, and the poll strips it before returning (M6, §2.11);
     - orphans are detected by owner liveness, with the `IDU_RESULT_ORPHAN_SECONDS` age fallback (M6), not by the earlier 24 h rule;
     - cleanup and loop-side writes run on a small dedicated executor, never on the event loop, and cleanup runs at most once per 60 s per worker (L5);
     - a waiting `/idu/start` task that gets `CapacityBusy(reason="stopping")` after the stop signal (H1) writes the "Service restarting" error itself, so this does not depend on the lifespan shutdown running.
   - The sync route's busy result is `{"status": "error", "error": msg, "traceback": ""}` (L6, §2.6).
4. **Multi-worker behaviour (inspected, see §2.11):** `active_idu_sessions` is per process and only written/deleted; `/idu/submit-otp` is deprecated and never reads it; result polling works from either worker because both share `SESSION_RESULT_DIR`. Keep `active_idu_sessions` bookkeeping as is (it may be useful for diagnostics) and keep `/idu/submit-otp` returning its current deprecation response. Re-verify these facts before changing anything; if `submit-otp` has been revived, stop and ask, because a per-process dict cannot route an OTP to the other worker.
5. `method=api` is already handled in Stage 6. `resolve_idu_method` (~770) is unchanged.
6. Keep `otp_guard.idu_login_lock()`, the OTP cooldown and the login-failure cooldown unchanged.

**Inspect first:** service.py 23-100, 580-770; `scrapers/idu/scraper.py` 28-150, 180-340, 525-570; `scrapers/idu/session.py`; `scrapers/idu/otp_guard.py` 52-208; `scrapers/idu/tests/` (including the untracked `test_login_guard.py`); `frontend/src/App.jsx` 148-205 (polling and start).

**Tests** (fake IDUScraper; **no real login, no OTP email**):

- Option A: two concurrent IDU requests from **two processes** never overlap (file pool of 1). Option B: two concurrent IDU requests in one worker run sequentially. In both, neither holds a global browser slot while waiting.
- A request beyond the queue timeout returns the busy error in the existing IDU error shape.
- `/idu/start` returns immediately; an **immediate** poll of `/idu/result/{id}` returns `processing` (not "Session not found"); later polls return `complete` (fake) or `error` (fake raises, busy, or cancelled).
- `/idu/start` beyond `IDU_START_MAX_PENDING_PER_WORKER`: the response is still `{"session_id", "status": "processing"}` and the poll returns the busy error; no task is created.
- Shutdown with a pending `/idu/start` task: its result file becomes the "Service restarting" error.
- **Shutdown vs completion race:** (a) the job completes, then shutdown runs: the file stays `complete`; (b) shutdown writes the error first, then the job's thread finishes: the file stays the error and the refused write is logged; (c) both writes forced to overlap (barrier in the fake job, writers in two processes): the file ends with exactly one terminal status, valid JSON, never `complete` replaced by an error.
- **Result cleanup:** a `processing` file with a live owner and older than the retention period is not deleted; a terminal file is kept for the retention period after its terminal write and then deleted; a late poll inside the retention period returns the result; a poll after deletion returns today's "Session not found" error; cleanup running in one process while another writes the same file never leaves it missing or partial.
- Task set: completed tasks are removed; a task whose job raises an unexpected exception logs it once and writes the error result.
- **Orphans (M6):** a `processing` file whose `_owner` names a dead PID (or a PID with a different start time, or another generation) is rewritten as the "Service restarting" error on the next cleanup, so a poll stops; a `processing` file whose owner is alive is never touched, whatever its age; with liveness unavailable (simulated), the `IDU_RESULT_ORPHAN_SECONDS` fallback applies; the poll response never contains `_owner`, and its keys equal today's for `processing`, `complete` and `error`.
- **No resurrection (L4):** the terminal file is deleted by retention, then the slow job's completion write arrives: it is refused and logged, and the poll still answers "Session not found".
- **Stop signal (H1):** with an `/idu/start` task waiting for admission, calling `request_stop()` makes its result file the "Service restarting" error within 1 s, **without** calling `shutdown()`.
- **Loop never blocked (L5):** with a stripe lock held by another thread for 2 s, a poll of `/idu/result/{id}` still answers within 0.2 s; cleanup runs at most once per 60 s per worker.
- **Busy shape (L6):** the IDU sync busy result has exactly the keys `status`, `error`, `traceback`, with `traceback == ""`.
- Two identical `/idu/start` calls create two sessions and two jobs (no deduplication).
- No `threading.Thread` is created per request.
- EIIR-like dummy jobs still get slots while IDU jobs queue. This regression-tests the 2026-11-13 incident.

**Acceptance:** IDU respects the chosen limit and the global cap, `/idu/start` is bounded (waiting and running), the processing file exists before the response, a completed result is never replaced by a shutdown error, cleanup never deletes an active job's result, response shapes are unchanged, the existing IDU tests pass, and the full suite is green.

---

### Stage 9: Land Registry portal: one global session

**Why:** P9. A single HMLR account, and `pkmsdisplace` kicks the other session.

**What:** `run_landregistry_scraper` (~358-430, `method=portal`): `await run_browser_job("lr_portal", scraper.scrape, query, extra_pool=LR_PORTAL_SLOTS)`, where `LR_PORTAL_SLOTS = FileSlotPool("lr_portal", LR_PORTAL_MAX_GLOBAL, lock_dir)`. The `method=gateway` path is already on the API pool (Stage 6).

LR portal jobs are long (networkidle 120 s, OCForm 120 s, PDF downloads 120 s each; `scrapers/landregistry/scraper.py` 267-268, 497, 583-626). The default `SCRAPER_BROWSER_QUEUE_TIMEOUT` (60 s) plus the run must fit the caller's timeout: the frontend allows 120 s for LR, nginx 300 s. Report this tension to the user rather than raising timeouts silently. A busy response is preferable to a displaced session.

**Slot held for the real browser work.** Because the slot is released only by the job Future's done-callback (§2.7), a cancelled or timed-out HTTP request does not free the LR slot while the old browser is still using the HMLR account; the next LR job cannot start until that browser work has ended. If the scraper's own cleanup fails after a crash, that is covered by Stage 11f and PR6 (orphan check), not by releasing the slot early.

**Authentication failure is not a property result. [PREREQ PR9]** Inspect `scrapers/landregistry/scraper.py` for what it returns when the portal login fails, the session is displaced (`pkmsdisplace`), or the portal shows an error page. Each of those must come back in the existing LR result shape **with `error` set**, never as a result that reads like "no title found" or an empty register. If today's code already does this, record it in a test; if it does not, report it to the user before changing it (it is a behaviour fix, kept in its own commit).

**Tests:** fake scraper. Two concurrent LR portal requests across **two processes** (multiprocessing, or two pools against the same lock dir) never overlap, and the second gets busy or waits. Other browser scrapers still run while LR holds its slot. Cancelling the first request while its fake job runs does not let a second LR job start until the fake job ends. Fake login failure, displacement and portal error page each produce the LR error shape with `error` set. Run the full suite.

**Acceptance:** at most one LR portal job runs container-wide, the LR slot is held until the browser work ends, authentication failures never read as property results, and the suite is green.

---

### Stage 10: EIIR: fast admission and deadline from arrival

**Why:** P8. CAT gives EIIR 60 s, and today queue time is invisible to the 45 s budget.

**What:**

1. `run_eiir_scraper` (~454-481): record `arrival = time.monotonic()` at function entry. Use `await run_browser_job("eiir", _run_sync, arrival=arrival, queue_timeout_s=EIIR_QUEUE_TIMEOUT)`. EIIR is the only route whose total deadline becomes **enforced** in this plan (§2.8); the other routes only log `total_ms`.
2. `scrapers/eiir/scraper.py`: the page budget (`PAGE_TIME_BUDGET_SECONDS = 45`, line 39, measured from thread start at ~103) must be measured from `arrival`. Pass `arrival` (or a `deadline`) into the scraper through an optional parameter that defaults to "now", so existing callers and tests keep working. The budget remaining after queueing is what the scraper may use. *Corrected (M8):* the code computes remaining time **only** in the pagination loop (`_read_further_pages`, 244-292), so that is the only step the budget caps. `_submit_search` (goto 45 s, selector 20 s, networkidle 20 s; two attempts and a 2 s pause, 199-211) and `_enrich_with_details` (20 s + 10 s per opened case page, 294-330) keep their existing timeouts and are **not** capped in this stage. Capping them would be a separate change (D21).
3. If the budget is already used up **before the first search** (the queue wait took it all), return the existing EIIR error shape with a clear message, never a verdict. Commit `7f213db` established that an error page must never read as a clear, and this must be preserved.
4. **Truncated results (H3, decided: preserve the contract).** When the pagination budget runs out, the result keeps **today's contract**: `truncated: true`, the verdict computed from the pages read (possibly `not_on_register`), and **no `error`**. Do not change the verdict, `in_iva` or `error` logic. `truncated` stays in the response and must be accurate. **Limitation, stated plainly:** the inspected CAT consumer (PR15) does not read `truncated`, so a truncated `not_on_register` currently reads as a clear in CAT. Measuring the budget from arrival means a request that queued for up to `EIIR_QUEUE_TIMEOUT` (10 s) reads up to ~5 fewer pages (~2 s a page), so truncated "clears" can become **more frequent** than today. Before Stage 10 is deployed, report this to the user (Q17) with the Stage 4/5 data on how often EIIR queues and how often `truncated` is true. The user may choose to deploy it, or to keep the budget from thread start until D23 is decided. Any change to the verdict/error contract is D23, which requires a fresh read-only inspection of the deployed CAT consumer first. CAT is not modified.
5. Log `truncated` (true/false) and `pages_read` in the EIIR job log line (no names), so the truncation rate can be measured with the Stage 4 script.

**Inspect first:** `scrapers/eiir/scraper.py` fully, `scrapers/eiir/models.py`, `scrapers/eiir/tests/`.

**Tests:** fake browser or page timing. Queue wait reduces the pagination budget. A queue that uses the whole budget before the first search gives the EIIR error shape, never a verdict. A budget that runs out during pagination gives `truncated: true` with today's verdict logic and no `error` (the existing contract, asserted explicitly so a later change cannot alter it silently). `truncated` is present in every EIIR response. Existing EIIR tests pass unchanged (including `test_pagination.py`). Run the full suite.

**Acceptance:** the EIIR pagination budget is measured from arrival; the first search and the case pages keep their documented existing timeouts (worst case recorded in PR7, not claimed as ≈45 s); an exhausted budget before the first search never produces a verdict; truncated results keep today's contract with `truncated` accurate and present; the truncation trade-off has been reported to the user (Q17); and the suite is green. After this stage, `grep -n "run_in_executor(None" backend/app/scrapers/service.py` returns **nothing**.

---

### Stage 11: Disk and file hygiene

**Why:** P10, P18, P20, P21, P23. Unbounded disk growth, torn or overwritten files under concurrency, and browser resources left open after a failure.

Do these as **separate sub-stages** (11a–11g), one commit-sized change each. 11g (LR BG atomic duplicate-order check, M7) is a **behaviour change to a paid ordering workflow**, approved separately, and must stay its own commit. They keep their place after Stage 10; the only cross-stage dependencies are the ones already stated (option B of §2.11 needs the 11b IDU hardening before Stage 8; the `atomic_write_json` helper is created in Stage 5 and the guarded `/idu/start` writer in Stage 8, and 11b applies the helper to the remaining writers).

- **Decided 2026-12-24 (Q28) and done in Phase 4 checkpoint 1:** the file is now `output/taxman_{salary}_{stamp}.json` (Stage 2 helper). It accumulates, one file per job; listed for the 11e inventory and Q12. *Original note:* **Carried over from Stage 2 (recorded 2026-12-23):** `output/taxman_{salary}.json` (`scrapers/listentotaxman.py` `_save_json`, ~1107) was deliberately left unchanged in Stage 2. Two jobs with the same salary write the same file (last one wins). Handle it within Stage 11: record its writers under 11b and list it in the 11e inventory. Do not rename it without the user's approval.
- **11a**: child maintenance (`scrapers/child_maintenance/scraper.py` 228-242): delete the per-run profile dir `run_{ts}` in a `finally` after the browser context closes (`shutil.rmtree(path, ignore_errors=True)`). Confirm no later code reads it. This is part of the originally agreed plan and is not a retention policy: the job deletes **only its own** temporary profile, only after its own browser has closed, and never another run's or an older profile. Clearing existing old `run_*` directories is a retention decision for 11e and needs the user's approval.
- **11b**: atomic writes with **unique temporary filenames**. *Corrected after review:* a fixed temp name (`path.with_suffix(".tmp")`) is not safe, because two threads or processes writing the same target would share one temp file and could `os.replace` each other's half-written data. Use the shared helper `atomic_write_json(path, data)` created in Stage 5 (`backend/scrapers/common/atomic.py`, proposed). Its rules:
  - temp file in the **same directory** as the target (so `os.replace` is atomic, same filesystem), named `f".{path.name}.{os.getpid()}.{threading.get_ident()}.{uuid4().hex}.tmp"`, or created with `tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False)`;
  - write, `flush()`, `os.fsync()`, close, then `os.replace(tmp, path)`;
  - on any failure, delete the temp file (`try/finally`), and keep the existing caller behaviour (log-and-continue or raise, whichever the caller does today);
  - on Windows `os.replace` can fail with `PermissionError` if a reader has the target open; production is Linux, so do not add retry logic unless a local test needs it, and then only for Windows.
  - **Atomic is not the same as serialised.** Atomic replacement prevents partial files, but two complete writes to the same file still race (last one wins). For every destination below, record who can write it: where more than one writer can exist at the same time, serialise them with a per-path lock (cross-process: the same striped lock files used by the Stage 8 guarded writer, chosen by a stable hash of the target path; never a new lock file per target) and state which write must win. Already covered: IDU session file and OTP state are written under `otp_guard.idu_login_lock()`; `/idu/start` results use the guarded writer from Stage 8 (first terminal write wins). LR BG results: order and poll for one `message_id` may overlap; use a per-path lock and keep today's write order (the `in_progress` marker, then the final result), changing nothing in the `in_progress` logic (the atomic check-and-mark is 11g, a separate commit).
  - Apply it to: `_save_idu_result` (service.py 87-90; already done through the Stage 8 guarded writer, so only confirm); `save_session` (`scrapers/idu/session.py` 12-28); `otp_guard._write_state` (`scrapers/idu/otp_guard.py` 94-98, fixes P18); and the existing "atomic" writers that use non-unique temp names: `scrapers/landregistry_bg/service.py` 356 (`f"{path}.tmp"`, fixed name: concurrent order + poll for one message_id could collide) and `scrapers/propertydata/client.py` 177 (pid-only name: two threads of one worker can collide). The LR BG change must touch **only** the temp-file naming, never the `in_progress` logic.
  - Also inspect the Rightmove session file writer (`output/rightmove/session.json`, `scrapers/rightmove/scraper.py`) and apply the helper if it is written during requests.
  - IDU session hardening (§2.11, needed for option B and useful for A): `load_session` retries once after a short pause when the file exists but cannot be parsed, before reporting "not loaded"; and `delete_session` on an invalid session is moved **under** `otp_guard.idu_login_lock()` (re-check validity under the lock before deleting). These are small logic changes in `scrapers/idu/scraper.py` / `session.py`; keep them in their own commit within 11b and run all `scrapers/idu/tests`.
- **11c**: debug artefacts (`scrapers/eiir/scraper.py` 136-138 `debug/eiir_last.html`; `scrapers/counciltax/scraper.py` 186-188, 211-213; `scrapers/rightmove/scraper.py` 741 `DEBUG_DIR`): inspect whether each overwrites or accumulates. Under concurrency, give overwritten "last" files the unique-name helper, or document that they are best-effort. **Do not add any deletion or pruning here** (decided, Q11): record the accumulating ones in the 11e inventory, and add pruning only later, with a retention period the user has approved.
- **11d**: `SESSION_RESULT_DIR = Path("backend/output/sessions/results")` (service.py 81) is cwd-relative. In the container (cwd `/app`) it resolves to `/app/backend/output/…`, **not** the `scraper_output` volume. Decide with the user whether results should survive restarts. If so, anchor it like `otp_guard._SESSIONS_DIR` (otp_guard.py 52). Retention of these files follows the safe cleanup rule introduced in Stage 8 (§2.11), which replaces the age-only `_cleanup_old_sessions` behaviour.
- **11e**: **artifact inventory and approval (decided, Q11; inventory only, no deletion).** Produce a table, in this guide or a linked doc, of every artifact the app writes: evidence screenshots and PDFs (local `static/screenshots`, `static/pdfs`, and S3), debug HTML/PNG (`debug/`, `DEBUG_DIR`), browser profiles (`chrome_profile`, child-maintenance `run_*`, Parkers persistent contexts), downloads, `output/` JSON/XLSX files, session and state files, lock files, the PropertyData cache, LR BG stored results. For each: path, volume (or image filesystem), writer, growth pattern (overwrite or accumulate), current size if the user provides it, and **whether CAT or the frontend may depend on its URL or contents** (e.g. a local `/static/...` URL returned when S3 upload fails, `scrapers/propertydata/evidence.py` 140-145). Then present it to the user with a proposed retention period per type. **Do not implement automatic deletion and do not choose retention periods without the user's approval.** Any later cleanup must: never delete files of a running job or an active browser profile, delete only files the inventory marks as safe, log what it deleted and any failure, and log remaining disk usage. Lock files and `pool_config.json` are never deleted (§2.3).
- **11f**: **browser cleanup on failure (P20, PR10), one scraper per commit.** Kept separate from every other change, including browser reuse (D1) and any architectural change. For each scraper in Appendix A that is reached from a request: make sure that a failure at **each** initialisation step (Playwright start, browser launch, context creation, page creation) and at each later step (navigation, screenshot, upload) still closes whatever was already opened, in reverse order, with nested `try/finally` (or `ExitStack`), and that close errors are logged, not raised over the original error. Confirmed leaks to fix first: `ListenToTaxmanScraper.__init__` (`listentotaxman.py` 183-198) and `IDUScraper.__init__` (`scrapers/idu/scraper.py` 65-77), where a failure inside the constructor skips `close()`. Fix them inside the constructor (clean up what was started, then re-raise) so callers and the slot logic do not change. Do not change scraping logic, retries or timeouts in these commits.
- **11g**: **LR BG atomic duplicate-order check (M7). This is a separately approved code change to the LR BG paid ordering workflow, not a documentation clarification.** Own commit, after 11b (it needs 11b's unique-temp `atomic_write_json` for `_store_result`, and the striped per-path lock from `scrapers/common/locks.py`).
  - **Today (P23):** `poll()` (`scrapers/landregistry_bg/service.py` 455-484) reads the stored result for `<base>` (474-477), returns it if it shows the OC1 stage or `ok`/`no_document`/`in_progress`, and otherwise writes `in_progress` (478-479) and polls, which may place the paid OC1 order. Read and mark are separate steps, so two concurrent EPD polls for one `<base>` (in two workers, or two threads of one worker; `LR_BG_MAX_GLOBAL` is 8) can both pass the check and both order.
  - **Change (approved):** in `poll()`, perform "read the stored result, decide, write `in_progress`" **while holding the per-path lock for `<base>`'s result file**, so exactly one caller marks `in_progress` and proceeds, and every other caller sees the marker (or the final result) and returns it. The lock is held **only** for the check-and-mark (milliseconds), **never** across the HMLR HTTP call; the final `_store_result` after `_poll` takes the same lock for its write. Everything else is unchanged: the conditions in 476, the order of writes (`in_progress`, then the final result), response shapes and codes, the client, retries and timeouts. Paid-call semantics are unchanged, apart from the duplicate being prevented.
  - **`order()` (open, Q14/PR17):** `order()` writes `in_progress` but has **no** duplicate check, so two `order()` calls with the same `message_id` both order. Adding a check there ("if the stored result for this `message_id` is `in_progress` or final, return it instead of ordering") would change `order()`'s observable behaviour for repeated ids. It is **not** implemented until the user confirms it (Q14). If confirmed, it uses the same lock in the same way, in the same 11g commit.
  - **Known, unchanged (D10):** an `in_progress` marker left by a crash mid-order still blocks that `<base>` from being polled into a new order (today's behaviour). Recovery stays deferred (D10).
  - **Inspect first:** `scrapers/landregistry_bg/service.py` 332-484 and `tests/test_landregistry_bg_service.py` (it includes `test_polling_the_same_search_AGAIN_never_orders_twice`).

**Tests (11e):** none beyond the full suite; 11e changes no code. **Tests (11f):** with a fake Playwright object whose `start`, `launch`, `new_context`, `new_page`, `goto` and `screenshot` can each be made to raise, assert for each failure point that every object opened before it is closed exactly once, the original exception (or the scraper's existing error result) reaches the caller, and nothing is left open. Repeat a failing job 50 times and assert the fake's count of open browsers returns to 0 (the real-process check is PR6, on a test machine, with approval). *Added (L9):* because `BROWSER_EXECUTOR` reuses a fixed set of threads, also run each failing job and then a **succeeding job on the same executor thread** (an executor of size 1). Assert the second job succeeds, so a Playwright instance leaked by the first failure cannot break later jobs on that thread.

**Tests (11g, M7):** fake BG client; no network. (a) Two processes (spawn) and, separately, 8 threads poll the same EPD `<base>` at the same moment with a fake `_poll` that sleeps 0.5 s and counts "orders": exactly **one** order is placed, and every other caller returns the stored `in_progress` (or final) result in today's shape. (b) The lock is not held during the fake HTTP call: a `stored_result` read for that `<base>` during the sleep answers within 0.2 s with `in_progress`. (c) The existing LR BG tests pass unchanged, including `test_polling_the_same_search_AGAIN_never_orders_twice`. (d) Sequential behaviour is unchanged: the first poll, a repeat poll after completion, and a poll with no `<base>` give today's results byte for byte. If Q14 is confirmed, the same three tests for `order()`.

**Tests (11a–11d):** temp dirs. The profile is removed after a fake run (including on exception). Atomic write leaves no partial file when the write is interrupted (mock `os.replace` failing) and leaves no temp file behind. **Concurrent writers:** 8 threads and 2 processes (spawn) write different payloads to the same target 200 times each while a reader loops `json.load`; the reader never sees a partial or invalid file, and the final file equals one of the payloads. Two temp names generated in the same thread and microsecond differ. IDU session: a torn/invalid file followed by a valid one on retry is loaded (fake context); `delete_session` is only called while the (fake) login lock is held. Serialised writers: two processes writing the LR BG result for one `message_id` under the per-path lock end with a valid file and the expected final write. Run the full suite.

**Acceptance:** each sub-stage is green on its own, with no change to response shapes. 11e ends with the inventory delivered and no deletion implemented. 11g: concurrent EPD polls for one `<base>` place exactly one order, the lock is never held across the HMLR call, and sequential results are unchanged. 11f leaves no browser object open after a failure at any initialisation step.

---

### Stage 12: IDU API client efficiency (no change to paid-call semantics)

**Why:** P13.

**What** (*corrected after review*): reuse HTTP connections through **thread-local** `requests.Session` instances, not one session shared by all threads. `requests.Session` is not documented as thread-safe (its cookie jar and adapter state are shared mutable objects), and API jobs run concurrently on `API_EXECUTOR` threads.

- Inspected: `IDUApiClient.__init__` already accepts a `session` argument (`scrapers/idu_api/client.py` 130-133) and `_new_session()` builds one with the truststore adapter (87-94); `search()` creates a new client per call (`scrapers/idu_api/service.py` 131). So the change can stay in `service.py`: keep a `threading.local()`, create the session lazily per thread with `_new_session()`, and pass it as `IDUApiClient(config, session=…)`. `API_EXECUTOR` has a fixed number of threads, so there are at most `SCRAPER_API_MAX_PER_WORKER` sessions per worker.
- Register each created session in a lock-protected list so `concurrency.shutdown()` (or a small hook it calls) can close them (§2.10).
- Another thread-safe approach is acceptable **only if** repository inspection shows it is safe (e.g. a single shared session whose adapter is the only shared state and no cookies are used). Document the evidence in the commit; otherwise use thread-local.
- Keep the OAuth token cache per process (`scrapers/idu_api/provider.py` 44-65, `_TokenCache`, already lock-protected). *(Line references corrected after review: `provider.py` has 231 lines; the previous "213-242" and "380-397" did not exist. Report polling is `IDURestProvider._wait`, `provider.py` 206-224.)*
- Retry policy: the existing behaviour (retry only if the request never reached the server, or on 429) **must stay exactly as is for `POST /reports`**. Optionally allow retry on 5xx or read timeout for **idempotent GET polls only** (`client.py`, `provider.py` `_wait`), within the existing poll budget (`config.py`: poll 30 s, interval 2 s). Make that a separate, explicitly approved change.
- PropertyData (`scrapers/propertydata/client.py` 61-73) has the same per-call session pattern. Applying the same thread-local reuse there is optional, a separate sub-stage (12b), and must keep its cache and 429/503 retry behaviour unchanged.

**Tests:** mocked HTTP (e.g. patch `requests.Session.request`). Two searches on the **same** thread reuse one session; searches on **different** threads get different sessions (assert by `id()` and thread ident). Concurrent fake searches on 4 threads do not share a session object. `POST /reports` is never retried after a read timeout. Shutdown closes every registered session. Existing `scrapers/idu_api/tests` pass. Run the full suite.

**Acceptance:** no extra paid calls are possible, sessions are reused per thread and never shared between threads, they are closed on shutdown, and the suite is green.

---

### Stage 13: Fixed waits replaced by condition waits (one scraper per sub-stage)

**Why:** P12. Shorter jobs hold browser slots for less time, which effectively increases capacity without more hardware.

**What:** per scraper, replace `page.wait_for_timeout(N)` / `time.sleep(N)` with waits on the actual condition (`wait_for_selector`, `wait_for_url`, `expect_response`, `wait_for_load_state("domcontentloaded")`). Keep a fixed wait **only** where it is a deliberate rate-limit or anti-bot pause, and add a comment saying why. Order by benefit: LR portal (~25 waits), taxman (~13), IDU (`scrapers/idu/scraper.py` 570-571, 644, 663, 668/678/722/748/751), then the others.

**Rules:**

- One scraper per sub-stage.
- **Define readiness first.** For each wait being replaced, write down (in a code comment) the condition that shows the data or evidence is actually ready, not just that the page loaded: e.g. a results table with at least one row or an explicit "no results" element, a value element with non-empty text, a specific network response having arrived. A page that is loaded but not ready must not be read.
- **Keep a maximum wait.** Every condition wait has an explicit timeout no longer than the fixed wait plus the existing step timeout it replaces; on timeout, follow the scraper's existing failure path (error result, or its existing retry), never read the page as complete (PR9).
- **Handle missing elements and late responses** the way the scraper already handles them; do not add new retries.
- **Compare results before accepting.** For each approved live run, capture the extracted result with the old code and with the new code for the same inputs (where the site allows it), and compare field by field. Any difference in extracted values, or evidence captured before the page was complete, blocks the change.
- Unit tests cannot prove these changes. **A live run against the real site is required, and needs the user's explicit approval each time.** IDU and LR live runs involve real accounts, OTP emails and possibly fees.
- Record before/after `run_ms` from the Stage 4/5 logs (p50/p95 with the Stage 4 script, not averages).

**Acceptance:** the scraper's tests are green, an approved live run succeeds with the same output fields **and the same extracted values** as the old code, the evidence shows the complete page, and `run_ms` does not regress.

---

### Stage 14: Container limits, log rotation, healthcheck (REQUIRES APPROVAL)

**Why:** a guard rail for the shared host. This changes deployment configuration, so **stop and ask before doing it.**

**Proposal** (`docker-compose.yml` only):

- `mem_limit: 4g`, `memswap_limit: 4g`, `cpus: 2.0`. Valid **only together with** the Stage 7–10 cap of 4 browser jobs, and **only after** per-job memory is measured (§3).
- `logging: driver json-file, options max-size 10m, max-file 5`.
- Optionally point the healthcheck at a cheap API endpoint, so it covers Uvicorn and not just nginx. Do not add any endpoint that triggers a scrape.

The user applies it with their normal deploy (this recreates the container). Claude does not run it.

**Acceptance:** the user has approved the change and the values are justified by measured data. After deploy, `docker stats` shows the limits, and no OOM kills occur during normal use (the user checks).

**Correction (2026-12-24, §C.8 R6; now Phase 7 step 4).** The `4g` and `2.0` values above are placeholders, not recommendations.
- `mem_limit` is sized from measured `anon` at full concurrency, plus headroom, plus tmpfs, `/dev/shm` and warm browsers if adopted. It is not sized from `memory.peak`, which includes reclaimable page cache.
- `cpus` is sized from measured CPU-seconds per job × the target concurrency. Too low a value throttles browser jobs and raises the busy rate.

---

## 5. Concurrency rules (summary for implementers)

1. **Global browser limit is enforced by file locks across both Uvicorn processes** (`SCRAPER_BROWSER_MAX_GLOBAL`, default 4). Do not use process-local semaphores for global limits. They would allow 2× the cap with 2 workers.
2. **Every Chromium launch in a request path holds exactly one global slot** for its whole lifetime, including internal retries and evidence rendering.
3. **Scraper-specific limits:** IDU browser 1 container-wide (file slot pool, option A, recommended) or 1 per worker (local pool, option B), as decided under §2.11, plus the existing cross-process login FileLock. LR portal 1 globally (file slot pool). Parkers 1 globally (file slot pool; shared profile, H4). Any scraper whose jobs share a fixed browser profile gets a global limiter of 1.
4. **Acquire order:** scraper limiter / provider pool, then global slot / API permit, then executor. Release in reverse, triggered by the job Future completing.
5. **Bounded waiting, in time and in number:** browser 60 s, EIIR 10 s, IDU 60 s, API 30 s by default, and at most `*_MAX_WAITING_PER_WORKER` waiters per worker (`IDU_START_MAX_PENDING_PER_WORKER` for `/idu/start`). Beyond either bound: busy at once. Waiting happens in the event loop, never in a thread.
6. **Busy means the existing result shape plus `error`, with HTTP 200** (per-route table in §2.6). No new keys, no new status codes (HTTP 503 is deferred, D5). **Unexpected exceptions keep today's behaviour** (HTTP 500 where the service function has no `except` branch, M1); the pools re-raise them unchanged.
7. **API concurrency:** per worker, `SCRAPER_API_MAX_PER_WORKER` (default 4, so **8 across 2 workers**), in its own executor, plus a **global** provider pool per paid provider. Never blocked by browser jobs.
8. **No thread ever blocks waiting for capacity.** Existing in-thread locks (`_idu_operation_lock`, the login FileLock) remain only as safety nets.
9. **Paid APIs:** the pool never retries. Existing client retry rules are authoritative.
10. **Slots belong to the running work.** Cancelling or timing out a request never releases a slot while its thread runs, and a failed `submit` releases what admission took. Async scrapers are called through their sync entry points so no work hides in another executor.
11. **Queue timeout is not an execution deadline.** Run time is bounded only by each scraper's own timeouts; no thread is killed. A total deadline from arrival is enforced only on the routes §2.8 lists as enforced (EIIR after Stage 10); every other route relies on its existing scraper-level timeouts.
12. **Lifecycle:** executors start in the lifespan, stop in the lifespan; `stopping` is set by a hook on the stop signal, **before** Uvicorn drains requests, wrapping (never replacing) Uvicorn's own handler (H1, §2.10); stopping workers refuse new work and release current waiters with the busy shape. `/idu/start` jobs are not durable across restarts.
13. **Atomic writes use unique temp names** in the target's directory, then `os.replace`; destinations with more than one concurrent writer are also serialised by a per-path lock (stripe chosen with a stable hash, never `hash()`), and for `/idu/start` results the first terminal write wins and a missing file is never recreated by a terminal write.
14. **Complete or error.** Busy and partial extraction are returned in the existing shape with `error` set, never as complete; no new keys, no new status codes. Exceptions: EIIR's truncated result keeps today's contract (`truncated: true`, no `error`; a known limitation that CAT reads as a clear, H3, D23); an unexpected exception keeps today's HTTP behaviour (M1).
15. **Validated configuration.** Invalid settings log an error and use a safe bounded default; never unlimited; a cross-worker mismatch disables only the affected pool. The configuration record's generation key is master PID + master start time + boot ID (H2), never the PID alone.
16. **No deletion without approval.** Apart from the agreed 11a per-run profile cleanup and the `/idu/start` result retention (unchanged 1 h, made safe), no automatic deletion of artifacts until the user approves retention periods (11e).
17. **Paid duplicate orders.** LR BG's EPD-poll check and its `in_progress` mark happen atomically under the per-path lock (11g, a separately approved workflow change); the lock is never held across an HMLR call.

---

## 6. Testing strategy

| Level | What | How |
|---|---|---|
| Unit | Slot pool, local pool, bounded wait, release idempotency and thread-safety, naming helper, IMAP timeout wiring, atomic writes with unique temp names | `backend/tests/` (new files proposed: `test_concurrency.py`, `test_naming.py`, `test_atomic_write.py`), temp dirs, no network |
| File locks (both OSes) | Two acquires in one process exclude each other; releasing one slot leaves others held (no `lockf`); Windows `lseek` before lock/unlock; fds non-inheritable; lock dir unusable → fail closed | Stage 5 tests; Linux path in a local Linux container/WSL (production container only with approval) |
| Integration | service.py functions with **fake scrapers/clients** (monkeypatched classes); FastAPI `TestClient` against `urls.py` routes; JSON shape snapshots before/after; lifespan startup/shutdown via `with TestClient(app)` | No browsers, no real HTTP |
| Concurrency | N jobs vs cap; cross-process via `multiprocessing` (spawn); IDU serialisation (per option); LR global 1; provider pools global across processes; API total = per-worker × workers; API not blocked by browser; EIIR admitted while IDU queues | Dummy `time.sleep` jobs; record start/end into shared state and assert peak ≤ cap |
| Queue capacity | Waiting room full gives immediate busy; waiting counts return to 0 after admit/timeout/cancel; `/idu/start` pending cap; `MAX_WAITING=0` | Dummy jobs holding all slots |
| Cancellation | Cancel while waiting; cancel between admission and submit; cancel while running (slot held until thread ends); async scrapers (Nationwide, Rightmove) cancelled while their sync job runs; 500-iteration timeout/cancel race stress, final free count == capacity | `asyncio` task cancel; injected hooks |
| Shutdown | Stopping refuses new work and waiters with busy; running jobs waited for up to grace; executors shut down; pending `/idu/start` result files set to "Service restarting"; thread-local HTTP sessions closed | Call `shutdown()` directly; `with TestClient(app)` |
| Stop-signal hook (H1) | Hook installed only over a bound `handle_exit` on the main thread, else one WARNING and skipped (expected under TestClient); wrapper calls `request_stop()` then the original handler with the same arguments; never double-wrapped; restored on `shutdown()`; on Linux, SIGTERM to a real `--workers 2` run makes waiting requests return busy at once while Uvicorn's own shutdown still completes | Unit tests with a fake `Server`; Linux subprocess test bound to 127.0.0.1 (local Linux container/WSL, Q6) |
| Generation key (H2) | Key = master PID + master start time + boot ID; same master gives the same key in both workers; a reused PID with a different start time or boot ID is treated as stale; `/proc` unreadable on Linux fails closed; two workers racing to initialise agree on one record | Stage 5; fake `/proc` readers; spawn processes |
| Parkers limiter (H4) | Never two Parkers jobs at once across both workers; a second Parkers request waits or gets busy; other browser scrapers unaffected | Stage 7; spawn processes, fake scraper |
| Unexpected exceptions (M1) | A scraper exception inside a pool reaches the route exactly as today (HTTP 500 where the service function has no `except`; existing error dict where it has one); slots released; only `CapacityBusy` becomes the busy shape | Stages 5–8; TestClient with `raise_server_exceptions=False` |
| LR BG duplicate order (M7, 11g) | Concurrent EPD polls for one `<base>` place exactly one order; lock never held across the HMLR call; sequential results unchanged | Stage 11g; fake client, threads and spawn processes; no live orders |
| Session isolation | IDU: two processes never run IDU browser jobs at once (option A) or one per worker (option B); `/idu/result` readable from a different process than the one that ran `/idu/start`; torn IDU session file re-read; `delete_session` only under login lock; LR portal never overlaps across processes | Fake IDUScraper / LR scraper; spawn processes sharing temp dirs |
| Failure handling | Queue timeout gives busy shape; job raises, so slot released and the exception reaches the route unchanged (M1); `submit` failure releases what admission took (`RuntimeError` → busy "stopping", anything else re-raised); child process killed (`terminate()`, and `SIGKILL` on Linux), so slot released; IMAP timeout; EIIR budget exhausted before the first search gives the error shape; EIIR truncated result keeps `truncated: true` (H3, known limitation); done-callback release error does not leak other slots | Mocks and `terminate()` |
| Configuration | Invalid values → ERROR + bounded default, app starts; two workers racing to create the record with same/different settings; stale generation replaced; mismatch disables only the affected pool | Stage 5; spawn processes, temp lock dir |
| Response compatibility | Per route: success, busy, timeout, provider failure, browser crash and partial results keep the existing keys/types and HTTP 200, carry `error` unless complete per PR9; PropertyData evidence failure/busy keeps the valuation with `screenshot_url` null; LR auth failure never reads as a property result; frontend handling checked by reading `App.jsx` | Stages 6–10; fakes, key-set snapshots |
| Secrets in logs | Sentinel credentials in query strings never appear in the `uvicorn.access` log, application logs, the LR portal traceback or IDU error responses/tracebacks | Stage 1: a unit test feeding a `LogRecord` in Uvicorn's access format (`full_path` at `args[2]`) through the filter, plus a `--workers 2` subprocess test bound to 127.0.0.1 that checks the real access log (TestClient does not exercise the access logger, M2); log capture for application logs |
| Browser cleanup | Failure injected at each init/close step leaves nothing open; 50 repeated failures leave 0 open | Stage 11f; fake Playwright |
| Result files | Shutdown vs completion race (first terminal write wins); a terminal write never recreates a deleted file; orphans detected by owner liveness (dead owner or stale generation), age only as fallback; `_owner` stripped from `/idu/result` responses; cleanup runs off the event loop at most once per 60 s; safe cleanup; late polls; concurrent writers serialised | Stages 8, 11b; spawn processes |
| Monitoring | Stats line content and interval; percentile script on a fixture log | Stages 4–5 |
| Regression | Full suite after **every** stage: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider scrapers tests` from `backend/` (baseline 310 passed, 19 subtests; after Stage 1: 331 passed, 19 subtests; after Stage 2: 360 passed, 19 subtests; after Stage 3: 389 passed, 19 subtests; after Stage 4: 450 passed, 65 subtests; after Stage 5: 571 passed, 2 skipped (Linux-only tests), 305 subtests). **Always pass `scrapers tests`.** New subprocess tests that start Uvicorn on Windows must give it its own console and stop it with `taskkill`, never a console break (see the Stage 4 status block).  `backend/pytest.ini` (`testpaths = scrapers tests`) makes a bare `pytest` from `backend/` safe. From the repo root, or with `pytest backend`, it still collects `backend/scratch/test_*.py`: manual scripts that run live scrapes and external calls at import (see the Stage 2 incident note) | Count must not drop, except for tests deliberately replaced and explained. *Cadence revised 2026-12-24 (§C.6): the full suite (about 106 s, 571 passed + 2 Linux-only skipped, 305 subtests) runs at the end of each phase and before any deployment; targeted tests run per step* |
| Live | Only Stage 13, or any test that hits real sites or paid APIs | **Explicit user approval each time**; never IDU login, IDU API reports, PropertyData, or LR BG orders without approval |

Response-shape regression: before changing a service function, capture its success and error `to_dict()` key sets in a test. Assert the same sets afterwards.

---

## 7. Acceptance criteria (per stage, condensed)

*Kept as detail. The binding acceptance criteria are now per phase (§C.7), with the final checklist in §C.11.*

| Stage | Done when |
|---|---|
| 0 | **Done 2026-12-23 (§0.5):** baseline 310 collected, 310 passed, 0 failed, 0 skipped (19 subtests); branch/HEAD/status recorded; uncommitted work preserved; deployed commit unknown |
| 1 | **Implemented and tested on Windows 2026-12-23; Linux run pending (§11.6); not committed.** No env dump; no username/password/length in application logs, the Uvicorn access log (proved by the unit filter test and the `--workers 2` subprocess test, not TestClient), the LR portal traceback or IDU error responses (sentinel tests); `.env` excluded from image; nginx access-log risk, old-image cleanup and rotation reported to the user (not changed by Claude) |
| 2 | **Implemented and tested on Windows 2026-12-23; not committed.** All evidence filenames in scope carry an 8-hex random suffix, with prefixes, extensions, clocks and URL formats unchanged (29 tests; full suite 360 passed; the per-site tests fail on the pre-Stage-2 code). IDU and Rightmove deferred; `taxman_{salary}.json` left for Stage 11 |
| 3 | **Implemented and tested on Windows 2026-12-23; Linux pending; not committed.** Both IMAP constructors get a timeout (`OTP_IMAP_TIMEOUT`, default 30), capped by what is left of a monotonic 120 s budget; every send and read is re-armed, nothing starts after the deadline, LOGOUT is bounded; failure path unchanged (29 tests; full suite 389 passed; the old code hangs on a stalled server) |
| 4 | **Implemented and tested on Windows 2026-12-23; Linux pending; not committed.** One timing line per API request (full route template via the public `url_path_for`, status, ms, outcome; no query, path values, headers, body or client address; `/static` and `/files` skipped); `tools/job_stats.py` gives nearest-rank p50/p95/p99/max and outcome counts for request lines and the Stage 5 job format; both two-worker tests are Windows-safe (61 tests; full suite 450 passed) |
| 5 | **Implemented and tested on Windows 2026-12-23/24; not wired; Linux pending (M4 gate before Stage 6 deploy); not committed.** 121 new tests (+2 Linux-only skipped); full suite 571 passed. Criteria: module plus tests (incl. cross-process, crash release, waiting-room, cancellation, submit failure, exception passthrough, stop-signal hook, generation key (H2), Parkers pool, empty lock files, stable stripe hash, shutdown, file-lock semantics, settings validation, configuration record, stats line, atomic writer helper) green; not wired. The Linux `fcntl` path, the Linux stop-signal test and PR13 are a **gate before Stage 6 is deployed** (M4), not a Stage 5 blocker |
| 6 | M4 gate met (Linux `fcntl` path, generation key and stop-signal test verified on Linux); PR14 checked; lifespan wired with `await start()` and the stop-signal hook; API routes on API pool with global provider pools (default 8 unless documented); shapes identical; unexpected exceptions unchanged (M1); PropertyData evidence failure/busy keeps the valuation and evidence waits at most 10 s; no partial result returned as complete; no paid calls in tests **Phase 2 status (2026-12-24): met on Windows except the M4 gate (Linux, deferred) and PR14; see §C.7 Phase 2.** |
| 7 | The nine functions in Stage 7's scope capped globally and off the default/internal executors; Parkers never runs twice at once container-wide (H4); remaining `run_in_executor(None` hits are only IDU sync, LR portal and EIIR; busy shape correct; unexpected exceptions unchanged (M1) **Phase 2 status (2026-12-24): met on Windows; Linux cross-process run deferred.** |
| 8 | IDU limit per the approved option (§2.11); `/idu/start` bounded (pending cap) and writes `processing` before replying; guarded writer (first terminal write wins, no resurrection); orphans by owner liveness; cleanup off the loop; safe result cleanup; no deduplication; no per-request threads; EIIR not starved **Phase 3 status (2026-12-24): met on Windows; IDU cross-process run on Linux deferred; the 300 s CAT condition needs measurement (§C.7 Phase 3).** |
| 9 | ≤ 1 LR portal job container-wide; slot held until the browser work ends; auth failures never read as property results **Phase 2 status (2026-12-24): the cap and slot rule are met on Windows. Auth failure and the error page give errors, but a displaced session returns `error: "no_results"` (Q34, P4).** |
| 10 | Q17 answered before deploy; EIIR admission fast; budget exhausted before the first search gives the error shape; truncated contract unchanged (`truncated: true`, no `error`; known limitation H3, D23); `truncated` and `pages_read` logged; no `run_in_executor(None` left in service.py |
| 11a–f | Each hygiene item done separately; atomic writes use unique temp names and multi-writer destinations are serialised; 11e inventory delivered with no deletion implemented; 11f cleanup fixes one scraper per commit, no browser left open after any init failure (incl. thread-reuse test, L9); suite green |
| 11g | Separately approved: concurrent EPD polls for one `<base>` place exactly one order; lock never held across the HMLR call; sequential results unchanged; Q14 (`order()`) answered or left as documented |
| 12 | Thread-local session reuse (never shared between threads), closed on shutdown; `POST /reports` never retried after it may have reached the server |
| 13 | Per scraper: readiness conditions defined; approved live run OK with the same extracted values as the old code; `run_ms` not worse |
| 14 | Approved by user; values backed by measurement; recalculated if Stage 19 or 20 is adopted (§12.4) |
| 15 | Per-scraper launch CPU, job CPU and job peak memory recorded as *Measured* with the date; host picture recorded; PR8 closed (§12.5) |
| 16a–g | Each sub-stage on its own: CPU lower and RAM not higher (Stage 15 method); extracted values identical (16b by fixture equivalence); effective Chromium flags unchanged unless approved (16f); evidence screenshots unchanged |
| 17–21 | Each within the approved RAM budget (Q18); CPU per job lower by measurement; results and evidence identical; deployment changes (20, 21) approved by the user |

Every stage also requires the full suite to be green, and a report of changed files, test results, remaining risks and anything not completed.

---

## 8. Risks and safeguards

| Risk | Safeguard |
|---|---|
| **Session isolation**: one IDU session file shared by both workers, delete-outside-lock, conflict-page displacement (P14); LR single account displacement | IDU: option A (one IDU browser job container-wide, recommended) or B (one per worker plus hardening), decided by the user (§2.11); cross-process login FileLock kept; atomic `save_session`, torn-read retry, delete under lock (11b). LR: global pool of 1 (Stage 9). Never run two LR portal jobs at once. |
| **Unbounded waiters** under a burst (P16) | Per-worker waiting-room caps and `/idu/start` pending cap; busy at once beyond them |
| **Slot released while Chromium still runs** (request cancelled, async scraper with its own executor) | Done-callback is the only release path after submit; async scrapers called via sync entry points (§2.3, §2.9); cancellation tests |
| **Lost permits** (timeout/cancel races) | `LocalSlotPool` instead of `asyncio.Semaphore` + `wait_for`; stress test |
| **API totals misread** (4 per worker = 8 total) | Documented; global provider pools for paid providers (§2.4) |
| **Unclean shutdown** (hung exit, lost `/idu/start` results, orphaned Chromium) | Lifespan shutdown with grace below the stop timeout; pending results set to "restarting"; orphan check PR6 |
| **Shutdown drain order** (P25): Uvicorn waits for open requests, with no timeout, *before* the lifespan shutdown runs, so waiters could keep queueing past supervisord's 10 s stop timeout and be SIGKILLed | Stop-signal hook sets `stopping` on SIGTERM before the drain, wrapping Uvicorn's own handler (H1, §2.10); waiters re-check `stopping` on every poll; no deployment config change. Residual: running jobs longer than the stop timeout are still killed (as today); verified for Uvicorn 0.54.0 locally only, server version unknown (PR14, Q16) |
| **Generation key collision** (PID reuse after restart) making a stale configuration record look current | Key = master PID + master start time + boot ID, atomically initialised under the record lock (H2, §2.12); `/proc` unreadable on Linux fails closed; Windows dev best-effort |
| **Parkers shared profile** (P22): two concurrent Parkers jobs launch on one persistent profile, and each deletes the other's Singleton locks | Global Parkers limiter of 1 (H4, Stage 7, `PARKERS_MAX_GLOBAL`, valid only 1) |
| **LR BG duplicate paid order** (P23): two EPD polls for one title both see "no order" and both order | Atomic check-and-mark under the per-path lock (11g, separately approved, M7); lock never held across the HMLR call; `order()` check open (Q14); stuck `in_progress` recovery still deferred (D10) |
| **EIIR truncated clear** (P24): a truncated search returns `not_on_register` with no `error`; CAT's `eiir_findings` (local CAT `3049625e`) does not read `truncated`, so it reads as a clear | **Accepted, known limitation** (H3): contract preserved; `truncated` kept and logged; Stage 10 deploy waits for Q17; contract change deferred to D23 (needs a read-only check of the deployed CAT consumer and the user's approval). Not claimed safe |
| **Port 7887 bypasses nginx** (L10): Compose publishes Uvicorn directly, so nginx's 300 s timeout does not apply to callers on that port | Documented; no Compose change. CAT uses 3412 (PR16, Q15, answered by inspection), so CAT is under nginx's timeouts and nginx's access log; only other callers on 7887 bypass them |
| **Unexpected exceptions altered by the pools** | Pools re-raise unchanged; only `CapacityBusy` becomes the busy shape (M1); tests per route |
| **Torn state files** (IDU session, OTP state, LR BG results, IDU results) | Unique-temp atomic writes (11b); OTP state included (P18) |
| **Overwritten results** (two complete writes to one file; shutdown error replacing a completed IDU result) | Per-path striped locks for multi-writer destinations (11b); `/idu/start` guarded writer, first terminal write wins (Stage 8, §2.10) |
| **Active results deleted** (age-only cleanup, late polls) (P21) | Never delete non-terminal files; retention counted from the terminal write; same lock as the writer (§2.11, Stage 8) |
| **Workers with different settings** raising the effective cap | Atomically created, lock-protected configuration record; mismatch disables only that pool (§2.12) |
| **Invalid settings** | Validated at startup; ERROR + bounded default; never unlimited; no crash (§2.5, §2.12) |
| **Credentials in access logs** (P19) | Uvicorn access-log filter (Stage 1); nginx access log **not** covered: reported to the user, change needs approval (D20); root fix D6 |
| **Credentials in tracebacks / error responses** | Stage 1 step 8 inspection and sentinel tests |
| **Secrets in old images** | Reported to the user: rebuild, prune old images and build cache, rotate (Stage 1 step 9) |
| **Browser leaks on init failure** (P20) | 11f, one scraper per commit, fault-injection tests; PR6 orphan check |
| **Partial results read as complete** | Principle 11; PR9 definitions; response-compatibility matrix tests (Stages 6–10); LR auth failures as errors (Stage 9) |
| **Deadlines over-claimed** | §2.8 table: enforced only for EIIR after Stage 10; other routes documented as relying on existing scraper timeouts |
| **Disk growth** | 11e inventory and user-approved retention before any deletion; 11a per-run profile cleanup |
| **Starvation** (slots are not FIFO) | Documented; queue wait per scraper in logs (p95/p99 via Stage 4 script); fair scheduler deferred (D18) |
| **Condition waits reading pages too early** | Stage 13 readiness conditions, maximum waits and old/new result comparison on approved live runs |
| **Non-durable background jobs** | Stated limitation (§2.10); restart marks pending results "Service restarting" |
| **Screenshot naming collisions** under concurrency, causing wrong evidence attached to a case | Stage 2 random suffix on every evidence file; S3 keys inherit it |
| **Timeouts**: queue wait plus run exceeding CAT/frontend/nginx limits | Queue timeouts (60/10/30 s) sized under the caller timeouts; EIIR deadline from arrival; LR tension reported, not hidden |
| **Slot leaks** | Release in the Future done-callback (idempotent); OS releases flock/msvcrt locks on fd close or process death; no lock-file deletion needed |
| **Deadlock** | Fixed acquire order; scraper limiter acquired before the global slot; single deadline across all acquisitions; release of partial acquisitions on failure |
| **Cleanup** | Every browser closed in `finally` (verify per scraper: e.g. `eiir/scraper.py` 190-191, `idu/scraper.py` 998-1014, `listentotaxman.py` 1120-1133, `counciltax/scraper.py` 219, `landregistry/scraper.py` 648); child-maintenance profile removed (11a); constructor/init-failure cleanup (11f); debug artefacts inventoried, pruning only after approval (11c, 11e) |
| **Logging leaks** | Stage 1 removes secrets/usernames; Stage 4 logs no query strings or PII; never log credentials, cookies, tokens or personal data |
| **Credentials** | Only in `backend/.env`; excluded from image (Stage 1); `OTP_EMAIL_PASS` rotation is the user's action; query-param credentials stay until CAT change is approved (D6). nginx access logs may hold query strings: flag to the user, do not change nginx without approval |
| **Paid API safety** (IDU API, PropertyData, LR BG) | Pools never retry; existing client retry rules preserved; LR BG `in_progress` values and busy results never written by the pools (the only change to the `in_progress` check is 11g, separately approved); tests mock all paid calls; live calls only with approval |
| **OTP storms** (2026-11-13 incident) | Keep OTP send cooldown (90 s), login-failure cooldown (900 s) and login lock; IDU waits in the event loop, not in threads |
| **Behaviour drift for CAT** | Response-shape snapshot tests; HTTP 200 kept where it is 200 today and HTTP 500 kept where it is 500 today (M1); no route or param changes; CAT repo untouched; deployed CAT version not verified (local checkout only) |
| **Windows vs Linux lock semantics** | Both paths implemented and tested; Linux path verified before relying on it in production |
| **Unmeasured browser memory** | Container limits deferred until measured (Stage 14); global cap of 4 is the primary protection, but it bounds the number of browsers, not their size; estimates are provisional and the cap may need lowering (§3) |

---

## 9. Deferred improvements (not approved; do not implement without explicit approval)

| ID | Item | Why deferred |
|---|---|---|
| D1 | **Browser reuse**: one long-lived Chromium per worker, new context per job | Bigger change to every scraper's lifecycle; crash/leak handling needed; revisit after Stages 7–13 and measurement. **Now proposed as Stage 19 (§12.6), per executor thread; still needs approval (Q21)** |
| D2 | Redis/Celery or any external queue | Explicitly excluded unless approved |
| D3 | Separate containers/VMs for browser workers; horizontal scaling | Additional infrastructure; needs approval and measured data |
| D4 | More Uvicorn workers | Global cap makes this unnecessary; adds memory |
| D5 | HTTP 503 + `Retry-After` for busy | Changes CAT integration contract; needs CAT-side change and approval |
| D6 | Move LR/IDU credentials out of query params (`urls.py` 213-214, 305-306) | Changes CAT integration; approval needed |
| D7 | Resource blocking (abort images/fonts/media) | **Risk to evidence screenshots**; only third-party trackers could be blocked, and only after per-scraper review and measurement |
| D8 | Pin all dependencies in `backend/requirements.txt` (only `playwright==1.44.0` pinned today) | Requires a rebuild and verification against the server's current versions; do as its own approved change **Re-confirmed deferred by the user 2026-12-25 (Batch 5).** A tested set exists (§C.15.14, fresh resolution; Linux suite green with it in Batch 5) |
| D9 | Remove dead `backend/app/scrapers/base.py` (`ScraperEngine`, unused executor of 4) | Cleanup only; no runtime effect |
| D10 | LR BG: recover orders stuck in `in_progress` after a crash (`landregistry_bg/service.py` 381-408) | Risk of duplicate **paid** orders; needs a design decision with the user. Not changed by 11g: 11g only makes the existing check-and-mark atomic; a stuck `in_progress` still blocks re-ordering exactly as today |
| D11 | Frontend IDU polling (3 s, `frontend/src/App.jsx` 148-171) and timeout alignment | Cosmetic/load; frontend change |
| D12 | S3 client reuse (`backend/app/core/s3.py` builds a boto3 client per upload) | Small win; separate change. **Now in scope as 16c (§12.5)** |
| D13 | Server-side: neighbours' staging workloads, swap pressure, limits on other containers | Outside this repo; for the server owner |
| D14 | Process-manager stop settings: supervisord `stopwaitsecs`, Uvicorn `--timeout-graceful-shutdown`, compose `stop_grace_period`; Uvicorn `--limit-concurrency` as an outer connection cap | Deployment configuration changes; the in-app waiting-room caps, the stop-signal hook (H1: `stopping` set before Uvicorn's drain) and the lifespan grace cover the need without them. Residual: Uvicorn's drain itself has no timeout, so a job running longer than supervisord's 10 s stop timeout is still killed, as today |
| D15 | IDU isolated per-worker sessions (option C in §2.11) | Needs a second TraceSmart account; business/infrastructure decision |
| D16 | Narrowing Mouseprice's browser slot to its Playwright fallback only | Restructures the scraper; revisit after measurement |
| D17 | External watchdog that kills over-running browser jobs | Threads cannot be killed safely; would need a process-per-job design |
| D18 | Fair (FIFO-like) scheduling of slot waiters | Only if the Stage 4/5 queue-wait percentiles show starvation; separate approved change |
| D19 | Deduplication of identical `/idu/start` requests | Decided not to do (Q10): it would change today's behaviour |
| D20 | nginx access-log format without query strings | `nginx.conf` change; needs the user's approval (P19). **Approved and applied 2026-12-25 (§C.15.11), not deployed. The error log is not covered (S2, open)** |
| D21 | Passing a total deadline into scrapers other than EIIR (one scraper per change) | Changes each scraper's timing logic; needs per-scraper inspection, tests and approval (§2.8) |
| D22 | Automatic deletion/retention of artifacts beyond the agreed 11a and `/idu/start` result retention | Needs the 11e inventory and the user's approved retention periods (Q11) |
| D23 | **Decided 2026-12-30 (the user), replaces H3:** with a date of birth and no match, pages left unread now set `error`; `truncated` stays. A count mismatch with every page read is still no error. Original entry: EIIR verdict/error contract change for truncated searches (e.g. set `error` or a non-clear verdict when `truncated` is true) | Changes what CAT receives. Requires a read-only inspection of the **deployed** CAT EIIR consumer (only local CAT `3049625e` was read: `eiir_findings` ignores `truncated`), a proposal and the user's approval. CAT is not modified by this plan (H3, P24) |
| D24 | `uvicorn[standard]` (uvloop, httptools): old Stage 21 | Added 2026-12-24 (§C.8 R8). The gain is negligible for this workload. It adds dependencies and changes the event loop under which the H1 signal hook was verified. If ever done, it goes with D8 and re-runs the signal tests |
| D25 | Caching lookups that carry personal or personal-financial data (taxman, Nationwide HPI, Parkers, Mouseprice, Rightmove valuation) | Added 2026-12-24 (§C.8 R1). The inputs are case-specific financial data, hashes of low-entropy inputs can be reversed, and earlier evidence would be reused for a new case. Not proposed |

---

## 10. Quick reference: files

Existing files referenced (verified to exist):

- `docker-compose.yml`, `Dockerfile`, `.dockerignore`, `nginx.conf`, `supervisord.conf`, `API_DOCUMENTATION.md`
- `backend/main.py`, `backend/requirements.txt`, `backend/.env.example`
- `backend/app/urls.py`, `backend/app/scrapers/service.py`, `backend/app/scrapers/base.py`, `backend/app/core/s3.py`, `backend/app/core/router.py`
- `backend/scrapers/common/browser.py`
- `backend/scrapers/idu/{scraper.py, session.py, otp_guard.py, otp_email.py, session_keeper.py, models.py}`
- `backend/scrapers/idu_api/{service.py, provider.py, client.py, config.py}` (untracked at time of writing)
- `backend/scrapers/eiir/{scraper.py, models.py}`
- `backend/scrapers/landregistry/{scraper.py, models.py}`, `backend/scrapers/landregistry_bg/{service.py, config.py, client.py}`
- `backend/scrapers/propertydata/{client.py, lookup.py, evidence.py, models.py}`
- `backend/scrapers/listentotaxman.py`, `backend/scrapers/mouseprice_scraper.py`
- `backend/scrapers/{counciltax, child_maintenance, parkers, nationwide, lps, rightmove}/{scraper.py, models.py}` (rightmove untracked at time of writing)
- `frontend/src/App.jsx`
- Tests: `backend/tests/`, `backend/scrapers/{eiir, idu, idu_api, propertydata, rightmove, tests}/tests/`

Proposed NEW files (do not exist yet):

- `backend/app/core/concurrency.py` (Stage 5)
- *(created in Stage 1: `backend/app/core/redaction.py` and `backend/tests/test_stage1_secrets.py`; see the Stage 1 status block)*
- *(created in Stage 2: `backend/scrapers/common/naming.py` and `backend/tests/test_naming.py`; see the Stage 2 status block)*
- `backend/scrapers/common/atomic.py` or similar, for `atomic_write_json` (created in Stage 5; applied to other writers in Stages 8 and 11b)
- `backend/scrapers/common/locks.py` (Stage 5): the file-lock primitives (`flock` / `msvcrt.locking`), the striped per-path lock with the stable `zlib.crc32` stripe, used by `concurrency.py`, the atomic writers and LR BG (11b, 11g). Kept under `scrapers/common` so scraper modules never import from `app/`
- *(created in Stage 4: `backend/app/core/request_timing.py`, `backend/tools/job_stats.py`, `backend/tests/test_stage4_request_timing.py` and `backend/tests/test_job_stats.py`; see the Stage 4 status block)*
- *(created in Stage 5: `backend/app/core/concurrency.py`, `backend/scrapers/common/locks.py`, `backend/scrapers/common/atomic.py`, `backend/tests/test_concurrency.py`, `backend/tests/test_atomic_write.py`, `backend/tests/_concurrency_child.py`; see the Stage 5 status block. The runtime files below also include an empty `lock_probe.lock`)*
- `backend/tests/test_concurrency.py`, `backend/tests/test_atomic_write.py` (and other test files as stages need)
- `backend/tools/resource_sample.py` (Stage 15, §12.5): read-only cgroup sampler with a `launch-bench` subcommand. **Written in Phase 1 (2026-12-24), with the §C.8 R3/R11 corrections; tests in `backend/tests/test_resource_sample.py`.** Not yet run on a real cgroup or the server (Q30)
- `output/cache/<scraper>/` (runtime, Stage 18 only if approved): shared result cache files
- Runtime files in `SCRAPER_LOCK_DIR` (not source files): slot lock files (including the Parkers pool's), `pool_config.lock`, `pool_config.json` (holds the triple generation key, H2), 16 striped `file_lock_*.lock` (all never deleted; lock files stay empty, no byte is ever written to them)

Existing files whose role changed in this revision: `backend/main.py` (Uvicorn access-log filter in Stage 1; request timing middleware in Stage 4; lifespan in Stage 6), `backend/scrapers/idu/otp_guard.py` (atomic state write, 11b), `backend/scrapers/landregistry_bg/service.py` (temp-file naming and per-path lock, 11b; **plus** the separately approved atomic duplicate-order check-and-mark in `poll()`, 11g, M7), `backend/scrapers/propertydata/client.py` (temp-file naming, 11b), `backend/scrapers/parkers/scraper.py` (unchanged; serialised from outside by the Parkers limiter, Stage 7, H4), `backend/scrapers/eiir/scraper.py` (Stage 10: admission and budget only; truncated contract unchanged, H3), `backend/scrapers/listentotaxman.py` and `backend/scrapers/idu/scraper.py` (constructor cleanup, 11f), `supervisord.conf`, `nginx.conf` and `docker-compose.yml` (read-only inputs; not changed).

CAT (`case-assessment-tool`, separate repository) is read-only for this plan: `case-assessment-backend/case_assesment/assessments/core/aml/findings.py` (`eiir_findings`) was inspected for H3 and must not be modified.

---

## Appendix A: Chromium launch inventory (PR1)

Taken at writing with:

```
grep -rnE "\.launch\(|launch_persistent_context|sync_playwright|async_playwright|ThreadPoolExecutor|run_in_executor|threading\.Thread" --include=*.py backend/app backend/scrapers backend/main.py   (excluding tests)
```

**Re-run this before Stage 7** and reconcile every difference. Every launch reachable from a request must run inside exactly one global browser slot.

| Launch site | How it launches | Reached from | Slot plan |
|---|---|---|---|
| `scrapers/listentotaxman.py` 183-184 | `sync_playwright().start()` + `chromium.launch` **in `__init__`**; up to 3 attempts | `run_tax_scraper` (default executor) | Stage 7; construct inside the job |
| `scrapers/counciltax/scraper.py` 96-98 | `chromium.launch`, retries | `run_counciltax_scraper` | Stage 7 |
| `scrapers/parkers/scraper.py` 121-144 | `launch_persistent_context` at two sites (139, 144) | `run_parkers_scraper` | Stage 7, plus the global Parkers limiter of 1 (`PARKERS_SLOTS`, H4): both sites use the shared profile `chrome_profile/parkers/default` and `_cleanup_profile` deletes its Singleton locks before each launch |
| `scrapers/mouseprice_scraper.py` 229-233, 330-331, 438-439 | three separate `with sync_playwright()` + `chromium.launch` blocks (the first in `_fetch_direct_playwright`); plus plain-HTTP phases (the class uses `requests`) | `run_mouseprice_scraper` | Stage 7 (whole job) |
| `scrapers/lps/scraper.py` 107-108 | `chromium.launch` | `run_lps_scraper` | Stage 7 |
| `scrapers/child_maintenance/scraper.py` 234-242 | `launch_persistent_context` with per-run profile dir | `run_child_maintenance_scraper` | Stage 7 (+11a cleanup) |
| `scrapers/nationwide/scraper.py` 95-97 | `chromium.launch` in `_sync_scrape`, run on the scraper's **own executor** (24, 81, size 4) | `run_nationwide_scraper` via `async with … scrape()` | Stage 7: call `_sync_scrape` via `run_browser_job` |
| `scrapers/rightmove/scraper.py` 359-381, 397-398 | `_launch` (channel / chrome / default), one browser per proxy route, sequential; **own executor** (71, size 2) | `run_rightmove_scraper`, `run_rightmove_addresses` | Stage 7: call `scrape_sync` / `find_addresses_sync` via `run_browser_job` |
| `scrapers/propertydata/evidence.py` 110-135 | `chromium.launch` to render evidence HTML to PNG | `run_propertydata_valuation` | Stage 6 (browser job after the API job) |
| `scrapers/idu/scraper.py` 65-70 and 549-553 | launch **in `__init__`**, and a relaunch inside `search()` retries (old browser closed first) | `run_idu_scraper`, `/idu/start` | Stage 8 |
| `scrapers/landregistry/scraper.py` 199-240 | two `chromium.launch` sites (220, 240) inside one `with sync_playwright()` | `run_landregistry_scraper` (`method=portal`) | Stage 9 |
| `scrapers/eiir/scraper.py` 109-110 | `chromium.launch` | `run_eiir_scraper` | Stage 10 |
| `scrapers/idu/session_keeper.py` 59-60, 144-145 + thread at 417 | background keeper thread launching Chromium | **Disabled** (service.py 29-31); not reached | Not slotted. If it is ever re-enabled, it must take a global browser slot (and the IDU limiter) per run: stop and ask |
| `scrapers/rightmove/login.py` 44 | manual CLI sign-in (`python -m scrapers.rightmove.login`) | Not reached from any route | Not slotted (manual tool) |
| `app/scrapers/base.py` 172-173, 316-317, 410-411 + `_executor` at 17 | dead code, no importers | Not reached | Not slotted (D9) |
| `app/scrapers/service.py` 41 | import-time `threading.Thread` that would start the keeper; the start call is commented out | Import | No browser; unchanged |

**Verified at writing:** IDU closes the old browser before relaunching (`scrapers/idu/scraper.py` 539-553), and Rightmove tries proxy routes one after another, one browser per route (`_with_retries`, `scrapers/rightmove/scraper.py` ~346-357). **Not yet verified line by line:** that Parkers, Mouseprice, LR portal, taxman and council tax never keep two browsers alive at once. Verify this per scraper while implementing its stage; if any job holds two browsers at once, report it, because one slot would then under-count it.

---

## 11. Technical Review Changes

### 11.1 What was corrected

This revision applies a technical review of the original guide. All original requirements and stages are kept; the changes below tighten or correct them. Where the review asked for something that depends on the repository, the code was inspected first (findings cited inline) or the item was marked **[PREREQ]** (§0.4).

| # | Review point | Where changed | Summary |
|---|---|---|---|
| 1 | Bounded waiting capacity | §2.1 (7), §2.2, §2.5, §2.7, Stage 5, Stage 8 | Per-worker waiting-room caps for browser and API pools and a pending cap for `/idu/start`; beyond them, busy at once (P16) |
| 2 | IDU shared session across workers | §1.3 P14, §2.11, Stage 8, Stage 11b | Session storage inspected: one shared file, delete outside the lock, conflict-page displacement, non-atomic save. Options A/B/C laid out; A (one global IDU job) recommended; **decision left to the user** |
| 3 | Safe slot release for async scrapers on cancellation | §2.3, §2.7, §2.9, Stage 7 | `browser_slot()` around an async scraper was unsafe; Nationwide/Rightmove now go through their sync entry points in `run_browser_job` |
| 4 | API totals and provider limits | §2.4, §2.5, Stage 6, §5 | 4 per worker = 8 total stated explicitly; global provider pools for IDU API, PropertyData, LR BG (defaults later decided in Q8: documented limit, else 8) |
| 5 | Thread-local `requests.Session` | Stage 12, §2.4 | Thread-local sessions via the existing `session=` parameter; shutdown closes them; provider.py line references corrected |
| 6 | Queue timeout vs execution deadline | §2.1 (9), §2.8 | New section separating queue timeout, execution deadline and caller deadline |
| 7 | Cancelled requests must not free slots | §2.7, §2.9, Stage 5 tests | Done-callback is the only release path after submit; `except BaseException` before submit; no await between submit and callback |
| 8 | Unique temp names for atomic writes | Stage 11b | Unique temp names; existing LR BG (`.tmp` fixed) and PropertyData (pid-only) writers included; OTP state added (P18) |
| 9 | Executor shutdown and lifecycle | §2.10, Stage 6, §2.7 | FastAPI lifespan, `start()`/`shutdown()`, grace below supervisord's 10 s default, pending `/idu/start` results marked |
| 10 | `/idu/start`, `submit-otp`, `active_idu_sessions`, polling across workers | §2.11, Stage 8, §1.3 P15 | Inspected: `active_idu_sessions` unused for routing, `submit-otp` deprecated, polling works from either worker; found and fixed the "processing written late" race |
| 11 | Complete Chromium launch inventory | Appendix A, §2.3, Stage 7 | 16 entries including internal executors, constructors that launch, disabled keeper, CLI and dead code |
| 12 | Provisional resource estimates | §3, §8 | 3.5 GB is not a ceiling; 4 jobs not claimed always safe; cap may be lowered |
| 13 | Stage 7 acceptance | Stage 7, §7 | Checks only the nine functions migrated in Stage 7; remaining hits must be exactly IDU sync, LR portal, EIIR |
| 14 | Missing tests | Stage 5, 6, 7, 8, 11, 12; §6 | Waiting room, cancellation races, shutdown, session isolation, provider caps across processes, concurrent atomic writers |
| 15 | File-lock requirements | §2.3, Stage 5 | `flock` only (never `lockf`), Windows `lseek`, non-inheritable fds, fail-closed lock dir, crash tests with Windows release delay |

Also: `asyncio.Semaphore` replaced by `LocalSlotPool` (thread-safe release, no `wait_for` permit race; §2.7); `IDU_QUEUE_TIMEOUT` added; IDU sync busy shape uses its existing error dict keys (§2.6); prerequisites table added (§0.4); deferred items D14–D17 added.

### 11.2 Important technical decisions in this revision

- Per-worker limiters are lock-protected counters polled like file slots, not asyncio semaphores.
- The executor Future's done-callback is the sole release path once work is submitted.
- Async scrapers with their own executors are driven through their sync methods; their executors stay in the code but are bypassed by the routes.
- Paid providers get global (cross-process) concurrency pools in addition to the per-worker API cap.
- `/idu/start` writes `processing` before replying, and reports every admission failure through the normal poll, so its response shape is unchanged.
- Lifecycle handling lives in the FastAPI lifespan with an 8 s default grace, below the current 10 s stop timeouts; changing those timeouts is deferred (D14).
- Until the user decides otherwise, the guide assumes one IDU browser job container-wide (option A).

### 11.3 Open questions requiring the user's approval

*The current list of open decisions, grouped by the phase they block and including the new Q23–Q29, is §C.9. This table keeps the history of Q1–Q22.*

| ID | Question | Blocks |
|---|---|---|
| Q1 | IDU browser concurrency: option A (one container-wide; recommended; halves IDU browser throughput) or option B (one per worker sharing the session; needs a supervised live test)? | Stage 8 (and whether 11b's IDU hardening must come before it) |
| Q2 | Are there **documented** concurrency limits for IDU API, PropertyData or LR Business Gateway? (The default policy is decided in Q8: documented limit if any, else 8.) | Stage 6 |
| Q3 | Does CAT call `/scrapers/idu/start` and `/idu/result/{id}`, or only the frontend? | Stage 8 |
| Q4 | Is `IDU_QUEUE_TIMEOUT` 60 s acceptable given CAT's IDU timeout (unknown to this repo)? | Stage 8 |
| Q5 | Waiting-room defaults (browser 8, API 16, `/idu/start` 4 per worker) | **Decided 2026-12-24: keep 8 / 16 / 4** (Stage 5 status block). Sub-question still open: is the `/idu/start` limit of 4 "waiting" only, as the decision was worded, or "waiting + running", as §2.5 defines it? Needed before Stage 8 |
| Q6 | May the Stage 5 Linux lock tests run in a local Linux container/WSL (preferred) or, with approval, in the production container? | **Answered 2026-12-24: WSL2 on the laptop.** *(Done 2026-12-25: Ubuntu 24.04 in WSL2, batch V, §C.15.10.)* Previously still blocked: WSL2 2.6.3 is installed but has **no Linux distribution**, so nothing was run. Installing a distribution (e.g. `wsl --install Ubuntu-24.04`) needs the user's approval. Stage 6 deploy (M4) |
| Q7 | Should the IDU session-file hardening (delete under lock, torn-read retry) be done even under option A? (Recommended: yes, in 11b) | Stage 11b |
| Q12 | Retention period for each artifact type, after the 11e inventory is presented | Any deletion beyond 11a and the `/idu/start` result retention (D22). Inventory and proposals: §C.14 |
| Q13 | Approve or decline the nginx access-log format change (D20) | Closing the nginx part of P19 |
| Q14 | LR BG `order()` writes `in_progress` without checking it (P23). Should 11g also give `order()` a duplicate check (if a record for the same `message_id` is in progress or final, return it instead of ordering), using the same lock, or keep `order()` as is? This changes `order()`'s behaviour for repeated ids; answer after a read-only look at how the frontend/CAT call `order()` (PR17) | Scope of 11g's `order()` part (the `poll()` part is approved) |
| Q15 | Which port does CAT call in production: 3412 (nginx, 300 s timeouts) or 7887 (Uvicorn directly, no nginx timeout)? (PR16; read-only check of CAT's deployed configuration) **Answered by read-only inspection, 2026-12-23: 3412 through nginx** (evidence in PR16). Only the deployed CAT `.env` was not seen; the user may confirm it | Accuracy of §2.5's timeout-budget notes; no change is planned either way |
| Q16 | Which Uvicorn version runs on the server? The H1 hook was verified against 0.54.0 locally; `requirements.txt` does not pin it (PR14) | Stage 6 deploy (the hook's guard skips with a WARNING on an unrecognised handler, so it fails safe, but the benefit is lost) |
| Q17 | Stage 10 measures EIIR's 45 s page budget from arrival, so a request that waited in the queue gets fewer pages and more truncated `not_on_register` results, which CAT reads as clear (H3). Deploy Stage 10 as designed, or keep the budget measured from thread start until D23 is decided? | Stage 10 deploy |
| Q18 | RAM budget for §12: how much RAM may the scraper container add for the Part B items (§12.4 table), given §3's swap-full measurement? Set after Stage 15 | Stages 17–20 |
| Q19 | (a) Remove the per-request `load_dotenv()` calls? This ends picking up newly added `.env` keys without a restart. (b) Should per-run debug files (`debug/*_last.html`, debug-only screenshots) default to on (today) or off? | 16d (`load_dotenv` part), 16e, 16g |
| Q20 | Result cache, per scraper: cache or not, and the TTL. May a cached answer carry an earlier request's `scraped_at` and evidence screenshot to CAT? | Stage 18 |
| Q21 | Approve warm browsers (D1, now Stage 19), and how many per worker? | Stage 19 |
| Q22 | RAM-backed scratch: tmpfs `/tmp` (option A) or `/dev/shm` (option B), and its size | Stage 20 |

**Decided by the user (2026-12-23):**

| ID | Question | Decision | Applied in |
|---|---|---|---|
| Q8 | Provider concurrency limits | Keep a separate pool per provider. Use the provider's documented limit where available; otherwise default to **8**, matching today's total API concurrency across two workers. All values configurable. | §2.4, §2.5, Stage 6, §5 rule 7 |
| Q9 | Invalid settings | Log a clear configuration error and use a safe, bounded default; never crash the whole application; never fall back to unlimited. If workers disagree on a pool's settings, refuse work for **that pool only**; independent pools keep running. | §2.1 (12), §2.5, §2.12, Stage 5, §5 rule 15 |
| Q10 | Duplicate `/idu/start` requests | No deduplication. Document that duplicates are allowed and keep today's behaviour. | §2.11, Stage 8, D19 |
| Q11 | Artifact retention | Add Stage 11e as an inventory and approval stage: every artifact, its storage location, and whether CAT or the frontend may depend on its URL. No automatic deletion and no retention periods without the user's approval. | Stage 11c, 11e, §5 rule 16, D22, Q12 |
| H1 | Shutdown drain order | Set `stopping = True` immediately on SIGTERM, before Uvicorn drains requests, by wrapping (not replacing) Uvicorn's own signal handler; preserve Uvicorn's signal handling. | §1.3 P25, §2.1 (10), §2.10, §2.7, Stage 5, Stage 6, §5 rule 12, §6, §8, D14 |
| H2 | Generation key | Master PID + master process start time + Linux boot ID, never the PID alone; atomic initialisation of the configuration record. | §2.12, Stage 5, §5 rule 15, §6, §8 |
| H3 | EIIR truncated results | Preserve the current EIIR contract for now; keep and expose `truncated`; do not modify CAT. Documented that a truncated `not_on_register` is currently read as a clear by CAT (local `3049625e` inspected; deployed version not verified). No safety claim. | §1.3 P24, §2.1 (11), §2.6, §2.8, Stage 10, §5 rule 14, §8, D23, Q17 |
| H4 | Parkers | Global Parkers slot limit of 1 (shared browser profile). | §1.3 P22, §2.2, §2.3, §2.5, §2.7, §2.12, Stage 5, Stage 7, §5 rule 3, §6, §8, Appendix A |
| M1 | Unexpected exceptions and busy | Preserve today's HTTP 500 for unexpected scraper exceptions; preserve the agreed busy response contract; only `CapacityBusy` is converted. | §1.2, §2.1 (6), §2.2, §2.6, §2.7, Stages 5–8, §5 rule 6, §6, §8 |
| M7 | LR BG duplicate orders | Make the duplicate-order check-and-mark atomic under the same per-path lock. **A separately approved code change to the LR BG ordering workflow**, not a documentation clarification. | §1.3 P23, §2.4, Stage 11 (11g), §5 rule 17, §6, §7, §8, D10, §10, Q14 |

### 11.4 Second review (ChatGPT): mapping of all 20 points

The second review was checked against the repository before applying it. Status: **Covered** = already in the guide before this review (any small addition noted); **Added** = new requirement added in this revision; **Decided** = resolved by a user decision (Q8–Q11).

| # | Review point | Status | Where |
|---|---|---|---|
| 1 | Cancellation can release a browser slot too early | Covered; added: `executor.submit()` failure releases slots | §2.7 (submit failure), §2.9, Stage 5 tests |
| 2 | API session reuse race conditions | Covered (thread-local sessions; the review read the pre-revision text) | Stage 12, §2.4 |
| 3 | Per-worker API limits are not global | Covered (8 total documented, provider pools); **Decided** defaults | §2.4, §2.5, Q8 |
| 4 | Inconsistent configuration between workers | Added; **Decided** behaviour | §2.12 (atomic, lock-protected record; per-pool refusal), Stage 5, Q9 |
| 5 | File-lock edge cases | Covered; added: lock files created at startup, per-pool fail-closed | §2.3, §2.12, Stage 5 |
| 6 | Queue timeout vs total request timeout | Added: arrival recorded everywhere; enforced total deadline only where implemented (EIIR), others explicitly documented as relying on scraper timeouts | §2.1 (9), §2.8 table, Stage 10, D21 |
| 7 | LR portal account displacement | Covered (slot released only when the job ends); added: auth failure/displacement must be an error, never a property result | Stage 9 |
| 8 | IDU background task lifecycle | Added: task-set removal and exception logging, completion written by the job, non-durable jobs stated, late-poll handling; **Decided**: no deduplication | §2.10, §2.11, Stage 8, Q10 |
| 9 | Global slot starvation and fairness | Covered (best effort, documented); added: per-scraper queue-wait percentiles, fair scheduler deferred | §2.3, Stage 4, D18 |
| 10 | Browser cleanup failures | Added; two constructor leaks confirmed in code (P20) | Stage 11f, PR10, §6 |
| 11 | Atomic writes can still overwrite each other | Added: per-path striped locks for multi-writer destinations; first terminal write wins for `/idu/start` results | Stage 8, Stage 11b, §2.10 |
| 12 | Screenshot uniqueness does not solve storage growth | Added; **Decided**: inventory and approval first, no deletion | Stage 11c, 11e, PR11, Q11, Q12 |
| 13 | Secrets in other logging layers | Added; Uvicorn access-log leak confirmed in code (P19); nginx not covered by the filter and needs approval | Stage 1 steps 6–9, D20, Q13 |
| 14 | PropertyData API vs screenshot lifecycles | Covered by existing code (`render_evidence` is non-fatal); added: busy evidence slot handled the same way | §2.6, Stage 6 |
| 15 | Browser jobs with internal retries | Covered (one slot per job); added: retries and their delays count against the deadline where one exists, no new retries | §2.8, Stage 7 |
| 16 | Executor shutdown and restarts | Covered; added: grace wait before marking results, guarded shutdown writes | §2.10 |
| 17 | HTTP response compatibility | Added: response-compatibility matrix per route; complete-result definitions (PR9) | §2.1 (11), §2.6, Stages 6–9, §6 |
| 18 | Configuration validation | Added; **Decided** behaviour | §2.5, §2.12, Stage 5, Q9 |
| 19 | Monitoring and percentiles | Added: outcome counts, `total_ms`, periodic stats line, offline percentile script; no new service | Stage 4, §2.5 (`SCRAPER_STATS_LOG_SECONDS`) |
| 20 | Fixed-wait replacement can change behaviour | Added: readiness conditions, maximum waits, old/new result comparison | Stage 13 |

Corrections made while applying this review (to keep the document consistent):

- The shutdown order was set to *wait for running jobs first, then mark the remaining `/idu/start` results*, so jobs finishing in the grace period keep their real result.
- Per-file locks use a fixed set of striped lock files, because lock files are never deleted (§2.3).
- `atomic_write_json` is created in Stage 5 (its first user is the configuration record) and the guarded `/idu/start` writer in Stage 8; Stage 11b applies the helper to the remaining writers. The stage order is unchanged.
- Stage 11c no longer proposes a 7-day pruning period; any deletion waits for Q12.
- The provider-pool defaults of 2 were replaced by the Q8 policy (documented limit, else 8).

### 11.5 Third review (final consistency review): mapping of H1–H4, M1–M8, L1–L10

The third review checked the guide against the repository (and, read-only, the local CAT checkout and the installed Uvicorn 0.54.0 sources). No source, configuration or deployment file was changed; only this guide. Status: **Decided** = the user approved the stated decision (§11.3); **Corrected** = the guide was wrong or incomplete and is fixed; **Clarified** = no design change, wording made precise; **Added** = new requirement or test.

| # | Finding | Status | Changes architecture? | Where |
|---|---|---|---|---|
| H1 | Uvicorn drains requests (no timeout) before the lifespan shutdown, so `stopping` was set too late | **Decided**: stop-signal hook wraps Uvicorn's handler and sets `stopping` first | Yes (small): new hook in `concurrency.py`; no deployment config change | §0.4 PR6/PR14, §1.3 P25, §2.1 (10), §2.5, §2.7, §2.10, Stages 5–6, §5 rule 12, §6, §7, §8, D14, Q16 |
| H2 | PID-only generation key collides after a container restart (persistent volume, reused PIDs) | **Decided**: master PID + start time + boot ID; atomic initialisation | Yes (small): key definition | §0.4 PR13, §2.12, Stage 5, §5 rule 15, §6, §8, §10 |
| H3 | Truncated EIIR `not_on_register` has no `error`; local CAT reads it as clear | **Decided**: contract preserved, `truncated` kept and logged, limitation documented, CAT untouched | No (documented limitation; contract change deferred) | §0.4 PR15, §1.3 P24, §2.1 (11), §2.6, Stage 10, §5 rule 14, §7, §8, D23, Q17 |
| H4 | Parkers jobs share one persistent profile and delete each other's Singleton locks | **Decided**: global Parkers limiter of 1 | Yes (small): one extra file slot pool | §1.3 P22, §2.2, §2.3, §2.5, §2.7, §2.12, Stages 5 and 7, §5 rule 3, §6, §8, §10, Appendix A |
| M1 | Pools could have turned unexpected exceptions into a different response | **Decided**: exceptions re-raised unchanged (HTTP 500 kept); only `CapacityBusy` converted; per-route busy table | No | §1.2, §2.1 (6), §2.2, §2.6, §2.7, Stages 5–8, §5 rule 6, §6, §7, §8 |
| M2 | A TestClient test cannot prove the access-log filter | Corrected: unit record test + `--workers 2` subprocess test | No | §0.4 PR12, Stage 1, §6, §7 |
| M3 | LR portal traceback and `/idu/start` message also leak; sentinel-only redaction is fragile | Added: both paths in scope; unconditional redaction helper | No | Stage 1 step 8, §6, §7 |
| M4 | Linux gate was placed at Stage 7, but Stage 6 already runs file locks in production | Corrected: gate before Stage 6 is deployed | No | Stage 5 acceptance, Stage 6 prerequisites, §7 |
| M5 | PropertyData evidence could wait the full browser queue timeout after the API call | Added: `PROPERTYDATA_EVIDENCE_QUEUE_TIMEOUT` (10 s) | No | §2.5, §2.6, Stage 6 |
| M6 | 24 h orphan rule would leave the frontend polling a dead job for a day | Corrected: owner liveness (`_owner` record), age fallback `IDU_RESULT_ORPHAN_SECONDS` | No | §2.5, §2.10, §2.11, Stage 8, §6, §7 |
| M7 | LR BG `poll()` checks then marks `in_progress` non-atomically; duplicate paid orders possible | **Decided**: atomic check-and-mark under the per-path lock, **separately approved workflow change** | Yes (LR BG ordering code, 11g) | §0.4 PR17, §1.3 P23, §2.4, Stage 11g, §5 rule 17, §6, §7, §8, D10, §10, Q14 |
| M8 | EIIR's "deadline" only caps pagination, not the first search or detail enrichment | Corrected: §2.8 says "partly enforced"; Stage 10 scope stated | No | §2.8, Stage 10, §7 |
| L1 | `start()` must poll file locks with `asyncio.sleep`, so it must be `async` | Corrected: `async def start()`, `await` in the lifespan | No | §2.7, §2.10, §2.12, Stages 5–6 |
| L2 | Writing a byte to make a Windows lock file non-empty fails when another worker holds byte 0 (mandatory locks), so the pool would fail closed; locking past end of file is allowed | Corrected: lock files created empty, never written | No | §2.3, Stage 5, §10 |
| L3 | Built-in `hash()` is salted per process, so stripes would differ between workers | Corrected: `zlib.crc32` of the absolute path, `% 16` | No | Stage 5, Stage 8, §5 rule 13 |
| L4 | A late terminal write could recreate a result file already deleted by retention | Added: no resurrection | No | §2.11, Stage 8, §5 rule 13, §6 |
| L5 | Result cleanup ran file I/O and locks on the event loop | Added: dedicated executor, at most once per 60 s | No | §2.11, Stage 8, §6 |
| L6 | IDU sync error branches always include `traceback` | Corrected: busy result has `"traceback": ""` | No | §2.6, Stage 8 |
| L7 | Stats task lifecycle and running counters were under-specified | Clarified: started/stopped by `concurrency`, counters lock-protected | No | §2.5, §2.10, Stage 4, Stage 5 |
| L8 | The Stage 1 grep only found `print` | Added: `logger`/`logging` grep | No | Stage 1 step 3 |
| L9 | Browser executor reuses threads; a Playwright instance leaked by a failed job could break the next job on that thread | Added: failing job then succeeding job on one executor thread | No | Stage 11f, §7 |
| L10 | Compose also publishes 7887, bypassing nginx | Clarified: timeout notes apply to 3412 only; which port CAT uses is open | No | §0.4 PR16, §1.1, §2.5, §8, Q15 |

Also: §0.2 records the local library versions (server versions unknown); §0.5 records the Stage 0 baseline; Stage 11 now has seven sub-stages (11a–11g).

### 11.6 Stage 1 Linux verification (pending; deferred by the user 2026-12-23): commands for the user

**Why pending (checked 2026-12-23):** the development laptop has no Linux environment (WSL has no distribution installed; no Docker CLI). The user approved this throwaway-container run, but Claude's SSH attempt was refused: `abdul@192.168.80.52` does not accept the laptop's key (`Permission denied (publickey,password)`), and Claude cannot type a password. Nothing reached the server. The user runs the steps below (from Claude Code, prefix a command with `!` to run it in this session). Docker on the server needs `sudo`.

**What the run proves:** the 21 Stage 1 tests on Linux, including a real `uvicorn main:app --workers 2` whose access log must show path-only lines for 8 requests carrying sentinel credentials. The tests use sentinel values only, disable `load_dotenv`, bind 127.0.0.1, start no browser and make no external call, so they need no credentials, no paid API, no IDU login/OTP and no network.

**Recommended: a throwaway container from the existing production image** (exact server Python and libraries; does not touch the running container, its volumes or its `env_file`):

1. On the laptop (Git Bash), package only the source the tests need (no `.env`, no data folders, no certificates), and copy it to the server. *(Already built on 2026-12-23 at `C:/Users/abdul.wasay/AppData/Local/Temp/claude/s/945796746267/scratchpad/stage1-check.tgz`: 102 files, 272 KB, SHA-256 starting `eba1da05d5b8d8c9`. Every file was checked to be Python source or an API spec, and the Postman collection's credential fields are empty or placeholders. Rebuild it if the scratchpad has been cleared or the code changed.)*

   ```bash
   cd ~/Desktop/tax-scraper/backend
   tar --exclude='__pycache__' -czf ../stage1-check.tgz app scrapers main.py tests/test_stage1_secrets.py
   scp ../stage1-check.tgz abdul@192.168.80.52:/tmp/
   ```

2. On the server (`ssh abdul@192.168.80.52`):

   ```bash
   mkdir -p /tmp/stage1-check && tar -xzf /tmp/stage1-check.tgz -C /tmp/stage1-check
   sudo docker run --rm --init --network none \
     -v /tmp/stage1-check:/stage1:ro \
     --entrypoint bash scraper-tool-production -c \
     'cp -r /stage1 /tmp/work && cd /tmp/work && PYTHONDONTWRITEBYTECODE=1 python -m unittest -v tests.test_stage1_secrets; python -c "import sys, uvicorn; print(\"python\", sys.version.split()[0], \"uvicorn\", uvicorn.__version__)"'
   rm -rf /tmp/stage1-check /tmp/stage1-check.tgz
   ```

   - `--rm` deletes the throwaway container afterwards. `--network none` leaves only loopback. `--init` reaps the Uvicorn worker processes. Plain `unittest` is used because pytest is not in `requirements.txt`.
   - The run uses the code copied into `/tmp/work`, not the image's deployed code in `/app`. `load_dotenv` searches from `/tmp/work` upwards, so even an old image that still holds `/app/.env` supplies no credentials.
   - **Expected:** `Ran 21 tests` and `OK`, then a line with the Python and Uvicorn versions. That version line also answers PR14/Q16 for the image the server runs.
   - If anything fails, send the failing test names and assertion lines. The output contains only sentinel values.

**Alternative, on the laptop:** install a WSL distribution (`wsl --install -d Ubuntu`; needs admin rights and a restart). Inside it, create a Python 3.12 virtual environment, `pip install -r backend/requirements.txt` (no Playwright browsers needed), then run `python -m unittest -v tests.test_stage1_secrets` from `backend/`. pip may hit the laptop's TLS-interception certificate errors.

**When it passes:** record the result in the Stage 1 status block and PR12, and Stage 1's Linux item is closed. Q6 (where the Stage 5 Linux lock tests run) remains open separately.

---

## 12. Resource management and code optimisation (RAM for CPU)

*Consolidated 2026-12-24.* These stages are now placed as follows (§C.4):
- Stage 15 → Phase 1 (tool, launch benchmark, host picture) and Phase 7 ("after" figures);
- 16a, 16c, 16d, 16g and 16e → Phase 5;
- 16b, 16f and 17–20 → Phase 6, each behind a measured go/no-go;
- Stage 21 → deferred (D24).

§C.8 corrects Stages 15, 16a/16b, 16e, 18 and 19 and the RAM figures in §12.4. Where they differ, §C.8 wins.

Added 2026-12-24 at the user's request. **Plan only: nothing in this section is implemented.** It extends the guide with Stages 15–21; it does not change Stages 0–14. The binding rules of §0.1 and the standing project rules apply here unchanged: one stage at a time, tests after every stage, no live paid calls, no deployment by Claude, no change to response shapes, and approval before any configuration or behaviour change.

### 12.1 Direction (the user's words, 2026-12-24)

> The bot takes resources. CPU is very much needed; RAM is very vacant. Make RAM take the fall and keep CPU at its best. Also clean the code so it uses less overall. Direction: resource management and code optimisation.

This gives two levers, used in this order:

1. **Do less work** (Part A, §12.5). Clean-code changes that remove repeated or useless work. They lower CPU **and** RAM and involve no trade-off. They come first, because every later measurement is cleaner without them.
2. **Remember instead of redo** (Part B, §12.6). Keep in memory the things that are expensive to build (a running browser, a client, a finished result), so the CPU does not rebuild them on every request. Each one costs RAM by design, and each has a hard cap.

Stages 1–14 control **how many** jobs run at once. This section controls **how much each job costs**. The two add up: a cheaper job uses less CPU while it holds its browser slot, and holds the slot for less time. **Nothing in this section raises the global browser cap** (`SCRAPER_BROWSER_MAX_GLOBAL`, 4). Raising it stays a separate, measured decision (§3).

### 12.2 Check the premise first: is RAM really the spare resource?

The direction assumes RAM is spare and CPU is tight. The last measurement (§3, 2026-12-23) showed the opposite at that moment, on the host:

- CPU: 4 vCPU, load average ~2.0, **69–81 % idle**.
- Memory: 32 GB RAM, 4 GB swap **fully used**; the 77 neighbouring containers' memory peaks add up to ~39.8 GB, more than the RAM.
- The scraper container: ~848 MiB idle, ~4.5 GiB peak (page cache included).

Both pictures can be true at different times: CPU is the bottleneck while several Chromiums navigate at once, and RAM is free when the staging neighbours are quiet. We do not yet know which pattern holds. So:

- **Stage 15 measures it again** before any Part B change and records the figures as *Measured*, with the date.
- Every Part B item counts against one **RAM budget** for the whole container (Q18). The user decides the budget from the Stage 15 figures. Until then, the small defaults in §12.4 apply.
- Part A items need no budget: they reduce both CPU and RAM.

### 12.3 Where the CPU goes today (from code inspection, 2026-12-24)

Ranked by expected cost per request. The ranking is **an estimate, not a measurement**; Stage 15 replaces it with figures.

| # | Cost | Where | Notes |
|---|---|---|---|
| C1 | **A new Chromium for every request.** Each request starts the browser process tree (browser, GPU/utility, network service, renderers), plus a new Playwright driver (Node.js) where the scraper calls `sync_playwright()` per job | Every launch site in Appendix A | Paid on every request, then thrown away. The largest repeated cost that RAM can absorb (Stage 19) |
| C2 | Rendering and JavaScript of the target sites while the job navigates; `networkidle` waits (24 uses) keep pages busy until the network goes quiet | All browser scrapers | Mostly the site's own cost. Reduced only by shorter jobs (Stage 13) or by not running the job at all (Stage 18) |
| C3 | Full-page PNG screenshots: 46 `screenshot(` calls, 16 with `full_page=True`, at the 1920 px window from `get_browser_args()` | All scrapers with evidence | Encoding a long PNG costs a lot of CPU. The evidence format is **not** changed (it is evidence); only duplicate or debug-only screenshots are candidates (16g) |
| C4 | Pure-Python HTML parsing: `BeautifulSoup(html, "html.parser")` in EIIR, council tax, Parkers, Mouseprice, child maintenance and LPS, although `lxml` is already installed and used by taxman and IDU. EIIR parses **the same page up to four times** (`is_results_page`, `parse_results`, `parse_total_records` and `parse_next_page_url` in `scrapers/eiir/parser.py` each build their own soup). `page.content()` (which serialises the whole DOM) is called 7 times in Mouseprice and 3 in EIIR | Parsers and scrapers | 16a, 16b |
| C5 | Building clients and loading data on every request: a new boto3 S3 client per upload (`app/core/s3.py` `_build_s3_client`, called by `_upload_screenshot_sync`; boto3 loads and parses its service model each time); a new `requests.Session` per IDU API and PropertyData call (Stage 12); `fake_useragent.UserAgent()` built per job (LR portal `scrapers/landregistry/scraper.py` 176, Mouseprice 102; it loads its data file each time); proxy files re-read per job (Parkers 46-53, Mouseprice 109-117, Rightmove 103); `load_dotenv()` re-run in five service functions (service.py 66, 134, 188, 216, 380) and seven scraper constructors, although `main.py` and service.py already load `.env` at import | service.py, scrapers | 16c, 16d |
| C6 | Debug output on the request path: 64 `print(..., flush=True)` calls in the LR portal scraper; `debug/counciltax_last.html` and `debug/eiir_last.html` written on every run | `scrapers/landregistry/scraper.py`; council tax `scraper.py` 188, 212; EIIR `scraper.py` 138 | 16e |
| C7 | Python's garbage collector re-scanning the long-lived objects each worker loads at import (FastAPI, Playwright, boto3, bs4) | Each Uvicorn worker | Small; Stage 17 |
| C8 | Event loop and HTTP parsing in pure Python: `requirements.txt` lists plain `uvicorn`, and the local venv has no `uvloop`/`httptools` (server unknown) | Uvicorn | Small for this workload (few requests, heavy jobs); Stage 21 |

**Also found (a correctness point in the browser flags, not a cost):** `scrapers/common/browser.py` passes `--disable-features` **twice** (`IsolateOrigins,site-per-process,VizDisplayCompositor`, then `site-per-process,TranslateUI`). Chromium keeps a single value for a repeated switch, so the first list is very likely ignored today. Playwright also passes its own `--disable-features` list before the user's arguments, so the scraper's last switch may replace that list as well. **Not verified:** 16f checks the effective command line before anything is changed.

### 12.4 Rules for this section (binding)

1. **Measure before and after.** Every stage here records CPU-seconds per job and peak memory per job, before and after, for the scrapers it touches, using the Stage 15 method. A change that does not reduce CPU is reverted. A Part A change must also not raise RAM. Nothing is kept on the grounds that it "should help".
2. **Every RAM trade is bounded.** Each Part B item has an env var for its size (entries, MB, browsers, seconds), a documented maximum and an off switch. Values are validated as in §2.5: a bad value logs an ERROR and uses the safe default. **`0` means "off", never "unlimited".** No cache, pool or buffer is unbounded anywhere.
3. **Count RAM per worker, times two.** Anything held in a Uvicorn worker's memory exists twice (2 workers). The budget table below shows both figures.
4. **Nothing changes for callers.** Routes, keys, types, HTTP status codes, the evidence format and the `error` contract all stay the same (§2.1, §2.6). An optimisation that changes an extracted value is a bug.
5. **Never cache or keep:** error, busy or partial results (PR9); EIIR's truncated results; anything about a person (IDU, EIIR, child maintenance, LR register data); paid-API answers beyond the existing PropertyData disk cache; credentials, cookies or sessions beyond what is kept today. A cache key that could identify a person is never logged; log a short hash instead.
6. **Recycle what you keep.** Anything long-lived (a browser, a client) has a maximum age or use count. After that it is closed and rebuilt, so a slow leak cannot grow without bound.
7. **One change per stage or sub-stage**, with the standard report (changed files, tests, risks, anything not completed). Stages that change deployment configuration (20, 21) stop and ask first, like Stage 14. *Revised 2026-12-24: the items are grouped into Phases 5 and 6 (§C.7). Each item keeps its own checkpoint and its own before/after measurement, so this rule still holds per item. Only the session grouping changed.*

**RAM budget (Q18).** The defaults are deliberately small. Every figure is an **estimate** until Stage 15:

| Item | Per worker | Container (2 workers) | Default | Stage |
|---|---|---|---|---|
| Reused S3 client, UA data, proxy lists, config read once | a few MB | < 50 MB | always on | 16c, 16d |
| GC tuning | +5–15 % of the worker's Python heap | ~+50–150 MB | off (`SCRAPER_GC_TUNING=0`) | 17 |
| Result cache, in-memory part | ≤ `SCRAPER_RESULT_CACHE_MAX_MB` (64) | ≤ 128 MB, plus page cache for the disk part | off per scraper until Q20 | 18 |
| Warm browsers | `SCRAPER_WARM_BROWSERS_PER_WORKER` (2) × an idle Chromium (~150–300 MB) | ~0.6–1.2 GB | off until Q21 | 19 |
| RAM-backed `/tmp` (tmpfs) | – | ≤ its size (proposed 1 GB), only while in use | compose change, Q22 | 20 |
| **Total at the defaults** | | **≈ 1–2.5 GB on top of today's 0.85 GB idle / 4.5 GiB peak** | | |

**Correction (2026-12-24, §C.8 R3):** every figure in this table is unmeasured and must not be used for Q18, limits or capacity decisions. Q18 is set from the Phase 1, 2 and 7 measurements. Item rows changed by §C.8: the result cache is narrowed (R1), warm browsers are corrected (R2), and uvloop is deferred (D24).

**Interaction with Stage 14:** the proposed `mem_limit: 4g` was sized for today's design. If Stage 19 or Stage 20 is adopted, that limit must be recalculated from Stage 15 measurements taken **with** warm browsers and tmpfs. Otherwise the container would be OOM-killed under load. Stage 14 must not be deployed with a limit that ignores §12.

### 12.5 Part A: clean code that lowers CPU and RAM (no trade-off)

#### Stage 15: Resource measurement (no change to the app)

**Why:** PR8 (per-job CPU and memory were never measured) and §12.2 (the premise). Every later stage in §12 needs a before and after figure.

**What:**

1. **Sampler.** A small read-only script, proposed `backend/tools/resource_sample.py`, run by the user (Claude does not run commands on the server). On Linux it reads the container's cgroup v2 counters every 0.5 s: `/sys/fs/cgroup/cpu.stat` (`usage_usec`), `memory.current`, `memory.peak` (if the kernel provides it) and the `anon` line of `memory.stat`. It prints one line per sample: time, CPU ms since start, memory MB, anon MB. The cgroup counts every process in the container, including Chromium grandchildren that `resource.getrusage` would miss. `anon` is the real process memory; `memory.current` and `memory.peak` include page cache, as noted in §3, so both are recorded and never confused. No scraper code, no network, no PII.
2. **Launch cost.** This uses no live site, so it needs no approval beyond running it. In a throwaway container from the production image with `--network none` (the §11.6 pattern), the same script in a `--launch-bench` mode: (a) start Playwright, launch Chromium with `get_browser_args()`, close it, 20 times; (b) launch one browser, then create and close 20 contexts. Record CPU-seconds and wall time per launch and per context. **This figure decides whether Stage 19 is worth doing.**
3. **Per-job cost of each scraper.** While normal traffic runs (or during a supervised run the user approves), sample during single jobs with no other job running. Record CPU-seconds and peak `anon` memory per job, per scraper. Match the samples to the Stage 4 timing lines by time.
4. **Host picture.** The user records `free -m`, swap use, `uptime` and `docker stats --no-stream` at a busy time and at a quiet time, so the RAM budget (Q18) rests on real figures.

**Tests:** the parser in the script against fixture cgroup files (temp dir); a check that it reads nothing outside `/sys/fs/cgroup`; `--launch-bench` against a fake Playwright.

**Acceptance:** a table in this guide per scraper (launch CPU, job CPU, job peak memory, labelled *Measured* with the date), the launch-vs-context comparison and the host picture. The §12.3 ranking is updated from them, and PR8 is closed.

**Corrections (2026-12-24, §C.8 R3, R11):**
- Read the cgroup from the host, not inside the production container.
- Use the sampled maximum of `memory.current`/`anon` per job window, not `memory.peak` (a lifetime value).
- Split CPU by process type (Python / Chromium / node). This split gates the Phase 6 items.
- Step 3 attributes cost only to windows where exactly one browser job ran. Report sample counts, and "insufficient data" where there are too few.
- The throwaway container runs with `--cpus 1 --memory 2g`.

#### Stage 16: Clean-code pass (one sub-stage per commit)

For every sub-stage: no change to scraping logic, timeouts, retries or response shapes; the full suite green; before and after CPU measured with the Stage 15 method where it can be measured locally.

- **16a: Parse once.**
  - EIIR: parse each results page into one soup and pass it to the helpers. The public functions keep taking `html` (tests and callers use them); add internal versions that take a parsed soup, so `is_results_page`, `parse_results`, `parse_total_records` and `parse_next_page_url` all read one tree.
  - Then the same check in council tax (`parser.py` 19, 100, 112), Parkers (`parser.py` 17, 141) and Mouseprice (492, 607): where one page is parsed more than once, parse it once.
  - Where `page.content()` is called more than once for the same page state (Mouseprice, EIIR), call it once and reuse the string.
  - **Tests:** existing parser tests unchanged and green; a new test asserting that each helper gives the same answer from `html` and from the shared soup.
  - *Correction (§C.8 R4):* share a soup only between helpers that do not mutate it. Reuse `page.content()` only when no navigation, interaction or wait happens between the calls. 16b is moved to Phase 6 behind a measured CPU-share gate.
- **16b: Faster parser (`lxml`), one scraper per commit, gated on equivalence.** `lxml` is already a dependency and is several times faster than `html.parser`, but it can build a **different tree from broken HTML**, and that could change an extracted value. So for each scraper, a test runs the parser over a set of saved pages with both parsers and asserts that the extracted results are **identical**. Any difference blocks the switch for that scraper. Only EIIR has HTML in its tests today; for the others, fixture pages must be captured first. **Captured pages often hold personal data** (`backend/debug/eiir_last.html` holds a real search result), so fixtures must be synthetic or redacted by hand, and real pages are never committed.
- **16c: One S3 client per process** (D12, now in scope). Build the boto3 client lazily, once per worker, under a lock. AWS documents boto3 **clients** as thread-safe (sessions and resources are not), so the executor threads can share one client. `s3.py` already reads its env values at import, so behaviour does not change. **Tests:** two uploads build one client (patch `boto3.client` and count calls); concurrent uploads from 8 threads build one client; the error path (`RuntimeError("S3 upload failed.")`) is unchanged.
- **16d: Load once, not per request.**
  - `fake_useragent.UserAgent(...)`: one instance per process, created lazily (LR portal, Mouseprice). Check in the installed `fake_useragent` version that `.random` is safe to call from several threads (it should only read the loaded list). If it is not, use one instance per thread.
  - Proxy files (Parkers, Mouseprice, Rightmove): read once and cache with the file's mtime, so an edited file is still picked up by the next job, as today.
  - `load_dotenv()` in service functions and scraper constructors: `main.py` and service.py already load `.env` at import. **One behaviour difference:** today a key *added* to `.env` while the app runs is picked up by the next request (existing keys never change, because `load_dotenv` does not override). Removing the per-request calls ends that. Ask the user first (Q19). The CPU saving is small, so keeping them is an acceptable answer.
  - **Tests:** constructing a scraper twice builds one UA instance and reads a proxy file once; changing the file's mtime causes exactly one re-read.
- **16e: Debug output off the request path.** Replace the LR portal's `print(..., flush=True)` calls with `logger.debug(...)`. Stage 1 already removed the ones that carried secrets; re-check that none of the rest logs a username, title number or address at INFO. Writing `debug/*_last.html` on every run becomes conditional on an env flag, `SCRAPER_DEBUG_ARTIFACTS`. **Whether that flag defaults to on (today's behaviour) or off is the user's decision (Q19)**: someone may rely on those files when a parse fails. No existing file is deleted (11c and 11e still apply). *Correction (§C.8 R5):* the CPU saving is negligible, so this is log hygiene, not performance. LR step messages stay at INFO, and only verbose or possibly identifying lines go to DEBUG. The flag defaults to **on** until Q19b.
- **16f: Chromium flags cleanup.** First find out what is applied today: launch once in the throwaway container and read the effective command line of the browser process (`/proc/<pid>/cmdline`, or `chrome://version`). Then decide **with the user** what the single merged `--disable-features` list should be, including whether it keeps Playwright's own entries and whether it should add `IsolateOrigins` and `VizDisplayCompositor` (very likely not applied today). Disabling `VizDisplayCompositor` can change how pages paint, so any change to the **effective** flags needs an approved live run per scraper comparing the evidence screenshots. If in doubt, merge to exactly what is effective today (no behaviour change) and stop.
- **16g: Screenshot and snapshot audit.** For each scraper, list every `screenshot(` call and mark it as evidence returned to the caller or as debug only. Debug-only screenshots on the success path move behind the 16e flag. **Evidence screenshots are not changed** (format, size, `full_page`, timing): they are what CAT stores as proof.

### 12.6 Part B: let RAM take the load (bounded trades)

#### Stage 17: Garbage-collector tuning (env-gated, off by default)

**What:** in the lifespan startup (after imports, before the first request), when `SCRAPER_GC_TUNING=1`, call `gc.freeze()` once, so the objects created at import move to a permanent generation that the collector stops rescanning. Then raise the first-generation threshold with `gc.set_threshold(SCRAPER_GC_GEN0_THRESHOLD, 10, 10)` (default 50 000; Python 3.12's default is `(700, 10, 10)`, checked in the local venv). The result is fewer collections, with more memory held between them.

**Honest expectation:** the gain is small for this workload, because most of the CPU is in Chromium, not in Python. It is listed because it is the standard "RAM for CPU" setting in Python, it is a few lines and it is fully reversible. Keep it only if the Stage 15 method shows a gain.

**Tests:** with the flag off nothing changes (`gc.get_threshold()` equals the default); with it on, the threshold is set and `gc.get_freeze_count() > 0` after startup; invalid values fall back as in §2.5.

#### Stage 18: Shared result cache for repeatable, non-personal lookups (needs Q20 per scraper)

**Why:** the cheapest Chromium is the one that is never started. Some routes give the same answer for the same inputs for days. A cache hit returns at once, takes **no browser slot** and uses almost no CPU.

**Candidates:**

| Route | Same inputs, same answer? | Candidate | Proposed TTL (Q20) |
|---|---|---|---|
| taxman (`ScrapeConfig`: salary, tax year, options) | Yes, within a tax year (it is a calculation) | **Yes** | until the tax year changes, at most 30 days |
| council tax (postcode) | Bands change rarely | **Yes** | 7 days |
| Rightmove address list (postcode) | Addresses change rarely | **Yes** | 7 days |
| Nationwide HPI calculation (inputs) | The index changes quarterly | Yes | 7 days |
| Parkers (reg), Mouseprice, Rightmove valuation (address) | Values move; may be wanted fresh | Only if the user says so | 1 day |
| LPS | Ask | Ask | – |
| EIIR, IDU (browser and API), child maintenance, LR portal, LR BG | Personal data, a legal register, or paid | **Never** (§12.4 rule 5) | – |
| PropertyData | Has its own disk cache already (`PROPERTYDATA_CACHE_DAYS`) | Unchanged | – |

**Correction (2026-12-24, §C.8 R1; overrides the table above):** taxman, Nationwide HPI, Parkers, Mouseprice and Rightmove valuation are **removed** as candidates. Their inputs and results are personal financial information about a case, and a SHA-256 of a salary, postcode or registration can be reversed by trying every value (D25).
- Only **council tax by postcode** and the **Rightmove address list by postcode** remain.
- Even those are subject to Q20, a measured shadow hit rate (Phase 5 item 5h) and a check that their inputs carry nothing person-level.
- Their TTL must not exceed the retention of the evidence objects they point to.

**Design:**

- **Placement:** in the service function, **before** admission (`run_browser_job`). A hit returns without taking a slot. A miss runs the job as today and stores the result only if it is complete (PR9) and has no `error`.
- **Storage:** one shared disk cache per scraper under `output/cache/<scraper>/` on the `scraper_output` volume, one JSON file per key, written with `atomic_write_json` (Stage 5) and read without a lock (the atomic write means a reader sees a whole file or nothing). Both workers share it, so one entry serves both, and it survives restarts. Linux keeps recently read files in the page cache, so in practice this cache **is** held in RAM, and the kernel hands that RAM back automatically when other processes need it, which an in-process cache cannot do. A small in-process LRU in front (`SCRAPER_RESULT_CACHE_MAX_MB`, default 64 per worker) avoids even the file read for hot keys. The existing PropertyData cache uses the same disk pattern.
- **Key:** the normalised inputs (postcode upper-case with spaces removed, numbers as numbers), hashed with SHA-256; the file name is the hash. Inputs are never written to logs; log the first 8 hex characters of the hash.
- **What a hit returns:** the stored response exactly as it was, **including its original `scraped_at` and evidence `screenshot_url`**. The answer stays honest (it says when it was scraped), and no response keys are added. **Whether CAT may receive evidence and a `scraped_at` from an earlier request for a new case is the user's decision per scraper (Q20).** If not, that scraper is not cached.
- **Expiry and size:** an entry older than its TTL counts as missing and is overwritten on the next miss. Expired files are deleted only under the 11e retention rules (Q12). Until then, total size is capped by `SCRAPER_RESULT_CACHE_MAX_FILES` per scraper; once the cap is reached, new results are simply not stored (no deletion without approval).
- **Two identical requests at the same moment** both miss and both start Chromium; that is accepted in the first version. A per-key "single flight" using the striped lock can be added later.
- **Switch per scraper:** `SCRAPER_RESULT_CACHE_<SCRAPER>_TTL_SECONDS`; `0` = off, which is the default until Q20 is answered for that scraper.

**Tests:** a fake scraper that counts calls. A second identical request returns the identical dict, makes no scraper call and takes no slot. An error, busy or partial result is never stored. An expired entry causes exactly one call. Different spellings of the same postcode hit the same entry. Two processes (spawn) share an entry. A corrupt cache file counts as a miss and is replaced. Nothing personal reaches the logs (sentinel inputs).

#### Stage 19: Warm browsers (D1 promoted to a proposal; needs Q21)

**Why:** C1, starting a browser for every request, is probably the largest repeated CPU cost under our control (Stage 15 step 2 confirms or rejects this). Keeping a browser running and giving each job a **fresh context** (its own cookies, storage and cache, like a new profile) removes the start-up from every job, at the price of RAM for the idle browser.

**Constraint found by inspection:** the scrapers use Playwright's **sync** API, whose objects belong to the thread that created them (Playwright's documentation: one Playwright instance per thread). So a warm browser can only be reused **on the same thread**. The design follows from that:

- **One warm browser per `BROWSER_EXECUTOR` thread**, held thread-locally: a Playwright instance and a launched browser, keyed by its launch settings (headless, args, proxy). At most `SCRAPER_WARM_BROWSERS_PER_WORKER` threads keep one (default 2, valid 0 to `SCRAPER_BROWSER_MAX_GLOBAL`; `0` = off, today's behaviour). Other threads launch per job, as today.
- **The global slot still counts running jobs, not warm browsers.** An idle warm browser holds no slot. The RAM of idle browsers is bounded by the setting above (per worker, so times two).
- **Per job:** `browser.new_context(...)`, then the job, then `context.close()` in `finally`. A context or page is never reused across jobs.
- **Health and recycling:** before use, check `browser.is_connected()`. Close the browser and launch a new one first if it is disconnected, has served `SCRAPER_WARM_BROWSER_MAX_JOBS` jobs (default 50) or is older than `SCRAPER_WARM_BROWSER_MAX_AGE_SECONDS` (default 1800). After **any** job failure that could leave the browser in a bad state (a crash, a timeout inside Chromium), close it instead of reusing it. Warm browsers are closed at worker shutdown (`concurrency.shutdown()` submits one close task per thread). As children of the worker they also end when it is killed (PR6, still to be verified).
- **Scrapers that can use it** (plain `chromium.launch` with the shared args, no persistent profile, no account session): EIIR, council tax, LPS, taxman, Nationwide, PropertyData evidence and Mouseprice (stealth is applied per page). **Not:** Parkers (shared persistent profile), child maintenance (per-run persistent profile), Rightmove (one browser per proxy route), LR portal (single account, stealth at launch, `pkmsdisplace`) and IDU (session state, login lock). These keep launching per job.
- **Order of work:** after Stage 7 (slots), 11f (every scraper closes what it opened when it fails; with a warm browser, a leak would persist) and Stage 15 (figures). One scraper per sub-stage. Each one splits the scraper's launch code into "get a browser" and "use a context", without changing anything after the context is created.
- **Risks:** a target site that fingerprints a long-lived browser (mitigated by recycling after `MAX_JOBS`); a hung renderer affecting the next job (mitigated by closing after failures); memory creep inside Chromium (mitigated by `MAX_JOBS` and `MAX_AGE`).

**Tests:** fake Playwright. Two jobs on one thread launch once and create two contexts. A job on another thread launches its own browser. A disconnected browser is replaced. After `MAX_JOBS` jobs the browser is closed and relaunched. A failing job closes the browser, and the next job on that thread succeeds with a new one (the L9 pattern). `WARM_BROWSERS_PER_WORKER=0` gives exactly today's launch per job. Shutdown closes every warm browser. Live: one approved run per scraper, comparing extracted values and evidence with launch per job (as in Stage 13).

**Acceptance:** CPU per job (Stage 15 method) drops for each converted scraper; idle RAM stays within the budget; extracted values and evidence are identical; the suite is green.

**Corrections (2026-12-24, §C.8 R2; override the design above):**
- (a) "One close task per thread" cannot work, because a `ThreadPoolExecutor` cannot target a thread. Each browser is closed by its own thread: barrier-synchronised close tasks submitted **before** `executor.shutdown`, or process exit if PR6 (Phase 1) shows Chromium ends with its worker.
- (b) Idle warm browsers are Chromium processes outside the global cap: up to `SCRAPER_WARM_BROWSERS_PER_WORKER` × 2 extra.
- (c) Each one also keeps a Playwright node driver alive.
- (d) `MAX_AGE` is enforced only at the thread's next job.
- (e) Close the browser after **any** job exception.
- (f) Go only if the Phase 1 launch benchmark meets the Phase 6 gate.

#### Stage 20: RAM-backed scratch space (deployment change, REQUIRES APPROVAL, Q22)

**Why:** with `--disable-dev-shm-usage` (set in `get_browser_args()` and again through `CHROMIUM_FLAGS` in compose), Chromium writes its shared-memory files to `/tmp`, which in the container is the overlay filesystem on disk. Chromium's other temporary files and the child-maintenance per-run profile also go to disk. Moving them into RAM removes that disk I/O and the CPU spent on it.

**Two options. Each is a compose or flag change for the user to approve and deploy:**

- **A (recommended):** mount `/tmp` as tmpfs in `docker-compose.yml` (`tmpfs: - /tmp:size=1g`). No code changes. tmpfs counts as container memory, so include it in any Stage 14 limit.
- **B:** drop `--disable-dev-shm-usage` (from both places), so Chromium uses `/dev/shm`, which compose already sizes at 2 GB (`shm_size: 2gb`). This reverses §3's "leave it alone", so it needs the Stage 15 measurement and an approved run of each scraper.

**Acceptance:** approved by the user; after the deploy, results are unchanged; job CPU and duration are measured before and after.

#### Stage 21 (optional, small gain): faster event loop and HTTP parser (with D8)

Install `uvicorn[standard]`, which adds `uvloop` and `httptools`; Uvicorn uses them automatically on Linux. This lowers the event loop's CPU and the HTTP parsing cost per request. For this tool the gain is small, because requests are few and the jobs are heavy. It changes dependencies and the image, so it goes with the dependency-pinning change (D8) and needs approval. It also means re-running the Stage 1 and Stage 5 signal-handling tests under uvloop, because the H1 hook was verified with the standard asyncio loop only. **Deferred 2026-12-24 as D24 (§C.8 R8).**

### 12.7 What this section does not do

- It does not raise the global browser cap, add workers (D4) or add infrastructure (D2, D3).
- It does not block images, fonts or media (D7 stays deferred because of the risk to evidence).
- It does not change the screenshot format or size, timeouts, retries or response contracts.
- It does not delete files (11e and Q12 still govern deletion).
- It does not kill threads or browsers from outside (D17).

### 12.8 Order and dependencies

| Stage | Can start | Needs first |
|---|---|---|
| 15 measurement | Now | The user to run it on the server |
| 16a, 16c, 16d (UA and proxy files), 16g audit | Now; independent of Stages 5–14 | – |
| 16b `lxml` | Per scraper | Synthetic or redacted fixtures |
| 16d (`load_dotenv`), 16e | After Q19 | – |
| 16f flags | After Stage 15 step 2 | The user's decision; live runs for any change to the effective flags |
| 17 GC | After Stage 15 | Stage 6 (the lifespan exists) |
| 18 result cache | After Stage 6; per scraper after Q20 | Atomic writer (Stage 5, done) |
| 19 warm browsers | After Stages 7, 11f, 15 and Q21 | – |
| 20 tmpfs | With or before Stage 14, after Q22 | Measurement |
| 21 uvloop | With D8 | Approval |

**Suggested first steps** (most value for least risk): Stage 15, then 16a, 16c and 16d (UA and proxy files), then Stage 18 for taxman and council tax once Q20 is answered, then Stage 19 if the launch-cost figure justifies it.

*Superseded 2026-12-24.* Order and dependencies are now §C.5; the measured go/no-go gates are in §C.7, Phase 6. Taxman is no longer a cache candidate (§C.8 R1).
