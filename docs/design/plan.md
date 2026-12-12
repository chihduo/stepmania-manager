# StepMania Video Manager

## The main decision

Give every **song folder** a review screen. Let the computer find and prepare possible videos. Let the player choose what StepMania will show. The same screen should work for an empty background, a poor automatic match, and a perfectly functional video that deserves an upgrade.

Start with a local browser interface launched by double-clicking a Windows shortcut in the portable game folder. A small Python service in Ubuntu/WSL2 can reuse the existing media tools. No change to the game executable, online dashboard, or play history is needed for the first release.

## What the current setup tells us

- `add-mv-backgrounds.sh` looks for a long enough, moving video. It can drop the artist after three rejected results. A wrong artist, cover, live performance or different mix can pass those tests. The script's `--fix` targets older script output and skips hand-selected movies.
- The December 9 inventory lists 4,855 standard song folders in 47 pack folders. Of these, 1,919 were under `Songs/` and 2,936 under `Songs 2/`. This predates any subsequent moves or cleanup. It contains chart paths, so it cannot tell us how many backgrounds are missing today.
- 1,337 folders contained both `.sm` and `.ssc`. The script takes the first match on disk. The fork checks `.ssc`, then `.sma`, then `.sm` before legacy formats. A perfectly encoded replacement can go unseen if the wrong file is edited.
- The fork reads background changes at song level. A replacement normally affects **every difficulty** for that song folder. A different movie just for Hard would be a separate engine feature. Multiple difficulties or charts with different music need an explicit warning.
- With no scripted background changes, StepMania can automatically use a single recognized movie at beat zero. A video banner can be that one file. Treat this as a potential conflict, and never replace a banner by guessing from its extension.

## What using it would feel like

1. **Open the library.** Both roots appear together with their original paths. Search by pack, title, artist or folder. Browse filters for missing, broken, script-generated, pack-supplied, low-resolution, complex, and already reviewed videos. Keep review status separate from video origin.
2. **Choose a song.** Show its banner, exact folder, active chart file, other chart files, music duration and current video. Explain how the video was chosen. Show a warning when the chart points to a missing file or when two formats disagree.
3. **Compare replacements.** Search with artist, title and mix, type a different query, paste a video URL or choose a local file. Show 5–10 choices with thumbnails, uploader, duration, resolution where known and plain-language match reasons. Always allow a search for a song that already has a video.
4. **Check the actual music.** Play the selection with the song's local audio. Switch between the original and proposed background at the same point in the song. Jump to the start, middle and ending. Adjust the source start time, nudge it by 0.1 seconds and check the ending fade. Show how much source material is available after trimming. Leave the song's own timing and audio alone.
5. **Decide.** Keep the current version, reject a candidate, defer this song, or queue a replacement. Remember both approvals and rejections. A pack search can prepare many suggestions. Only reviewed choices enter the install queue.
6. **Review and apply.** Show the path, chart change, new video, size and backup location for each queued song. Apply with StepMania closed. Show success, failure or conflict for each. Offer undo per song or per batch, and an in-game verification checklist.

### Example of a review

For `Songs/DDR POP/DISCOTHEQUE/`, list both chart files and select `DISCOTHEQUE.ssc` as the expected active one. If the script wrote a movie only into `DISCOTHEQUE.sm`, flag that difference. Let the player preview the existing file, relink it to the active chart without downloading anything, or choose a new one. Leave the separate copies in `Songs 2/` alone.

## Matching and timing

- Preserve the native and transliterated titles and artist names, subtitle, remix names and version tags. Search specific terms first. Offer a separate, clearly labeled broader search. Never silently drop the artist.
- Rank by artist and title agreement, version, uploader, usable duration and quality. Warn about covers, dance practices, lyric videos, still images and live performance versions unless requested. Recognize short game edits of full songs. A longer full MV can be a useful source.
- Fetch metadata first. Retrieve preview media only for selected candidates. Use multiple samples for motion and decode checks. Keep source IDs and media provenance. A failure should show a reason and a retry action.
- In a later pass, compare short audio excerpts from the source and the local song at several positions. Consistent matches suggest a start offset. Conflicting offsets often indicate a cut or rearrangement. Show where the audio agrees and where it diverges. Avoid a single misleading confidence percentage. Require manual review for remixes and discontinuous cuts.
- Distinguish the movie's in-point from the time in the chart when the background starts. Beat zero can differ from audio time zero. Retain existing background start beat, rate, loop and transition for straightforward replacements. Model them in previews or flag unsupported timing. Never change `#OFFSET`, BPMs, stops or notes to line up a movie.

## Installation rules

| What the scan finds | Proposed behavior |
| --- | --- |
| No movie, or a still image alone | Keep the still. Add a uniquely named video and a specific background reference. |
| An earlier `mv-bg.mp4` | Import the generation tag, `mv-backgrounds.log` and any `.mvbak` as clues. Offer to keep, relink, replace or review the prior version. Leave existing backups intact. |
| A single pack movie or an implicitly selected movie | Keep the original movie. Point the active song file at a new uniquely named movie. Use an explicit reference so two movies in the folder are unambiguous. |
| Missing target or unused movie | Check local and shared media paths. Offer relinking a verified file before downloading a new copy. |
| Multiple simultaneous layers, timed sequences, foreground animation or shared references | Explain the sequence, preview what is supported, and keep it read-only in the first release. Later, allow replacing one selected cue while preserving the rest. |
| Ambiguous active chart, unfamiliar format, conflicting roots or unsafe path | Display the reason and keep it read-only until resolved. |

### Reversible edits

- Restrict initial writes to unambiguous `.sm` and `.ssc` songs. Preserve encoding, line endings, comments and every byte outside the intended background change. Insert new SSC song tags before the first chart section. Keep inactive charts intact.
- Use a managed folder outside both song roots for backups, manifests and job history. Back up every file that will be changed. Leave original videos in place. Maintain a record of new, app-owned files. Never modify `Save/`, rename songs or apply a decision to another folder just because the titles agree.
- Stage a silent H.264 MP4 with yuv420p at up to 1080p and 30 fps. Keep aspect ratio, avoid enlarging small sources, and offer a 720p preset. Start with the script's two-second ending fade. Check available space, stream format, expected duration and decode success. Re-parse the staged chart to verify that only its intended background changed.
- Recheck file fingerprints before installation. Put the verified media in place first and switch the chart last using a same-volume replacement. Keep a durable per-song operation log for recovery from interruption. On undo, restore the chart first and remove only unchanged, unreferenced media created by this operation. Stop if the user has edited a file since installation.

## Local architecture

- **Launcher and interface** — A Windows launcher passes the exact game directory to WSL and opens the local browser. Serve only on loopback with a per-session token and origin checks. Keep assets local. Scanning, local previews and undo work offline. Only requested online searches and retrievals contact external services.
- **Catalog** — Python and SQLite, with the database and temporary cache in WSL's local filesystem. Identify each item by physical root plus relative path. Refresh changed files incrementally. Probe videos and generate thumbnails on demand. Do not parse thousands of videos on launch.
- **Media jobs** — Reuse yt-dlp and its JavaScript runtime, FFprobe and FFmpeg through argument lists. Keep search, preview and install separate. Produce browser-friendly previews for legacy AVI and other formats. Use a small, resumable queue with progress, bounded cache, cancel and retry. Keep decode jobs isolated from the interface.
- **Game adapter** — Follow the fork's loading rules in `src/NotesLoader.cpp`, `src/Song.cpp`, `src/NotesLoaderSM.cpp`, `src/NotesLoaderSSC.cpp`, `src/Background.cpp` and `src/BackgroundUtil.cpp`. Distinguish expected behavior from the result of an actual in-game check. Static or random backgrounds and a stale song cache can change what is seen.

## Milestones and acceptance tests

| Stage | Deliverable | Ready when |
| --- | --- | --- |
| 1. Inventory and playback | A read-only library, existing video preview, script log import and issue filters | Both roots scan without changing a song file. A dual-format song, a movie banner, a missing reference and a multi-cue song are identified correctly. |
| 2. One-song replacement | Import a local video, preview it with the song audio, choose timing, show the edit, install and undo on a test copy | A song missing a video and a song with a pack video both play correctly after reloading. Undo restores the original files byte for byte. |
| 3. Search and review | Ranked results, URL import, rejected-result memory and persistent decisions | A wrong-artist result is visible as a mismatch. Search and preview never install anything. |
| 4. Pack work | Incremental scans, background jobs, reviewed batches and recovery | Cancel, low disk space, a locked file, an interrupted encode and a modified chart cannot destroy originals. Restart resumes safely. |
| 5. Optional enhancements | Audio alignment suggestions, multi-cut editing, and cue-by-cue replacement | A remix with inconsistent audio matches gets a warning. Other layers survive an individual cue replacement. |

**First pilot.** Use a small copied set across both roots. Include a generated movie, an original single movie, a missing video, a dual-format song, a banner movie, a remix and an authored sequence. In StepMania use **Reload Songs/Courses** after changes and verify the start, middle, end and live speed changes. Repeat after undo. Keep the full library read-only until the pilot passes.
