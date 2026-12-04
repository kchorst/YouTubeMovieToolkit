# QA report v4.3.27

The focused upload-quota regression tests passed (8 tests), covering estimated
quota stops, YouTube quota responses, confirmed video uploads with thumbnail
quota errors, reconciliation messaging, and unrelated errors. Changed Python
modules compiled successfully and `git diff --check` passed. No live YouTube
request or native Windows GUI session was run; full release packaging and
extracted-ZIP verification remain outstanding.

## QA report v4.3.26

Changed modules were compiled and the process-liveness and handoff-marker helpers were exercised offline. The launcher handoff, ready-signal retry, batch window, colour coding, Review Next Pending and remembered upload declarations were not exercised in a native Windows session and no live YouTube upload was run. Please verify those on Windows.

## QA report v4.3.25

Offline checks verified the batch progress starts at zero and reaches completion with a simulated model failure. Native Windows layout and animation were not exercised.

## QA report v4.3.24

Offline Linux checks compiled the changed modules and exercised the folder
workflow with simulated widgets and model responses, real CSV persistence, and
the upload eligibility checks. The scenario used MP4s directly in a folder,
two render versions, an existing legacy draft, an uppercase MP4 extension,
a nested MP4, and a simulated model failure. Checks confirmed per-movie
continuation, preservation of saved metadata, exclusion of unreviewed drafts,
and staging of one exact movie after the simulated review save.

Native Windows dialog layout, a real local model session, and a live YouTube
upload were not exercised for this release.

## QA record for v4.3.23

Linux verification covered a 20-folder batch with real FFmpeg, mixed photo and
video sources, shared music, damaged media inside a usable trip, and a trip with
no usable media. Additional checks covered unprepared and failed flipbooks,
the normal-speed video path, a damaged final image, exact counts for the
remaining frames, and preserved originals and saved exclusions. Native Windows
desktop verification is pending.

## v4.3.22 record

The Windows batch log showed 21 projects rejected by one flipbook file-change
check. A regression test reproduced a false rejection with stable bytes and
different pathname and handle timestamps. The corrected digest passed the same
test and still rejected a changed or replaced file. The 20-folder batch exercise
used real FFmpeg and the same simulated timestamp difference. Native Windows
verification is pending.

## v4.3.21 record

Linux tests reproduced the v4.3.20 failure using MP4 files with the index atom
removed. Media Prep Analyze checked all 246 clips, listed both unreadable files,
and preserved the original bytes and exclusion selections. A streamed GUI
controller test verified the warning and log path. Flipbook Apply reported the
bad input and prepared the healthy clip after explicit exclusion. Cancellation
kept its separate exit status. Native Windows verification is pending.

## v4.3.20 record

Reproduced the v4.3.19 Media Prep failure under Linux with a terminal reporting
itself as interactive while returning EOF on the first read. Tested the corrected
package with the reported curation arguments, an absolute source path containing
spaces and an ampersand, a missing configured Pictures root, a relative project
path, and missing-project errors.

The terminal wrapper and redirected Media Prep entry points passed Analyze and
Apply with actual photo analysis and a synthetic FFmpeg clip. Analyze left
exclusions and flipbook outputs unapplied. Apply created exclusion selections
and a playable cached flipbook, preserved original file bytes, and returned the
Create Movie handoff status when selected. The rerun reused the flipbook cache.
Native Windows console and desktop acceptance remain pending.

## v4.3.19 record

Real Tk tests cover clearing a single missing upload, selecting a confirmed attempt and recording its existing video ID, and cancelling without changing an attempt.

## v4.3.18 record

The upload regression exercises an actual two-chunk HTTP transfer against a loopback server. It verifies a 308 progress response without a Location header. The real Tk regression checks single-movie selection, short and tall layouts, and visibility of a missing declaration. Windows and live YouTube acceptance are pending.

## v4.3.17 record

## Stage 4 independent Linux qualification

The clean Stage 3 revision passed 108 tests. Independent checks exposed an
off-screen upload confirmation at 150% scaling, partial profile replacement
after an import error, and a race that allowed two exact overwrites to report
success. Four regression cases now cover the corrections. The updated strict
source gate passed 112 tests without skips, including real Tk launcher and
confirmation windows and genuine HEIC and HEIF decoding.

A separate FFmpeg walkthrough verified 62 ordered timeline entries, both
supported HEIF reference variants, skipped source exclusions, audio mixing and
removal, and byte-preserving recovery after a damaged input. Native Windows
and real local model and authorized YouTube workflows remain open. The exact
customer archive requires Stage 5 qualification.

## Stage 3 development verification

The approved source changes were exercised on Linux with Python 3.12.14,
actual CustomTkinter 5.2.2 and Tcl/Tk 9.0.4, FFmpeg 7.1.5, synthetic media,
isolated settings, and controlled HTTP and YouTube test doubles.

- The strict source gate passed runtime manifest, syntax and internal imports,
  documentation version consistency, required dependency imports, genuine
  HEIF and HEIC reference decoding, and actual launcher startup.
- The isolated primary behavioral suite passed 108 tests. It exercised
  subprocess hangs and cancellation, concurrent and cross-filesystem
  publication, decoded mixed media order and duration, local AI cancellation
  and recovery, exact-source metadata, approved upload bytes and durable
  receipt recovery, live metadata updates, playlist failure/cancellation, and
  actual Linux Create Movie, batch and draft editor widgets.
- Windows 11, the user's model, authenticated YouTube and the final customer
  archive require separate Stage 4 and Stage 5 evidence. The HEIF references
  cover HEVC-encoded images. The separate uncompressed sample from the original
  QA bundle was unsupported by the tested Linux decoder.

Earlier results below apply to their named prior versions.

---

# v4.3.16 — Failure-first critical workflow gate

**Release qualification focus:** H-01 stale cross-project handoff; H-02 batch parent/last-file mismatch; H-03 mutable-folder-name upload history; H-04 same-name movies blocking each other.

**Test methodology:** Built independent adversarial tests before changing the release-blocking code, and confirmed 9 tests failed against unmodified v4.3.15. The default suite is now the new `tests/` folder (pytest configuration), NOT the retired 211-test suite. The old tests are retained under `tests_legacy/` as a non-gating historical reference; some expectations intentionally conflict with the new identity schema. Their old passing total is not a measure of v4.3.16 quality.

**Required gate:** `python -m pytest tests -q` from a freshly extracted ZIP, successful Python compilation, archive integrity/credential check, version/docs consistency, the old independent local-upload GUI simulation, the new two-movie batch approval GUI simulation at a short screen, and an all-screen Tk stand-in. Mocked YouTube operations never contact the live channel.

**Measured release-gate results (exact archive before the final documentation-only revision):**

| Gate | Result | Interpretation |
|---|---|---|
| Failure-first reproduction on original v4.3.15 | **9 failed** | Confirmed the new tests caught genuine previously missed defects. |
| New default suite from extracted v4.3.16 ZIP | **35 passed, 0 failed** | Exact-selection upload-loop simulations, same-name uploads, migration, unreadable history, batch registry and callback contracts. |
| Legacy real mixed-media tests, deliberately selected as secondary smoke | **3 passed** | Real FFmpeg chronology and no-silent-loss behavior on synthetic clips; not the new release gate. |
| Extracted ZIP: new batch-review clickable Tk simulation at 1120×560 | **PASS** | Exact two-movie source/MP4 pairing, separate approval, selected-upload handoff, controls visible. |
| Extracted ZIP: new batch-review Tk simulation at 1366×768 | **PASS** | Same functional scenario at desktop viewport. |
| Extracted ZIP: local draft → upload recovery Tk simulation at 1366×768 | **PASS with Tk teardown warning** | MP4 saved/linked, output file unchanged; Tk stand-in reported a delayed `after` callback during shutdown. |
| Extracted ZIP: all-window stand-in at 1366×768 | **PASS with Tk teardown warnings** | Main controls fit; not native CustomTkinter. |
| ZIP CRC, Python compilation, credential exclusion, version/controls/docs contract | **PASS** | Archive integrity, Python compilation, no obvious tokens/client secrets/settings in distribution. |

**Audit discipline:** The old 211 tests remain in `tests_legacy/`, but are retired as the release qualification suite. Some make assumptions about obsolete folder-name upload identity and must not be interpreted as current policy. Only the new 35-test default suite is counted as the release gate; three compatible FFmpeg tests are separately noted. User-local Windows acceptance is still outstanding, and no Google/YouTube account operations were attempted.

**Known boundaries:** Actual Windows CustomTkinter file pickers/focus/DPI and authenticated Google/YouTube upload behavior require user acceptance. Legacy name-only upload records are intrinsically ambiguous; the program asks the user to verify them instead of inventing associations. No claim of complete product QA is made on the basis of an offline Python suite.

---

# v4.3.15 — Hostile Local Metadata → Upload QA

**Failure reported:** The Source Folder picker was confused with MP4 selection in the local draft workflow, a saved draft produced “0 movies ready” with no actionable way to finish, and local AI generation was hidden. The corrected path is source folder / completed MP4 → local editor → review and save → selected upload.

**Acknowledgement gate:** Saving a draft with a real MP4 changes the uploader to READY, sets persistent parent feedback, keeps the saved title/description/tags in the editor, and enables Next: Upload to YouTube. There is no automatic upload.

**Code coverage:** Browser picker types and labels, MP4-only upload eligibility, unlinked-draft diagnostics, explicitly confirmed stale-path replacement, duplicate-link refusal, existing CSV integrity, preservation of video bytes, model prompt preview parity, no silent model/CSV/YouTube writes. The uploader displays actionable saved-draft rows even when zero are ready.

**Interactive QA:** `qa/local_upload_v4315_emulated.py` uses a real Tk event loop with a CustomTkinter stand-in. It browses source/MP4, finds an unlinked draft, chooses its MP4 from Upload, previews the AI prompt, saves, confirms the upload list refreshes to 1 READY, and verifies unchanged MP4 bytes. Confirm the button texts and callback actions against `README.md` and `USER_GUIDE.md`.

**UI sizing limitation:** The local editor's body and AI panel scroll independently of its pinned Save/Close footer. Xvfb/Tk simulations do not establish native Windows CustomTkinter rendering or DPI behavior.

**Measured source QA:** 211 Python tests passed; 1 optional real-HEIF decoder test skipped because the decoder is unavailable here. The clickable local metadata → upload recovery and pinned Save/Close walkthrough passed at 1120×650, 1366×768, and 1920×1080 virtual screens. The all-window Tk stand-in audit also passed at 1366×768. The independently extracted v4.3.15 ZIP passed its release gate: 211 tests passed, 1 HEIF runtime test skipped; integrity, syntax, module imports, launcher guards, versioned documentation and credential exclusion passed. Native Windows UI, real OAuth uploads, real local LLM and actual HEIF decoding remain for acceptance testing.

---

# v4.3.14 — Playlist Manager hostile regression QA

**Scope:** Playlist membership labels from real playlist data; search title, description, tags and ID; one-click copy of all source members to a chosen destination; non-modal in-place Details; persistent completion feedback even when background membership refresh completes; layout checks at short viewports. No live YouTube account was modified during QA.

**Automated scenarios:** `tests/test_v4314_playlist_regressions.py` covers real API-mock `videos.list` search fields, complete and partially failed playlist membership lookups, duplicate-safe copy of Central Asia into Circumnavigation preserving source and uploaded videos, and exact UI labels/handlers/documentation. `qa/playlist_v4314_emulated.py` exercises clickable GUI flows, copies and inline Details with a Linux Tk stand-in. Actual Windows CustomTkinter focus/scaling, account access and quota behavior require user acceptance.

**Verified results:** Source regression suite **203 passed, 1 skipped** (optional HEIF decoder runtime); independently extracted ZIP regression suite **203 passed, 1 skipped**. Archive CRC, internal imports, launch guards, version/doc identity and credential exclusion passed. `qa/playlist_v4314_emulated.py` passed interactive playlist copy, search, membership display and inline Details, with layout bounds tested at 1120×560, 1120×650, 1260×700, 1366×768 and 1920×1080, including with the inline Details panel expanded. `qa/all_screen_walkthrough_emulated.py` passed major tool-window control visibility. Tk stand-in teardown may print stale `after` callback warnings; this is not native Windows validation.

**Still unverified:** Native Windows CustomTkinter focus and DPI scaling, authenticated channel playlist mutation/quota behavior, actual local LLM service, and real HEIF image decoding. These remain Windows acceptance tests.

---

# v4.3.13 — Hostile functional, workflow, UI and release QA

**Release scope:** v4.3.12 acceptance corrections for the video-first Playlist Manager, safe membership assignment, persistent action feedback, and completion feedback across movie, audio, local metadata and upload workflows. This report distinguishes executable verification from Windows-only acceptance.

**Inspected functional workflows:** all uploaded videos (channel uploads playlist pagination and title/visibility metadata), search/sort/filter; select one or more uploaded videos; check one or multiple destination playlists; add without removing any existing memberships; skip duplicate membership, report individual and partial failures, cancel; switch to Manage Playlists and view members; create playlist, select, add members, copy/move/remove memberships in explicitly labeled advanced operations; list refresh preserving completion feedback; non-modal result messages for relevant actions.

**UI walkthroughs:** dedicated `qa/playlist_v4313_emulated.py` checks the two-mode interface at 1120×560, 1120×650 and 1260×700 inside a virtual 1366×768 display, with a simulated 105-video channel, filters, multi-selection, direct action clicks and full return to playlist-member view. `qa/all_screen_walkthrough_emulated.py` inspects Create Movie, metadata, upload, live edit, audio, playlists, analytics, launcher, settings and related dialogs on 1366×768 and 1920×1080 virtual displays. Both use a stand-in Tk implementation, not native CustomTkinter.

**Regression scope:** new `tests/test_v4313_playlist_workflows.py` covers uploads pagination, explicit YouTube visibility, sorting/filtering, add-to-two-playlists without moving, duplicate skipping, errors in one destination without aborting others, cancellation without destructive calls, persistent notifications and GUI control semantics. Existing suite covers movie rendering plans, local/live metadata, AI drafts, selected uploads, audio, HEIF plumbing and earlier acceptance defects.

**Release gate:** validate Python syntax and internal imports, version and documentation identity, required assets, ZIP CRC and extraction, no credentials/config in the ZIP, and rerun regression tests from a fresh ZIP extraction under isolated user settings.

**Observed results for this release:** **199 regression tests passed; 1 optional real-HEIF runtime test skipped** because the decoder is unavailable in this host environment. Playlist and all-screen interactive stand-in audits passed as described. The freshly extracted ZIP passed the release gate and the same pytest suite. Any Tk teardown `after` callback warnings are an artifact of the Linux stand-in test harness, not native Windows validation.

**Not verified on this host:** actual Windows 11 CustomTkinter sizing, DPI/scaling and focus, real authentication and live YouTube membership edits, the user's local LLM, and real HEIF decoding. No honest automated QA result is a substitute for those Windows acceptance checks. Known residual risk: UI could behave differently with a much larger library or unusually slow Google API responses; first use should confirm membership results and notification accuracy.

---

## Historical v4.3.12 report (preserved)

# v4.3.12 release QA report — acceptance gate

**Scope:** v4.3.11 user-reported friction in video selection, filtering, saving title/description/tags, YouTube verification, paid-promotion declaration, and finishing/uploading a selected movie. This is an **offline qualification**, not native Windows or authenticated YouTube sign-off.

**Targeted regression coverage:** 101–120 item channel lists; sorting and filtering; tag-order normalization; distinction between undisclosed and explicit No for paid promotion; correct YouTube `paidProductPlacementDetails` read/write parts; upload declarations that preserve source CSV; saved/accepted status and non-blocking Studio access. A Tk stand-in end-to-end walkthrough simulates an accepted save, three stale tag read-backs, and a later refresh; it verifies one write and final verified status.

**UI coverage:** check all primary windows and key controls at 1366×768 and 1920×1080 simulated displays; Live Edit at short heights; playlist switch and note clearing. These are Linux Tk widget stand-ins, **not** native Windows CustomTkinter/DPI tests.

**v4.3.12 validated results:** **191 Python regression tests passed, 1 real-HEIF runtime test skipped** (decoder unavailable). The same complete test suite passed when rerun from a freshly extracted ZIP with isolated settings. Archive CRC, duplicate filenames, safe paths, Python syntax, internal imports, launcher handoff and credential exclusion passed the release gate. The v4.3.12 interactive Tk stand-in walkthrough also passed the 101-video filter/sort → live edit → accepted save → stale tags → later refresh → verified path with exactly one update request. All primary screen/button stand-in audits passed at **1366×768** and **1920×1080**; playlist switch and AI facts-clearing audits passed. The mock GUI emitted some harmless Tk `after` callback warnings on teardown of destroyed windows; this is not Windows rendering certification.

**User's Windows acceptance checklist:** create/play one movie, manually edit local metadata, optionally generate a local AI draft, select that MP4 for upload, inspect paid-promotion and visibility settings, upload one movie, find it in the live list using Search/Sort, edit and save title/description/tags, inspect the persistent Saved/Accepted label, open Studio while verification is pending, and refresh to verify. Confirm that no duplicate update is sent. Explicitly test Paid promotion Yes and No on a suitable test video, if appropriate. Keep older ZIP as a fallback.

---

# Current QA report — v4.3.11 (full package)

**Scope:** v4.3.10 acceptance findings: accepted saves misreported as verification failures, AI note leakage when switching videos, intermittent malformed local-model output, prompt-quality defaults, long-title clipping, and Playlist Manager membership visibility. Separate pure helper, local/manual/live, API simulation, state isolation and two-pane geometry checks are listed in `QA_HOSTILE_FUNCTIONAL_UI_v4.3.11.md`.

**Final offline gate:** 184 Python tests passed; 1 genuine HEIF decoder/runtime test skipped. The full ZIP was extracted and tested independently, including the all-screen, live-editor and playlist simulation runs at 1366×768 and 1920×1080 virtual display sizes.

**Truth boundary:** Python tests and Linux Tk stand-ins do not certify Windows CustomTkinter rendering, actual display scaling, authenticated YouTube behavior, the user's model, or HEIF runtime. The user retains Windows/content/final acceptance ownership. No live YouTube changes, personal content or credentials were used in this QA.

---

# Current QA report — v4.3.10 (full package)

**Scope:** Windows Errno 22 local-AI regression and end-to-end metadata audit across Settings model response, prompt preview, local draft AI, manual CSV title/description/tags editing, batch metadata, upload-time validation, live manual/AI editing, and YouTube update confirmation/verification. Exact automated test numbers and extracted-ZIP results are recorded in `QA_METADATA_v4.3.10.md`.

**Acceptance limits:** Automated tests on Linux/mock HTTP endpoints do not certify native Windows CustomTkinter, the actual local model server, or real YouTube credentials. No user videos, OAuth secrets, or local media were touched during QA.

---

# Current QA report — v4.3.9 (full package)

**Release scope:** Complete GUI/UI/UX hostile audit across launcher, Settings, Admin, Create, Prepare, Upload, local/live metadata, Audio, Playlist Manager, Analytics and the secondary review/picker/threshold dialogs. User-walkthrough QA covers new movie → playback → manual or optional AI draft → explicit local save → selected upload; edited local movie → playback; existing YouTube video → review/optional AI → confirmed live save. See `QA_HOSTILE_UI_UX_AUDIT_v4.3.9.md` for screen-by-screen details and evidentiary limits.

**Validation evidence:** **154 automated tests passed; 1 genuine-HEIF runtime test skipped** in the source and independently extracted ZIP. `release_gate.py --zip v4.3.9.zip --run-tests` passed after rerun. Automated pytest run; Xvfb/Tk stand-in all-screen 800×540 and larger-display visual-control walk; live-editor simulated AI acceptance and explicit save; complete ZIP integrity, Python syntax/import closure, release version/doc labels, no private credentials, and tests on extracted ZIP. **Native Windows CustomTkinter / DPI, genuine HEIF decoding, real local LLM, and live YouTube API mutations are not certified by these offline tests.**

---

# Historical QA report — v4.3.8 (full package)

**Audit target:** Fix the Windows-visible v4.3.7 live-editor defect without another patch overlay. **v4.3.8 source regression: 149 passed, 1 HEIF-runtime skip.** The extracted-package release gate must also pass; its result is recorded separately during packaging. The old 145-test figure below belongs to the previous release.

**Hostile walkthroughs:** create new movie → play → local draft → approved single upload; edit local finished movie/audio; select and edit live video manually; select and generate AI draft; review then confirm YouTube Save; separate irreversible deletion. In particular, the live editor now has adjacent panes and tabbed editing; UI emulation asserts title, description, AI action, and footer visibility at multiple heights after user actions, instead of only asserting that widgets exist.

**UX gate:** Linux Xvfb/Tk stand-in walked 530, 560, 660 and 740-pixel window heights; title/description, AI Generate, and Save remained visible. A clicked UI test selected a New Zealand video, requested an AI draft, showed the unsaved draft in the editor, and submitted only that selected video after explicit confirmation, using fake network handlers.

**Truth boundary:** Native CustomTkinter on Windows, authenticated YouTube operations, the user's real LLM and HEIF runtime are not verified here. Tk stand-in tests are not Windows certification.

---

## Previous version v4.3.7 report (historical)

# QA report — v4.3.7 full release, hostile UI/UX walkthrough

**Release qualification:** **145 automated tests passed; 1 real-HEIF runtime test skipped**. Source and separately extracted full QA archive produced the same results. The release gate passed syntax, internal module imports, archive CRC, safe file paths and credentials exclusion. Six additional full-release walkthrough tests cover first-time create/play/metadata/upload handoff, single-MP4 selection against two CSV rows, screen-capped dialogs, fixed Save/Close footer, unsaved-draft guards and live manual/AI/delete separation. A Linux Xvfb Tk-stand-in run confirmed the footer positions in 10 short/normal-height scenarios. Earlier regression cases exercise manual-first field order, pinned Edit/AI/Save controls, real HTTP local-model request against a loopback mock server with a deliberately broken proxy, simulated Windows `[Errno 22]` errors with actionable diagnostics, invalid URL/server responses, prompt and Voice Style propagation, and irreversibility gating including exact-ID matching. Visual geometry smoke tests use Tk-based widget stand-ins at 540, 560, 600 and 740 pixel display heights; footer action buttons are visible. Three deletion dialogs were also opened in an Xvfb/Tk stand-in at 600px and verified to keep their Cancel/Continue buttons visible and to return safely when canceled. Danger dialogs use fixed-button footers and scrollable 16–21pt content.

**What this DOES NOT prove:** CustomTkinter cannot be imported here; installing it over the network is blocked. Native Windows scaling/focus, the real user's local LLM server, authenticated live metadata saves and permanent deletes, and HEIF decoder runtime remain unverified. Failures in an external local model or its configuration cannot be claimed fixed simply because the client now reports them properly. Windows acceptance is required before production sign-off.

**Release management:** v4.3.7 is now a **complete clean-install ZIP**, not a patch. Source, documentation, syntax/import closure, reproducible archive, and settings/credential exclusion are checked. The full archive is re-extracted and its complete regression suite run in an isolated environment. See `QA_HOSTILE_UI_UX_AUDIT_v4.3.7.md` for new-movie, edited-movie and already-posted-video walkthrough gates. Linux Tk widget stand-in checks cover short-window button visibility, not native CustomTkinter. Windows GUI and authenticated YouTube operations remain user acceptance tasks.

## Previous QA — v4.3.6 (historical)

# QA report — v4.3.6 live editor patch

Offline full suite: 130 passed, 1 skipped. New regression coverage: local LLM Settings Voice Style and prompt instructions actually included in requests; pinned editor action layout and fit-to-screen sizing; YouTube video delete requires correct video ID and matching authenticated channel, handles failure without claiming success; double-confirmation UI checks. Full baseline tests remain required. No Windows GUI or authenticated deletion is claimed verified offline.

## Previous release — v4.3.5

# QA report — v4.3.5

## New release — v4.3.5 consolidated correction pass

**Offline results:** 126 passed, 1 skipped (real HEIF decoder runtime, unavailable in this environment). The release gate also checks an extracted ZIP: archive CRC, source syntax, internal import targets, launch guards, genuine HEIF signature fixture, version markers, credential exclusion and the complete test suite. Real FFmpeg generated an MP4 with a designated ending image and verified its hold/fade frames.

**Added tests:** final image formats, duplicate conflicts, explicit exclusion, final after source clip, thumbnails not treated as movie stills, temporary thumbnail JPEG conversion, Windows-native path display, copied/moved/removed playlist membership and paging, duplicate avoidance, partial API failures, destination verification before move, cooperative Stop, YouTube URL parsing, and executed live editor Up/Down focus/text-field guards. The previous 106-test suite remains intact.

**Limitations:** CustomTkinter is unavailable on this Linux host. Google credentials and the user's YouTube channel were not accessed. This does not certify Windows focus, DPI, YouTube playlist quota/permission responses, or real-world camera HEIF decoding. A **Windows acceptance test is required** before declaring production GUI and live API operation fully verified.

**Hostile release audit:** see `QA_HOSTILE_AUDIT_v4.3.5.md` for tools/routes, safety criteria, residual risks, and manual Windows checklist.

## Historical QA

## Historical release — 4.3.4 hostile QA closure

A full safety, workflow, accessibility/readability and consistency code review was performed against the v4.3.4 source and archive. **Source tests: 106 passed, 1 skipped.** Confirmed fixes: guarded Next/Back/window close, upload playback, accurate upload status, duplicate playlist IDs, playlist visibility/watch/stop, visual photo preview and batch review, live Watch/Stop Waiting, batch audio playback, analytics stop/status, consistent labels and help. A separate `QA_HOSTILE_AUDIT_v4.3.4.md` records code evidence and limitations. The ZIP contains no OAuth credentials, account settings or downloaded user media.

**Release requirements:** run `pytest` and `release_gate.py --zip v4.3.4.zip --run-tests` on the package extracted from ZIP. Native Windows and authenticated YouTube remain explicit acceptance checks, not marked passed by static tests.


## Historical QA — v4.3.3

- Audio screen: preview selected source MP4, play generated output, open output folder, muted idle Stop button, completion dialog including output location and accurate successes/skips/failures.
- Real FFmpeg audio-mux round trip verifies the new output has audio while original bytes remain identical; isolated tests verify completion summary and missing-file preview safety.
- At v4.3.3, source regression results: **97 passed, 1 skipped** (real HEIF decoding unavailable in that host). Extracted-archive verification was a separate release gate.
- Static visual UI audit: enlarged the audio screen for visible source/output paths; separate playback controls fit on a second action row. This does not prove correct Windows DPI scaling. GUI rendering/system player activation on Windows are not asserted by Linux automated tests.

## Historical QA — v4.3.2

- **v4.3.2 release qualification:** 92 automated tests passed, 1 real-HEIF runtime test skipped; tests were run against both source and the extracted release ZIP. All Python files passed syntax checks; archive content and internal import checks passed.
- Changes: modal local draft review with save confirmation; upload declaration validation and explicit result receipts; graphical live YouTube list and editor; error propagation and bounded upload retries.
- Static checks validate application syntax, version consistency, internal module presence, packaging, selected-only safety, and sensitive settings exclusion.
- API-level tests stub the YouTube service and verify request-body fields, no-ID failure handling, exact movie selection, and returned YouTube links. No live user account credentials are used for tests.
- **Known release limitation:** Native Windows CustomTkinter GUI rendering and actual uploads/live edits are not verified here because CustomTkinter and authenticated YouTube access are unavailable in this environment. This is not a claim of full end-to-end Windows QA. The upload API request-body and receipt behavior were tested with a simulated YouTube service.
- The original media is untouched and `%APPDATA%` persisted configuration is intentionally excluded from the ZIP.


## Scope and release policy

Acceptance criteria: an existing configured installation must continue to work with unchanged per-user settings; local and batch metadata must be editable; upload GUI must only upload explicitly chosen MP4s after title/description/tags review and visibility confirmation; remove-audio must not overwrite source MP4s. The unchanged media pipeline and live YouTube tools remain included.

## Test evidence

- **v4.3.2 packaging acceptance:** Documentation/version-only patch relative to v4.3.0. Source-tree and separately extracted ZIP regression runs both completed: **84 passed, 1 skipped**. Three new regression tests enforce exact launcher-card labels in README and USER_GUIDE, current version in release assets, and the metadata/audio/upload walkthrough terms.
- The packaged `v4.3.2.zip` passed the release gate: ZIP integrity, safe archive paths, Python syntax, internal module closure, HEIF plumbing, Create Movie startup handshake, and credentials/config exclusion. The skipped test is the genuine HEIF-runtime decoding check; full native Windows GUI startup and live YouTube operations remain acceptance tests for the user.

- Automated Python regression suite run against source **and separately against the extracted ZIP** (see release gate output).
- New tests cover: selected-only upload matching, privacy override per request without altering CSV, stale/missing movie fail-closed behavior, duplicate selection and duplicate-CSV fail-closed prevention, uploaded-log filtering, music-over-silent source selection, backlog `.cot`/`.dtrash` exclusion, draft-before-movie review, non-camera-clip finished-movie inference, and actual FFmpeg removal of an AAC track from an MP4 with source-byte preservation and overwrite prevention.
- Existing tests exercise HEIF/HEIC discovery/ordering, mixed still/flipbook compilation, title draft management, start/stop handoffs, launcher packaging, and settings access.
- Static UI review verifies that **Upload Selected Movies** replaces the unconditional **Upload Pending Videos** button and that an explicit checkbox/visibility selector plus final upload confirmation exist. **Review Batch Movies & Metadata** is available under Advanced; the standalone movie editor still has a Play control.
- Historical v4.3.2 version check: `VERSION`, README, USER_GUIDE, RELEASE_NOTES, README_SETUP, UI_WORKFLOW_AUDIT and QA_REPORT identified **v4.3.2** at that time. The current v4.3.4 release is checked separately above.
- ZIP integrity/internal import closure are checked by `release_gate.py`.

## Known runtime limitations / not falsely declared tested

- This Linux environment does not have CustomTkinter or pillow-heif installed, and outbound package installation is unavailable: native Windows GUI/window focus, HEIF decoder runtime, configured local LLM and authenticated YouTube upload **cannot** be declared passed. One existing real HEIF decoder test is expected to skip, with that omission reported in the test results.
- Google credentials and per-user settings are excluded from the ZIP. The Windows acceptance pass must verify visibility changes, exact uploaded items, batch review and audio-removal UI layout in the user's environment.
- `run_uploads(dry_run=False)` in the advanced legacy command-line uploader retains its bulk-upload behavior for backwards compatibility. **The GUI** uses exact selected-movie uploads only.

## User walkthrough acceptance checklist

1. **Single:** Create → Play → Create/Review Local Metadata → Save → Next Upload. Confirm only the selected MP4 and chosen visibility show in the final confirmation.
2. **Backlog:** Batch Create → Local Metadata → Advanced → Review Batch Movies & Metadata → Review/Edit/Save each → check selected finished movies → Upload Selected.
3. **Sound:** Add/Replace/Remove Audio → Single or Batch → Remove all audio → verify new `_no_audio.mp4`, unchanged original, and that music-added `_with_audio` outputs can be processed.
4. **No silent behavior:** Clear Selection then attempt Upload; it must refuse. Change metadata/CSV during the session: selection is revalidated immediately before uploads.
5. **Settings/identity:** Existing `%APPDATA%` configuration remains and the launcher displays `v4.3.2` and the installation directory.