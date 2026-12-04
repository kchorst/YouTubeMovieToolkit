# YouTube Video Toolkit User Guide v4.3.26

See `README_SETUP.txt` for Windows installation. The launcher title shows the running version and **Running from:** identifies the installation. Use **Settings** for source/output folders, FFmpeg/FFprobe, optional local AI and YouTube connection settings. **Save and Close** applies the changes.

## Make and inspect a movie

1. Open **Create Movie — Single Folder** and choose the trip folder containing the original photos and clips. **Output Folder** chooses the movie destination. Leave it blank to save beside the source.
2. Use **Review / Exclude Photos and Videos** to inspect the trip and select media. Use **Exclude Selected** or **Include Selected** and click **Save Selections**. All media starts included. The choice is recorded in `.cot/show_exclude.json`; the original files stay in place.
3. Set **Include flipbooks (optional)** and **Add music (optional)** as desired, then choose **Create Movie**. **Stop (when running)** cancels an active render. Check the per-job result and reported output path before continuing. If the result reports incomplete input, review the named item or output problem before trying again.
4. Click **Play Finished Movie** to check the actual MP4. The timeline includes chronological stills and clips, with any included closing image last. Use only one supported `final.jpg`, `final.jpeg`, `final.png`, `final.webp`, `final.heic` or `final.heif` per trip. A separate `thumbnail.*` is for the YouTube thumbnail.
5. Click **Next: Local Metadata** or **Create / Edit Local Metadata** to label the movie.

For preparation before rendering, open **Prepare & Review Images / Clips**. Run **Analyze**, review its findings, and use **Enable Apply** and **Apply** to proceed. **Review / Exclude Media** is available for choosing items individually. If flipbook analysis reports unreadable clips, check the log for their paths. Restore the clips or exclude them from the source folder you plan to render before applying.

### Batch folders

When a selected photo, video, or flipbook cannot be used, the batch logs its
filename and continues with the other media in that folder. Check **Review
Batch Movies** for movies with skipped media and the batch log for details.
A folder with no usable media is reported as failed, and the batch continues
to the next folder. Original files and saved exclusions stay in place.

1. Open **Create Movies — Batch Folders**. Select the parent containing separate trip folders. Review exclusions for each trip and confirm render options.
2. Click **Create Movie**, then inspect the per-trip outcomes. Use **Next: Review Batch Movies** for completed items. Each row shows the trip source and the exact finished MP4.
3. For a movie you want to upload, click **Review / Edit Metadata**, confirm the source and MP4 in the editor and click **Save Local Metadata**. Check **Approve this movie for upload review** after saving.
4. Choose **Next: Review Approved Movies for Upload**. Review the selected rows and upload declarations before the final confirmation.

## Change the audio of an existing movie

Open **Add / Replace / Remove Audio — One Movie** or **Add / Replace / Remove Audio — Batch Movies**. Select the movie or batch folder and choose **Replace/add selected audio**, **Mix with existing movie audio**, or **Remove all audio**. Click **Add / Replace Movie Audio**, or **Remove Music / Audio** in removal mode. **Play New Movie** opens the completed output when available. The original MP4 is preserved. Review the intended MP4 link again if the edited output will be uploaded.

## Create and save local metadata

1. Open **Local Metadata — Create / Edit**, or follow the Create Movie handoff. **Browse Source Folder** opens a folder picker. **Browse Finished MP4** chooses a completed MP4. A local draft can start with only the source folder, or a standalone completed MP4.
2. Choose **Create / Edit Local Metadata**. Verify the selected trip and movie, then enter **Title**, **Description** and **Tags (comma separated)**. The title limit is 100 characters. The description limit is 5,000 characters. Tags must fit the displayed budget.
3. Click **Save Local Metadata** and read the confirmation. A provisional draft can be saved before the movie exists. To send it to Upload, link the finished MP4 and save again. **Next: Upload to YouTube** opens the separate upload screen after a valid saved link.
4. If Upload shows **SAVED DRAFTS NOT READY**, read the reason for the affected row. **Choose MP4 / Edit** lets you select the finished movie and save its metadata association. If the link points to a different file, confirm any change before approving the new file for upload.

### Batch metadata for finished MP4s

1. From **Local Metadata — Create / Edit**, click **Batch Metadata for Finished MP4s — Browse Folder**. You can also start in **Upload to YouTube → Browse Finished Movies Folder**.
2. Choose the folder that directly contains the finished MP4s. Each file appears with its metadata and upload status. Already uploaded movies show a green ✔ status, and rows needing review or a fix show amber, so the remaining work stands out. The summary line counts uploaded and to-do movies. If you open the folder from Upload, the upload list also filters to that folder. **Show All Saved Movies** clears the filter.
3. Click **Generate AI Metadata for Missing Drafts** to generate and save local drafts for every movie without linked metadata. Set up your local model in Settings first. The batch result dialog reports saved, skipped, failed and unprocessed movies. Existing linked drafts are preserved.
4. Open **Review / Edit** on an AI draft, or **Author Metadata** to write a draft yourself. Review one movie at a time. **Review Next Pending (n)** opens the next unreviewed AI draft and continues to the next one after each save; **Decline / Cancel** stops the sequence. **Save Local Metadata** confirms the save in a dialog. **Decline / Cancel** leaves the saved draft as it was and discards any unsaved edits after confirmation. New batch AI drafts require this review save before they become eligible for upload.
5. On the approved movie, click **Stage for Upload**. This checks that movie only in Upload. The batch window closes once Upload has opened; if Upload cannot open, the window stays so you keep your place. Review visibility and the upload declarations before approving the exact upload.

This finished-folder tool is also the place to review batch metadata for movies created elsewhere. The advanced **Generate Batch Metadata** mode saves drafts from source folders without per-video approval; review those drafts in this tool.

### Optional local AI

Start an OpenAI-compatible local model server. In **Settings**, choose **1. Use Local LLM (optional AI)**, enter the endpoint or choose **Find**, select a model and click **Test Local LLM Response**. Choose **Save and Close** after checking the result. Use **2. Manual only (no AI)** to keep the local draft workflow entirely manual.

In the local editor, enter factual notes and any video-specific instructions before **Preview AI Prompt** or **Generate AI Draft (Optional)**. The model uses the notes, not the footage. Review and correct the generated title, description and tags before **Save Local Metadata**. **Stop AI** disconnects the request and preserves the draft fields. The model server can continue its own calculation after the disconnect.

## Upload the exact reviewed movie

1. Open **Upload to YouTube**. Check only the intended ready MP4 rows. Use **Play Selected Movie** with one movie selected if needed.
2. Set the target visibility (**Private**, **Unlisted** or **Public**) and verify the audience, paid promotion, altered-content disclosure and license. Audience, disclosure and license start as your choices from the last upload (they start blank the first time); confirm them for this movie. Visibility and paid promotion are not remembered. A description written with AI does not by itself determine whether the uploaded *video* contains realistic synthetic media.
3. Check **I reviewed the selected movies, metadata, and upload settings.** Use **Dry run: show exact selected uploads, without contacting YouTube** for an offline review.
4. Choose **Upload Selected Movies**. In **Review Exact YouTube Uploads**, inspect the intended channel, each exact movie and its final settings. Click **Approve Exact Uploads** when ready.
5. Wait for the status or a confirmed YouTube ID. **Stop Upload** requests a stop. A write already sent to YouTube can remain unresolved. Click **Check Earlier Upload** to see which movie and channel to check in YouTube Studio → Content. Choose **Video is missing — allow retry** if you checked that channel and the movie is absent. Choose **I found the video** if it is present, then enter its video ID. Choose **Cancel** if you are unsure. **Next: Manage Live** opens the separate posted-video editor. **Open Local Metadata / Link MP4** returns to Local Metadata and closes Upload; if movies are checked it asks first, because checked movies, visibility and approval are cleared.

If the estimated quota safety limit stops an upload, or YouTube reports a daily quota or upload limit, a warning dialog appears. It shows confirmed progress; check the upload log and resolve any unconfirmed attempt before retrying. The toolkit's local quota is only an estimate. YouTube API quota normally resets at midnight Pacific time; channel upload limits may differ.

If a tool reports that its window did not open, wait for it to finish loading and try again; the launcher allows up to 60 seconds. While a tool hands off to the next (for example Create Movie to Local Metadata to Upload) the launcher stays hidden and reappears when the last tool closes.

A row marked **Legacy upload history needs confirmation** needs a different review. Compare the exact movie with the existing record in YouTube Studio and use **Resolve Legacy History**. Use **Cancel** if you cannot establish whether the older record is the same movie. If several drafts reference the exact same MP4, fix the affected links before uploading. Distinct MP4s can have the same trip display name.

## Edit a video already on YouTube

Open **YouTube Metadata — Review / Edit Live**. Use **Search / filter videos**, **Sort by**, and **Refresh My YouTube Videos** to find the intended upload. Select it. Up/Down navigates the video list when the focus is outside a text editor; in a text field it moves the caret.

Review and edit **Title**, **Description** and **Tags** in **Edit Metadata**. Optionally use **AI Draft (Optional)** for a suggestion. **Preview Prompt (does not generate)** shows the request, and **Generate AI Draft — Review Before Saving** calls your model. Any suggestion stays in the editor until you explicitly save. Confirm reporting settings, including **Paid promotion / sponsorship**, in **YouTube Settings** when relevant.

Choose **4. Review & Save to YouTube**, confirm the selected video and changed values, and check the result. **Saved ✓** indicates that read-back matched. An accepted result awaiting verification can be checked in **Open in YouTube Studio** or with **Refresh Selected Video**. Save again only for an intentional new change.

**Delete Video Permanently…** is separate and irreversible. It requires checking ownership and typing the exact video ID.

## Manage playlists

- **1. All Videos — assign to playlists** lists channel videos. Use **Search title, description, tags or ID**, select the intended videos, then check one or more playlists. Click **Add Selected Videos to Checked Playlists**. Existing memberships are skipped. Review complete and incomplete membership states separately.
- **2. Manage Playlists — view members** shows each playlist and its members. **Add Videos to this Playlist** opens the video list with that destination selected. Use **Rename Selected Playlist** to update the selected playlist's name.
- Choose the destination and click **Copy All Videos To Destination (Keep Source)** to copy all memberships. **Advanced: Copy / Move…** includes selected-item actions. Move verifies the destination membership before removing the source membership.
- **Remove Selected Membership** removes the selected items from the current playlist. The uploaded videos remain on YouTube. Read the result and **Show Details** before retrying an interrupted action.

## Analytics and recovery

Open **Analytics → Pull Analytics (all videos)** to request channel statistics. **Show Leaderboard** opens the saved successful results. **Stop Analytics** requests cancellation. An incomplete new pull leaves previous successful results available.

If a tool closes while opening or reports a failure, record its name, the version and **Running from:** path, and the diagnostic location shown in the launcher. Review logs or **Admin** before retrying a render or any action that may already have reached YouTube. Use a different destination or close a player holding the file if Windows reports a file lock.
