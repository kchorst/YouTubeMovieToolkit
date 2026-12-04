# Release Notes v4.3.27

- **Upload quota handling:** estimated quota stops and YouTube quota/upload-limit responses now stop remaining uploads with a warning that distinguishes estimates from server limits and reports confirmed progress. Unconfirmed video attempts remain subject to reconciliation; a video confirmed before a thumbnail quota error remains recorded as uploaded.
- **Dialog and error handling:** important dialogs are raised above the main window on Windows, and upload worker errors retain their details in the log and UI.
- **Audio selection:** browsing for an audio file selects the "Use selected audio for all" mode automatically; audio controls remain unavailable when all audio is removed.

## Release Notes v4.3.26

- **Upload window opens reliably.** The tool now keeps signalling that its window is ready until it is visible, and the launcher waits up to 60 seconds. This fixes "The tool did not signal that its window had opened" when Upload was slow to load.
- **Launcher stays out of the way.** When one tool hands off to another (Create Movie → Local Metadata → Upload), the launcher stays hidden until the last tool closes and no longer allows a duplicate tool to start meanwhile.
- **Batch Metadata for Finished MP4s:** uploaded movies show a green ✔ status and needs-attention rows show amber. The summary reports uploaded and to-do counts. **Review Next Pending (n)** walks through unreviewed AI drafts one after another. **Stage for Upload** closes the window only after Upload is ready.
- **Local Metadata:** the Upload-handoff screen refreshes its Upload button after batch drafts are saved. The unused **Review Source-Folder Batch Drafts** button was removed; use **Batch Metadata for Finished MP4s**.
- **Upload:** Audience, altered-content disclosure and license are remembered from your last upload as defaults. Approval and the exact-upload review are still required each time. **Open Local Metadata / Link MP4** asks before it clears checked movies.
- The Create Movies batch review screen points to the finished-folder batch tool.

## Release Notes v4.3.25

Batch metadata shows a completed-movie progress bar and an animated activity indicator while local AI runs. Film filenames and metadata statuses are shown on separate lines and use the available row width.

## Release Notes v4.3.24

- Browse a folder of finished MP4s from Local Metadata or Upload.
- Generate and save local AI drafts for movies without linked metadata. New batch AI drafts stay pending until reviewed and saved.
- Author or edit one movie at a time, acknowledge individual and batch saves in dialogs, and stage one reviewed MP4 for explicit upload approval.

## v4.3.23 record

- Create Movies — Batch Folders continues with usable media when a selected photo, video, or flipbook fails. The batch log and per-run report identify omitted files, and Batch Review flags affected movies. The next folder still runs if a trip has no usable media.

## v4.3.22 record

- Flipbook preparation checks pathname metadata and open-file metadata independently. This prevents a Windows timestamp difference between those two APIs from rejecting an unchanged source clip. A detected change still blocks the affected trip.

## v4.3.21 record

- Media Prep Analyze lists unreadable video clips and checks the rest of the selection. The streamed GUI shows a warning with the unreadable count.
- Flipbook Apply identifies a selected unreadable clip and retains the requirement to restore or explicitly exclude it before preparing that trip.

## v4.3.20 record

- Media Prep Analyze and Apply use the selected source folder without a second folder prompt. Projects selected by absolute path also work when the configured Pictures folder is unavailable.
- If the terminal input closes after Media Prep finishes, the launcher keeps the operation's exit status.

## v4.3.19 record

- Earlier upload recovery shows the movie and channel in one larger dialog. Users can allow a retry with one button after checking Studio, or record a video they found.

## v4.3.18 record

- Compact upload review keeps declarations near the selected movies and brings missing fields into view.
- Resumable YouTube uploads accept HTTP 308 progress responses without a redirect location.

## v4.3.17 record

## Consolidated remediation in development

This revision addresses the v4.3.16 independent audit across media rendering,
cancellation, output integrity, metadata, upload recovery, live YouTube operations,
and the desktop workflow. It also introduces a fixed customer package inventory,
current release qualification, and genuine HEIF/HEIC decoder references.

See the current `USER_GUIDE.md` for operation and `QA_REPORT.md` for verification
status. The notes below describe earlier versions.

---

# Release Notes — v4.3.16 (corrective Windows acceptance build)

**Priority:** Four hostile-audit release blockers, no unrelated UI polish.

1. **H-01: stale handoffs** — all previous `COT_PROJECT_PATH`, `COT_MOVIE_PATH`, `COT_OUTPUT_DIR`, and batch upload selection are removed before a new explicit handoff. Only verified current paths are passed to the new tool.
2. **H-02: batch/movie/source association** — Batch F and silent Batch B collect exact confirmed `(source folder, MP4)` results. **Next: Review Batch Movies** presents a separate review and explicit approval for every created movie. **Next: Review Approved Movies for Upload** passes only the selected MP4s; no inherited last-item/parent-folder fallback.
3. **H-03: upload history identity** — saved draft CSVs receive immutable `movie_id` values; new successful uploads store the confirmed YouTube ID, movie_id, and exact MP4 path in a v2 log section. Existing legacy log entries remain untouched. Name changes do not bypass confirmed upload history. Legacy name-only records require an explicit **Resolve Legacy History** decision; no automatic guesses.
4. **H-04: duplicate names and MP4 conflicts** — distinct MP4s sharing a trip name can both appear and be uploaded independently. Multiple rows sharing one exact MP4 are flagged per row instead of crashing the entire upload screen. Other valid uploads remain available.

**Analytics compatibility:** The analytics video-ID→trip reverse mapping now reads both legacy name-only entries and v2 movie-ID entries; its newer confirmed uploads continue to show the correct trip label.

**Data safety:** Existing CSV columns and records are migrated atomically, preserving unknown columns and other rows. Upload history is written atomically; a malformed history file fails closed. Editing metadata and reviewing batch results does not alter source media. Authenticated YouTube operations are never part of offline tests.

**QA replacement:** Nine adversarial tests first failed on unmodified v4.3.15. The new dedicated test gate (`tests/`, configured in `pytest.ini`) replaces the earlier 211-test default gate. Historical tests are retained under `tests_legacy/` and are NOT the release criterion. The new suite covers real upload-loop selection under stubs, migration, duplicate identities, legacy reconciliation, batch approval and navigation. Simulated GUI walkthroughs are separate and explicitly not native Windows.

---

# Release Notes — v4.3.15 (Windows acceptance build)

## Local metadata and upload handoff rework

- **Separate Source Folder from Finished MP4:** both local metadata screens now show an unambiguous folder picker and MP4 file picker with appropriate starting directories and labels.
- **Draft-link recovery in Upload:** displays saved local drafts excluded from the ready list, gives a reason, and exposes **Choose MP4 / Edit** to attach and approve a finished MP4 directly. The list refreshes after saving; upload is never automatic.
- **Safe re-link:** replacing a different saved MP4 link requires explicit confirmation; duplicate MP4 links to two drafts are rejected. Original movie files and photos are never changed by metadata editing.
- **Local AI visibility:** model availability check, factual notes, video-specific instructions, exact prompt preview, and optional AI generation. Manual editing always remains available; AI never auto-saves or uploads.
- **Responsive editing:** the local metadata/AI contents scroll while Save and Close remain pinned. A successful local save produces a visible inline result instead of a routine blocking popup.
- **Clear diagnostics:** 0 READY explains missing CSV, unlinked MP4, missing title, or already-uploaded records instead of displaying an empty panel.
- **Safeguards maintained:** exact MP4 selection, explicit visibility and YouTube upload declarations, review checkbox, upload confirmation, saved CSV conflict detection, Settings/auth in per-user storage.

**Offline QA:** 211 Python tests passed, 1 optional real-HEIF test skipped; clickable UI simulation passed at 1120×650, 1366×768 and 1920×1080. The independently extracted ZIP passed the same 211 tests, with 1 HEIF skip; see QA_REPORT.md.

**Verification scope:** Automated regression tests, an interactive Tk stand-in for the exact unlinked-draft-to-upload flow at three screen sizes, and tests against a cleanly extracted ZIP. Native Windows CustomTkinter dialogs, real local-model responses, authenticated YouTube uploads and HEIF remain outside offline verification.

---

# Release Notes — v4.3.14 (Windows acceptance build)

## v4.3.14 — Playlist membership, metadata search, and non-modal details

- **Existing playlists visible with videos:** All Videos rows show confirmed memberships by playlist name. They say **checking…** until fetched and explicitly mark partial/failed lookups; refresh follows a completed membership operation. Playlist names come from IDs and the actual authenticated channel's playlists.
- **Metadata-aware search:** **Search title, description, tags or ID** now searches the returned YouTube `videos.list(part=snippet,status)` fields for *every uploaded video*, including full description and tags; case-insensitive combined search respects existing sort/visibility controls.
- **Prominent Copy All:** Select source playlist, choose destination, click **Copy All Videos To Destination (Keep Source)**. Duplicate membership is skipped; source and other playlists are never removed. Existing advanced Copy Selected / Move commands remain separate.
- **In-place Details:** **Show Details** expands a scrollable read-only results panel below the status message. **Hide Details** closes the panel. No Details window is sent behind the main screen.
- **Status lifecycle:** Background playlist membership refresh does not overwrite a completed action's success/failure summary.
- **Regression + docs:** Added real API-mock tests for description/tags search, membership indexing and failures, Central Asia → Circumnavigation copy-idempotence, and label/handler/docs checks. Added a clickable Tk stand-in test of Copy All, Details and viewport fit. The actual Windows CustomTkinter and authenticated YouTube APIs remain Windows acceptance testing, not offline-verified.

---

# Release Notes — v4.3.13 (Windows acceptance build)

## v4.3.13 changes — Playlist Manager and user-visible results

- Added separate **All Videos** and **Manage Playlists** modes with explicit context, full channel enumeration, visibility/date information, search, sorting and multi-selection.
- Assign any selection of channel videos to one or multiple playlists by ID in a single batch. Add never moves/removes source memberships; duplicates skipped and individual failures captured.
- Playlist members appear only in Manage Playlists. Clicking a playlist loads its members; **Add Videos to this Playlist** opens the full channel library with that destination selected.
- Existing copy/move/remove operations retained under advanced controls; destructive membership operations request confirmation and never delete the underlying YouTube video.
- Added prominent, non-modal start/completion/failure/partial-success messages and per-video details. Improved persistent status text for movie creation, metadata, audio changes, and uploads; removed routine upload/audio completion pop-ups.
- Updated version identifiers, documentation, tests and packaged QA scripts.

**Limitations:** Runtime verification on this host uses Python/API simulations and a Linux Tk stand-in; native Windows CustomTkinter rendering, real OAuth/YouTube mutations and your local LLM require user acceptance testing. Tests are reported in `QA_REPORT.md`. No changes have been pushed to GitHub.

---

# Release Notes — v4.3.12 (acceptance build)

**Full installation; requires Windows acceptance.** New version identity `4.3.12` in the launcher, windows, VERSION and current documentation. No GitHub publication included.

## v4.3.12 corrections

- Labeled search/filter field (title, ID, visibility), Clear and visible sort options; removed 75-video cap. Video rows get dividers, alternating backgrounds and left-aligned wrapped titles, with selections updated without list rebuilding.
- Live YouTube save now shows a **persistent inline outcome** and **row status**. An accepted update with delayed tag read-back is not reported as a failed save; verification warnings do not block YouTube Studio. Added **Refresh Selected Video** to check again without submitting another update.
- Read-back compares only user-edited fields; tag comparison tolerates order, case and repeated tags. New edits after a save remain marked as edits, not erased. Title/visibility in the list update after accepted saves.
- Added **Paid promotion** to the live editor's YouTube Settings, the upload declarations and the Launcher's default-upload Settings. API uses `paidProductPlacementDetails.hasPaidProductPlacement` as Google documents. Undeclared live values remain distinguishable from explicit No.
- Existing saved metadata, OAuth credentials, local-LLM style/examples, local and batch workflows and playlist management remain in the full distribution.

## Qualification limits

Python regression suite, API-request mocks, simulated Tk layout and interaction workflows, and extracted ZIP checks are reported in `QA_REPORT.md`. Real YouTube upload/paid-promotion permissions, native Windows CustomTkinter scaling, FFmpeg on your machine, and actual model responses remain Windows acceptance checks. No claim that they were exercised here. Do not overwrite a working old installation; install into a new folder and keep the old version available.

---

# YouTube Video Toolkit — Release Notes

## v4.3.11 — Metadata acceptance and Playlist Manager usability

- **Live YouTube saves:** Compare only fields the user changed; send status-field updates only for edited status fields. Retry read-back up to three times for eventual consistency. An accepted YouTube update is no longer mislabeled as a failed save when unrelated/normalized settings differ or read-back is unavailable; incomplete verification names mismatched fields and retains editor text. API rejections remain errors.
- **AI scope:** Clear video-specific factual notes and custom instructions on video switch, refresh, and deletion. Preserve saved Settings voice/style/examples. Long video titles are left-aligned and wrapped with privacy/date on a separate line; keyboard navigation remains available.
- **Local LLM:** Accept plain labelled output, Markdown-labelled output, and JSON metadata; use one bounded retry for malformed responses or transient transport failures (not incorrect HTTP 4xx configuration). Local source/MP4 and live-video generation now share the same parser/retry logic. Prompt asks for concise distinctive, grounded writing without inventing details. AI never auto-saves.
- **Playlist Manager:** Replaced the large vertically-scrolling form with a two-pane browser (playlists left, members right). Choosing a playlist immediately loads member videos, with count, filtering, multi-select, Watch, destination operations, and direct URL entry visible. Rapid changes invalidate stale responses. Suggestions/CSV workflows remain available in a separate advanced window.
- **QA:** Added regression tests for specific acceptance findings and Xvfb/Tk stand-in playlist/button geometry, stale filter isolation and rapid-selection workflows. **184 automated tests pass; 1 optional HEIF runtime test skips.** All-screen, live editor and playlist simulations pass at 1366×768 and 1920×1080 virtual display sizes; independently extracted ZIP passes the release gate. The remaining native Windows/CustomTkinter, live Google API, user's LLM and HEIF decoder tests are clearly marked unverified.
- **Delivery:** A single full v4.3.11 ZIP for new-folder extraction; per-user configurations/OAuth credentials and original photos/videos remain untouched.

---

## v4.3.10 — Local AI and metadata workflow reliability repair

- Fixed a likely Windows `[Errno 22] Invalid argument` cause: `youtube_meta.py` no longer initializes `pyreadline3` or console stdin during GUI imports; terminal completion is lazy and optional. Windows stdout initialization is guarded.
- The live **Preview Prompt** and **Generate AI Draft** buttons load saved model settings without importing the terminal metadata generator. Preview makes no model request; generation requests a local model draft only. Model/HTTP/parse errors retain manual fields and emit full tracebacks to `launcher_log.txt` instead of universally blaming a stopped server.
- The local MP4/source-folder draft editor now uses the same console-free LLM request, including saved voice/style, existing title/description/tags and factual notes. A standalone MP4 without a separate source folder can be edited or drafted. Cancelled/stale local AI responses cannot overwrite a newer draft; GUI widget edits occur on the UI thread.
- Shared validation enforces title 1–100, description ≤5,000 and tags within YouTube's 500-character budget before local CSV save, live save, AI acceptance, batch CSV write, and video upload. Invalid input is reported, not silently truncated. Existing unrelated CSV rows are preserved by atomic writes.
- Live update preserves unrelated YouTube status/snippet data, requires explicit confirmation, requests live metadata back for verification, and now surfaces specific API errors in the GUI. No automatic YouTube saves occur from AI generation.
- Offline regression tests cover console-free import, local API messages, Settings voice and factual notes, invalid model responses, validation, CSV draft isolation, MP4-only draft, live metadata preservation and API failure reporting.
- Deliver as one full fresh-install ZIP. Local credentials, settings and media are excluded. **Native Windows CustomTkinter, the user's actual LLM/server, and authenticated YouTube updates still require Windows user acceptance.**

---

## v4.3.9 — Complete installation: all-window hostile UI/UX audit

- Re-ran step-by-step user walkthroughs for single movie, backlog, media exclusion, local metadata, optional local AI, selected-only upload, audio edits, existing YouTube edits, playlists, and analytics/admin.
- Adapted main launcher, Create Movie, Audio, Settings, Admin, media/batch pickers, batch review, and thresholds dialogs to reduced display sizes. The threshold form scrolls independently while Save/Close remain visible; action controls are kept accessible.
- Added **Settings → Test Local LLM Response** to verify an actual short model response rather than merely discovering installed models, without touching local drafts or YouTube.
- Moved existing-playlist browsing above optional advanced playlist suggestions. Reconciled `README.md`, `USER_GUIDE.md`, `README_SETUP.txt`, and supplemental guides with the current screen labels and first-use order.
- Created expanded hostile UI/UX audit, emulated all-screen walkthrough and new automated regression cases. This is a full new-folder ZIP, never an overlay patch.
- **Limit:** Tk stand-in tests are not native Windows/CustomTkinter, genuine HEIF decoding, user-specific LLM, or authenticated YouTube acceptance tests.

---


## v4.3.8 — Complete release: Live editor two-pane repair

- Replaced the problematic one-column scrolling live editor with **side-by-side video selection and metadata editor**.
- Added clearly named tabs for **Edit Metadata**, **AI Draft (Optional)** and **YouTube Settings**. Selecting a video shows editable title/description immediately.
- **Generate AI Draft — Review Before Saving** now sits directly beside the factual notes and instructions. **Preview Prompt** explicitly does not generate. The AI controls stay reachable, including on smaller screens, and accepted drafts return to the visible editor without publishing.
- Cleared old metadata when changing or refreshing video selections; no misleading previous-video text remains while loading.
- Preserved readably-confirmed permanent deletion, dirty-field protection, selected-video YouTube Save and re-fetch, fixed footer, existing playlist and local workflows.
- Updated README, User Guide, QA report and hostile UI/UX audit, with a complete new-folder ZIP. No overlay patches.
- QA: offline Python regressions and interactive Tk stand-in geometry checks cover 530/560/660/740px form sizes and AI-draft transfer. Native Windows CustomTkinter, authenticated YouTube and the user's real local model remain unverified.

---

## Previous release v4.3.7 (historical)

# YouTube Video Toolkit v4.3.7 — Release notes

## v4.3.7 — Consolidated full release after hostile UI/UX walkthrough audit

- Bring the **manual Title, Description, Tags and YouTube settings fields before optional AI notes**, and auto-scroll to them on video selection.
- Provide fixed-footer **2. Edit Metadata** and **3a. AI Notes / Prompt** jump controls, **3b. Optional AI Rewrite** (draft only), and **4. Review & Save to YouTube** (explicit verified live update).
- Replace tiny deletion text dialogs with **large 16–21pt CustomTkinter confirmations**, scrollable content, fixed visible Cancel/Continue, and exact-video-ID match required to enable the destructive continuation. Keep ownership check and final irreversible confirmation.
- For local LLM requests, use validated OpenAI-compatible endpoints, bypass OS HTTP proxy for loopback servers (including model-discovery requests), show actionable Windows socket/HTTP/response errors, and preserve manual unsaved fields when AI fails. No automatic upload.
- Retain all v4.3.6 functionality and v4.3.5 media/playlist changes. Release a complete clean-install package; no overlay patches.
- Cap shared tool windows to the available screen height; place **Review / Exclude** before Create Movie; disallow changing exclusions during an active render.
- Cap the Local Metadata draft window, keep Save and Close in a two-row footer, and warn before discarding unsaved metadata on close, reload or movie switch.
- Audit create → play → local metadata → upload, audio change → play, and existing live video → manual/optional AI edit → verified save or separately protected permanent delete. Include new workflow regression tests and a hostile audit document.
- **Not asserted verified:** native Windows CustomTkinter at nondefault DPI, connection to the user's real local model/server, or authenticated YouTube save/delete; require real-world acceptance on Windows.

---

## Previous release v4.3.6 (historical)

## v4.3.6 — Live editor pinned actions, usable workflow and video deletion

- Resize the live metadata window to fit Windows screen height and put always-visible actions in a persistent footer. Scroll only the content form; hide the redundant log panel in this screen.
- Numbered first-time pathway: select video → optionally enter factual notes/style and run local AI draft → review/edit metadata → explicitly Review & Save. The preview shows the exact combined local-LLM prompt without sending it. The configured Settings Voice Style now actually feeds the live editor's AI rewrite request.
- Add **Delete Video Permanently…** as a distinct, protected, irreversible YouTube action: video ownership check, exact YouTube ID typed, two confirmation questions, accurate API acceptance/error feedback, no local media deletion.
- Keep Watch, Studio, Up/Down list navigation, the local-vs-live separation, unsaved-change warning, disabled Stop during submitted saves/deletes, and all other v4.3.5 workflows.
- Modified-files-only overlay for v4.3.5 (not a fresh installation). Close app and back up its folder before overlay. No settings or credentials bundled. Windows rendering and real Google API deletion were NOT tested on the user's account.

---

## Previous v4.3.5 — Closing images, playlist membership, and keyboard review

- **Ending image (`final.*`):** Put exactly one file named `final.jpg`, `final.jpeg`, `final.png`, `final.webp`, `final.heic`, or `final.heif` (case-insensitive) in a trip's source folder or a normal subfolder. **Create Movie — Single Folder** and **Create Movies — Batch Folders** now include that image **exactly once, last**, after all chronological photos and video/flipbook clips. The usual **final hold + fade** settings apply. Two different `final.*` files in one trip are an error, not a random selection. An explicitly excluded `final.*` is never forced back into the movie. For HEIF use the genuine `.heif` or `.heic` extension; renaming a HEIF file to `.jpg` is not conversion. The decoder now also recognizes common HEIF signatures when the extension was mistakenly renamed.
- **YouTube thumbnail:** A separate `thumbnail.jpg` is the preferred standard thumbnail, and never automatically enters the movie. Other supported `thumbnail.*` stills are accepted as sources; the uploader converts HEIF/HEIC/WebP to a temporary JPEG without changing originals. If no thumbnail is supplied, the designated `final.*` image may be used as the metadata thumbnail fallback. YouTube may reject a thumbnail even if the video upload succeeds; the video ID remains the authoritative upload confirmation.
- **Settings paths on Windows:** Filesystem fields (Source Folder, optional Output Folder, Audio, FFmpeg/FFprobe, OAuth files, Audio Prep) display Windows-native backslashes such as `C:\Users\...`. URLs and local LLM endpoints remain URLs with forward slashes; code and web addresses are not rewritten.
- **YouTube Metadata — Review / Edit Live:** With focus outside title/description/tags editing fields, press **Up/Down** to select the preceding/next visible YouTube video and fetch its current description. Normal cursor movement inside editing fields is unaffected. Moving away from unsaved changes asks for confirmation before discarding them. **Watch on YouTube** remains available.
- **Playlist Manager:** Select an existing playlist by **title and unique YouTube playlist ID**, click **View Selected Playlist**, inspect its current videos and **Watch** any entry. Or **Browse Channel Videos**, then choose specific entries or **Select All Loaded**. **Add Selected to Destination**, **Copy Selected**, **Copy All**, **Move Selected**, **Move All**, and **Remove Selected** work on confirmed membership IDs; an individual YouTube video URL/ID can also be added directly. The video list has filtering for large playlists. Copy keeps the source; move adds and verifies destination membership before removing the source. Removing membership never deletes the YouTube video. Duplicates are skipped, changes require confirmation, and progress/cancellation/errors are reported per video. **Stop** is gray when idle and requests cancellation between API operations when active.

**Verification boundaries:** source tests and packaged ZIP checks were run offline; native Windows GUI, real user HEIF samples, and authenticated YouTube membership mutations must still be acceptance-tested on Windows. No real playlists or YouTube videos were modified during this release process.

---

# Historical release notes — v4.3.4

## v4.3.4 — Full workflow QA and safety improvements

- **Next and Back:** Next waits for the replacement window to display before closing the current screen. If launch fails, the current screen stays open. Back focuses an existing launcher for this installation instead of spawning duplicates.
- **YouTube upload:** Next, Back, and the window close control are blocked during transfer; Stop requests a chunk-boundary halt and waits for an actual result. Choose **Play Selected Movie** to preview the exactly one checked local MP4 before upload. Uploads never proceed merely because CSV rows exist.
- **Media selection:** **Review / Exclude Photos and Videos** shows an image thumbnail (HEIF/HEIC supported when the decoder is installed) or **Play Selected Video**. Batch Folders offers a trip-by-trip review selector. Everything is included by default. Excluded source media is not moved or deleted: the app writes a selection list under `<Source Folder>/.cot/show_exclude.txt` automatically. You never manually move photos to `.cot`.
- **YouTube Metadata — Review / Edit Live:** **Watch on YouTube**, **Open in YouTube Studio**, and **Stop Waiting** are separate. Stop Waiting ignores late fetch/AI results; it **cannot** cancel an already-submitted save, so Stop is disabled during live saves. Save continues to re-fetch and verify metadata.
- **Playlist Manager:** Displayed playlist choices include YouTube's unique playlist ID, preventing duplicate names from selecting the wrong playlist. New playlist visibility can be selected. Suggested channel videos have **Watch** links. Stop Scan stops between YouTube API pages, not mid-request.
- **Analytics:** Result status distinguishes success, failed, and stopped. Stop Analytics acts between API requests and does not replace the previous CSV when stopped. Leaderboard display is short and noncancellable.
- **Add / Replace / Remove Audio:** Single movie previews remain; batch mode offers a specific input movie to preview and a chooser for individual finished outputs. Every processing Stop is gray when idle and active only while stoppable work is running.

**Verification boundaries:** automated tests and ZIP checks on this Linux environment do not equal native Windows visual acceptance, genuine HEIF decoding on the user's computer, or live YouTube API acceptance. Those remain user-side checks; the specific features above were checked in code and targeted regression tests.


## 4.3.3 — Audio workflow clarity and completion verification

- Added **Play Selected Movie** (before audio modification) and **Play New Movie** / **Open Output Folder** (after a successful output) in the Add / Replace / Remove Audio screen.
- The **Stop** button is neutral gray and disabled while idle; it becomes red/enabled only during processing. Completed operations show a distinct status instead of a permanently red Stop control.
- Audio completion now displays a result dialog with exact output path and created/skipped/failed counts; partial and failed operations are explicitly identified.
- The audio renderer now also verifies FFmpeg actually produced a nonempty MP4 before reporting success.
- Added isolated audio UI status tests and real FFmpeg sound-mux smoke testing. Existing user settings and originals remain unchanged.
- Native Windows GUI layout and system player integration still require user acceptance; the automated release gate checks package contents and Python behavior.

## Historical release notes

# YouTube Video Toolkit v4.3.2 — Release notes

## 4.3.2 — UI review and upload safety

- Modal local review dialog stays above the caller; saves display a confirmation and saved CSV path.
- Upload GUI requires explicit audience, realistic altered/synthetic disclosure, license, and visibility, with optional embedding/public stats switches.
- The uploader now returns verified YouTube IDs and links, reports rejected/unconfirmed uploads, bounds retries, and warns if successful upload history could not be persisted.
- Replaced the ineffective terminal-only live metadata entry with a searchable, interactive YouTube video list, live edit form, optional local LLM rewrite, confirmation before saving, and re-fetch verification.
- Multiple authenticated channels require explicit selection instead of silently choosing the first.
- Updated README and USER_GUIDE; new regression tests cover disclosure forwarding and confirmation.
- Native Windows GUI and real live YouTube API verification remain acceptance checks. The test environment cannot import CustomTkinter or authenticate to the user's channel.

## 4.3.1 — Documentation and release-identity synchronization

- Synchronized `README.md`, `USER_GUIDE.md`, and `README_SETUP.txt` with the **actual v4.3.0 implementation**, retaining the same functional code and existing settings behavior.
- Corrected the **REVIEW & CHANGE** audio action labels: **Add / Replace / Remove Audio — One Movie** and **Add / Replace / Remove Audio — Batch Movies**.
- Documented the exact Create, Metadata, Upload, YouTube Live, and batch-review menu paths and approval steps in a single current-version guide.
- Updated the authoritative `VERSION`, setup instructions, QA documentation, and workflow audit to v4.3.1. Historical release notes below are retained for reference, not as current version labels.
- No media, upload, LLM, or YouTube processing behavior was changed in this documentation-only patch release.
- QA: **84 passed, 1 skipped** in the source tree and extracted ZIP; package gate passed. Native Windows GUI, real HEIF decoding on the user's computer, and YouTube account tests remain outside this environment.

---

## Historical release notes

# YouTube Video Toolkit v4.3.0 — Release notes

## 4.3.0 — User workflow safety and completeness

- **Uploading:** Upload screen now shows eligible local MP4s with saved titles. None are uploaded without an explicit selection, a review acknowledgement, visibility selection and a final confirmation listing the exact filenames. The backend validates the selected file paths again against the CSV; duplicate pending movie entries and duplicate trip-name mappings fail closed. Dry-run and advanced command-line upload paths remain available.
- **Privacy:** Each selected upload receives the requested Private, Unlisted or Public visibility. Draft CSV values are not silently overwritten during selection.
- **Backlog:** New **Review Batch Movies & Metadata** screen under Advanced lists each trip folder, including trips with no existing draft. It opens the established editable local-draft editor per item, can play existing finished movies, and carries selected MP4s to upload. It skips hidden working folders and does not treat raw camera clips as completed movies.
- **Audio:** Add / Replace / Remove Audio supports creating new silent copies in single or batch mode, including videos that already have added audio. Source files are not overwritten; errors and output paths are displayed.
- **Documentation at 4.3.0:** README, User Guide, release QA and VERSION were originally shipped at 4.3.0; later corrections are described above.
- **Compatibility:** The app retains the media pipeline, local LLM, HEIF/HEIC decoding, settings storage, authentication integration, and live metadata functions from v4.2.2.

## Verification boundaries

The automated suite and real local FFmpeg media tests execute offline. Native Windows CustomTkinter rendering, actual camera HEIF decoding and authenticated YouTube uploads must be checked on the user's machine. This ZIP contains no account credentials or per-user settings.

---

# YouTube Video Toolkit v4.2.2 — Release notes

## 4.2.2 — Metadata UI cleanup

- The Metadata screen now distinguishes **Create Local Metadata** from **Review / Edit Saved Metadata**; both use the same draft editor, without duplicate buttons.
- **YouTube Metadata — Review / Edit Live** is a separate launcher action, not an option inside the local draft screen.
- Legacy batch generation, interactive generators and thumbnail refresh are retained under **Show Batch / Advanced Tools**; batch auto-save still requires confirmation.
- The **Next: Upload to YouTube** action is disabled until a matching saved title and a real MP4 exist.
- The Source Folder and optional finished MP4 are visible, with browse controls; existing settings remain in per-user storage.
- Create Movie and local draft editor button text, README, User Guide, and automated tests have been aligned.

## 4.2.1 — Version and installation identity

- Fixed the launcher hardcoded to display v4.1 after installing v4.2.
- The `VERSION` file is the sole application-version source for the launcher and all tool windows.
- Main launcher footer shows the exact running installation directory, with a **Copy Build Info** control.
- Different extracted installations no longer silently foreground one another on launch.
- README, User Guide, setup instructions, and release checks now require consistent version labels.

## What changed since v4.1

- **Play Finished Movie** is directly accessible in Create Movie once an MP4 has been produced successfully. A click opens the finished MP4 in the system video player.
- **Review-first single-trip metadata:** the default button is **Create Local Metadata**, which opens the editable review window. Manual text or an optional local-LLM suggestion is not saved until **Save Local Metadata** is selected. Upload remains separate.
- **Honest batch labeling:** advanced automatic batch mode is explicitly **Generate Batch Metadata (auto-save)** and asks for confirmation, preserving existing batch functionality without making it the default single-trip workflow.
- **Precise folder handoff:** after Create Movie, the metadata draft reviewer and Next Step use the exact rendered trip folder, including a selected subfolder, rather than the holding folder. The editor shows the active Source Folder.
- **Docs:** README and USER_GUIDE describe the actual button labels, playback, manual drafts, regeneration, review, approval, and YouTube live edits.

## Retained from v4.1

- Mixed still-photo and flipbook encoding with chronological sorting and consistent FFmpeg timestamps; HEIF/HEIC decoder support and installer.
- Guarded Create Movie startup and Media Prep handoff, crash logs, original-media protection, optional music, and persistent user settings.

## Verification limits

The offline suite validates code paths and FFmpeg samples on Linux. Native Windows GUI behavior, live YouTube account interactions, the user's camera HEIF files, and local LLM availability require acceptance testing on the user's PC. v4.2 distribution intentionally excludes credentials and per-user settings.
