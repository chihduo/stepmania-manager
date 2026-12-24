# StepMania Video Manager

Browse `Songs/` and `Songs 2/` together, edit steps and timing in SMEditor, watch Footnotes dance your charts, compare videos and prepare a silent gameplay movie. The app runs locally and opens in your browser. The game executable and the dashboard do not need an update.

## Start on Windows with Ubuntu / WSL2

1. [Download StepMania Video Manager](https://github.com/chihduo/stepmania-manager/releases/latest/download/StepMania-Video-Manager.zip) and extract the ZIP into your game folder. Check that `VideoManager/` is beside `Songs/`, with `manager.py` directly inside `VideoManager/`.
2. Use the same Ubuntu environment as your download script. Python 3.10 or later, FFmpeg with libx264, and FFprobe are required. For YouTube, use a recent yt-dlp and Node.js. No pip packages or web framework are required.
3. Double-click **VideoManager/Start-Video-Manager.cmd**. It uses your default WSL distribution. Keep the console open. If the browser does not start automatically, copy the complete local link from the console into Edge or Chrome.
4. Close the browser tab and press **Ctrl+C** in the console to stop the server.

## Start directly from WSL

Open Ubuntu in the game folder and run the Bash launcher. Keep the terminal open while you use StepMania Studio. Press **Ctrl+C** to stop it.

```bash
bash VideoManager/Start-Video-Manager.sh
```

You can also call the script by its full path from any directory. It looks for `Songs/` or `Songs 2/` above the manager folder. Use `--game "/mnt/d/Games/StepMania"` to choose a different game folder, or `--no-browser` to print the link without opening it. Run with `--help` for all options.

Both shortcuts use the same installed version. If **Check update…** added the script under `VideoManager/versions/<version>/`, you can run it there or copy just `Start-Video-Manager.sh` beside `Start-Video-Manager.cmd`.

For older installations without the Bash launcher, you can check your tools and start Python directly from the game folder.

```bash
command -v python3 ffmpeg ffprobe yt-dlp node
python3 VideoManager/manager.py
```

For a first look with chart saves, video installation and undo disabled, run `python3 VideoManager/manager.py --read-only`. Search, trim, preview and **Save MP4** still work. The app reads both physical roots even if the second root is not enabled in the game. The game must already be configured to load your additional songs.

## Update the Windows manager

**First installation of the updater.** If your manager has no **Check update…** button, stop its server with **Ctrl+C**, close the old tab and extract the full updater-enabled package into the game folder once. Replace the files in `VideoManager/` and double-click **Start-Video-Manager.cmd**.

1. Click **Check update…** beside **Rescan**. Hover over the button to see your installed version. The manager contacts GitHub for updates only when you click. It downloads a newer stable release, checks its size and SHA-256 digest against GitHub’s metadata, and verifies the files before offering it. Read-only sessions report availability without downloading.
2. Select **What's new** to review the release notes. Finish edits, saves, renders and installations in every open tab. Keep the launcher running. Click **Refresh now** or press **F5** in the library to switch the interface and Python server together at the same private address. Refresh any other tabs before using them again.
3. If the new manager fails to start, the launcher restores the previous working version. If the network is unavailable, keep using the installed version and try again later. Closing the launcher before activating an update keeps the current version. Click **Check update…** again when you are ready.

When you apply an update, Studio reuses the saved library without checking every song folder again. If the saved library is missing, incomplete or incompatible with the new version, Studio scans both song folders. Starting Studio from the launcher still checks for changes in the background. Use **Rescan** to pick up files you added, removed or changed outside Studio during a session.

Updates are stored in `VideoManager/versions/`. The launcher records the active and previous versions in `VideoManager/current.json` and preserves the original installation. Your songs, profiles, backups, and footing preferences stay in place. As with any page reload, save or export unfinished work first.

## Run from a source checkout

Open a terminal at the root of this repository. Pass the folder containing your song packs to the app. The game source tree is optional.

```bash
python3 manager.py --game "/path/to/StepMania" --read-only
```

Omit `--read-only` to enable chart saves, video installations and undo. Add `--no-browser` to print the link without opening a browser. For a Windows game folder, use its WSL path, such as `/mnt/d/Games/StepMania`.

## Review a song

Click the circled **i** beside the song window’s tabs to open help for **Video editor**, **Charts & dance** or **Edit charts**. Leave it open as you switch tabs to see the matching instructions. Press **Esc** to close help and keep the song open. The tips work offline.

- **All songs** shows a tile for every supported song folder. Tiles load as you scroll. Click the thumbnail or song details to open **Video editor**, use **Charts & dance** to preview steps or choose **Edit charts** to open SMEditor.
- **All fields** searches across song details and filenames. Choose **Song title**, **Artist**, **Song pack**, **Subtitle**, **Song folder**, **Movie filename**, **Audio filename** or **Chart filename** to narrow the search. For example, select **Artist** and enter `Apink` to exclude matches found only in titles or folders.
- Searches ignore case and match all the words you type in any order. Changing the field keeps your query and sidebar filters. **Clear filters** resets the search to **All fields**. In **Each movie** view, a movie filename search shows only the matching files.
- Select **Export only** under **Backgrounds** to list songs that the library scan has flagged for a video installation problem. Hover over a tile for the reason. **Needs attention** also includes missing or unlinked movies that you may be able to replace.
- **Each movie** gives every local movie its own tile. This includes alternate movies, video banners and previews. The active choice is labeled separately. Folders without a movie still appear with artwork or a placeholder. Use **Tile size** to adjust the grid.
- The first launch with this cache scans both song folders. On later launches you can search, preview and edit the saved library while **Checking for changes…** runs. New packs, removed songs and external edits appear when the check finishes. Your search, scroll position and open editor stay in place. If a song changed while it was open, reopen it to use the latest files.
- Use **Rescan** after making changes outside the app during a session. The manager checks both roots again while you browse. Saving a chart, installing a video or using undo updates that song immediately. JPEG thumbnails are reused until the source file changes.
- For songs with several chart formats, the manager checks SSC before SMA, then SM and legacy formats. A single local movie can be picked automatically by StepMania. A script-generated `mv-bg.mp4` is labeled **Script**. The old script's pack log is displayed when available.
- **Current background** shows each local video's last modified date and time in your browser's time zone. Reopen the editor to refresh these timestamps.
- Click a local movie to preview or recut it, or choose a video file from Windows. The source limit is 1 GiB. Use media you have permission to use.
- The button switches between **Search** for keywords and **Load** for a YouTube link as you type or paste. Pasting a link replaces the suggested song name. Press **Enter** or click **Load** to download that video for editing. You can use a watch, Shorts, live, embed or `youtu.be` link, with or without `https://`. A video link that includes a playlist loads only that video.
- **Search** shows up to ten YouTube candidates at a time. Scroll to the bottom of the list and click **Load more** to append the next batch. Earlier videos stay in place and duplicates are skipped. Edit the query and press **Search** to start a fresh list. Neither action changes your selected video or trim points.
- Click **▶** on a result to stream it with its original audio in the editor. Select another **▶** to compare videos. If playback does not start, press Play inside the player. If embedding is unavailable, **Open on YouTube** opens the current video in a new tab.
- **Back to editor** returns to your paused movie and local song at their previous positions. Your trim points, sync setting and prepared MP4 stay intact. Click a result’s thumbnail or title to download it for editing.
- Each YouTube result shows the **download resolution** and frame rate when available. Hover over the result for the pixel dimensions. If YouTube offers a higher resolution, it appears alongside the download quality. The manager still downloads up to 1080p.
- You can select a result while **Checking quality…** is visible. The manager looks up format metadata in the background and remembers successful checks during the session. **Quality unavailable** means the lookup failed. You can still select the video or repeat the search to retry.

## Edit charts with SMEditor

Choose **Edit charts** on a song tile or in the song window. The full-window editor loads locally when you open it. It needs WebGL. You can edit a working copy in read-only mode, but saving and undoing a save are disabled.

1. Pick the source file, layout and difficulty in the first dropdown. **Charts & dance** and **Edit charts** share this selection. When previewing a Pump chart on a DDR pad, you edit the original Pump steps.
2. Use the number keys to place or remove notes. Use **Edit Timing** to adjust the offset, BPM or timing events. The editor uses the selected chart’s music when available.
3. Press **Ctrl+S** or choose the save button. Review the destination and the changed fields. Shared timing changes can affect other difficulties in that file. Close StepMania before confirming a change to your song folder.
4. Open **Charts & dance** to see the saved steps, watch the dancer or run **Check sync**. No rescan is needed. Returning to the video editor keeps the trim points. Prepare any previously rendered cut again before installation.

### Where edits go

Studio opens **SSC, SMA, SM and DWI** files. Every chart save produces SSC. Previewing a song or opening its editor leaves the files untouched.

| Button | What happens |
| --- | --- |
| **Save chart** | Updates the selected chart in an existing SSC. Other difficulties and unrelated fields stay in place. |
| **Save as SSC** | Creates a complete SSC beside the active SMA, SM or DWI. For example, editing one difficulty in `Dance.dwi` creates `Dance.ssc` with all the original difficulties and the requested edit. The original file stays unchanged. StepMania loads the SSC first. |
| **Download SSC** | Exports a complete SSC through the browser when editing an alternate file or when the destination conflicts with another chart. Keep this download outside the song folder. The active song stays unchanged. |

To add a difficulty, select an unused **Difficulty** for that layout, adjust **Meter** and choose **Save as new**. The SSC contains both the original and the edited difficulty. Save shared timing changes separately before copying. For a download, use **Download as new**.

Studio edits Dance Single, Solo and Double charts and Pump Single and Double charts. It preserves other layouts, including DWI Couple, when converting the whole song. The editor supports steps, difficulty, meter, offset, BPM, stops, delays, time signatures, warps, fakes, scrolls, speeds, tick counts and combos. The editor keeps the timing scope of each chart. Conversion translates DWI jumps, holds, tempo changes, freezes and millisecond gaps, and interprets SMA row positions and split timing. Formatting and comments can change in the new file. Studio rejects ambiguous charts and unsupported edits.

Each confirmed save to the song folder backs up the original file in `StepMania-Video-Backups/<song ID>/`. **Undo save** restores a previous SSC edit. Undoing the initial conversion removes the generated SSC and returns to the original chart. Studio checks both files first and stops if either changed externally. Undo chart saves and video installations in reverse order, even after a restart. Separate browser downloads do not change the song or its undo history.

## Preview charts and footwork

Click **Charts & dance** on any song tile, including in **Each movie** view. The preview opens directly and the movie loads only if you switch to **Video editor**. You can also reach the preview from the editor’s **Charts & dance** tab. Select a chart and difficulty, then press **Play**. The arrows and the 3D Footnotes dancer follow the selected chart’s local music. Preview works offline, including in read-only mode, and does not change any song or profile files.

- **Charts & dance** opens paused at **0:00.0** each time, including when you return from **Video editor**. Drag the timeline to inspect any passage, or click **First step** to jump to one second before the first playable note when possible.
- **Skin** changes the scrolling notes and the markings under the dancer without interrupting playback. The preview uses **StepMania** artwork from your game’s `NoteSkins/` folder by default. If those images are missing or incompatible, **SMEditor** supplies SM4 for Dance and Fiesta for Pump. Choose **Simple** for the original shapes. Your choice lasts until you reload the page.
- Check **Claps** beside **First step** to hear StepMania’s clap on taps, lifts and the start of holds or rolls. A jump gets one clap. The checkbox starts off and keeps your choice across songs until you reload the page. It also works when the song audio is missing.
- Choose **Speed** from 0.5× to 1.25×. Changing speed or switching charts keeps your place in the song.
- Drag the dancer to rotate the camera. Use the mouse wheel to zoom and **Reset view** to return to the original angle. Blue marks the left foot and gold marks the right. A small shadow under each raised shoe fades away as the foot lands.
- Choose **Video editor** to resume editing. Switching views pauses playback. The preview has its own timeline and leaves your video, trim points and editor song position alone.

The preview reads SSC, SMA, SM and DWI files, including alternate files in the same folder. Dance Solo charts, including DWI #SOLO, use six columns in StepMania order (← ↖ ↓ ↑ ↗ →). It uses the chart offset, BPM changes, stops, delays, warps and fake regions. Arrows scroll at a constant speed. Visual modifiers, keysound playback and legacy negative BPM tricks are outside this preview.

Footnotes plans the steps when you select a chart. You can review the arrows during planning. If Footnotes cannot find a two-foot route, **Pad only** lights up the panels as you play or seek. This lets you review charts that require five or more panels at once. The arrows and timing stay intact. If the local music is missing, the preview still runs and optional claps follow the chart. Footnotes shows one suggested way to play a chart and may flag moves that exceed its speed limit.

### Check whether taps follow the music

Choose **Check sync** beside **Claps** to compare the selected chart with accents in its local recording. You can run it while playing or paused. The check uses the same tap times as Claps, including the current PIU or DDR layout. Jumps count once. The result is an estimate at normal speed, independent of the preview speed.

- **Early** means the taps come before the musical accents. **Late** means they come after. An estimated difference of 20 ms or less counts as close.
- **Start**, **Middle** and **End** show estimates for sections with enough evidence. Click one to jump to a sample passage. Turn on **Claps** and listen. Different offsets can indicate drift or a timing change.
- **No clear timing match** means the audio or chart gives too little evidence for a reliable estimate. A repeating rhythm can fit several offsets, and some charts deliberately follow a melody or offbeat accents.

The check needs music and at least eight distinct tap rows. It looks for shifts up to about 160 ms in either direction. It runs locally, leaves all files unchanged and cannot measure hardware latency or player input. Select **Check sync** again to close the report.

### Preview a Pump chart on a DDR pad

In **Charts & dance**, select a **Pump Single** or **Pump Double** chart. Choose **DDR Single** for four panels or **DDR Double** for eight. **Original PIU** brings back the five- or ten-panel chart. Switch while playing or paused to compare the same passage. The arrows and Footnotes dancer use the selected layout together. Your choice carries across Pump difficulties until you close the song.

The manager uses StepMania’s AutoGen rules for the selected chart. It keeps the original timing, including stops and tempo changes. AutoGen can omit notes when lanes are occupied or a jump spans too much of a double pad. The preview shows how many notes it omitted. The difficulty and meter in the chart list describe the original chart.

This is a preview only. The manager leaves the song files and game settings unchanged.

### Choose the dancer’s footing

In **Charts & dance**, change **Footing** or **Speed** while playing or paused. Footnotes replans the steps and updates the fast step count at the selected speed. The new plan picks up at the current position and keeps your camera angle.

When a new arrow overlaps an ending hold and would require a third panel, the foot taking the step can leave its hold up to **200 ms early**. Other holds stay pressed. The dancer keeps even a short hold for at least half its duration. For example, a 125 ms overlap at 1× lasts 250 ms at 0.5×, so the slower preview may require pressing two panels with one foot. The chart and its hold lengths stay unchanged.

| Footing | How the dancer moves |
| --- | --- |
| Minimal effort (default) | Favors short, low-speed steps while facing the screen. |
| Free style | Adds turns on Dance Single when they can reduce fast steps. |
| Natural | Alternates feet more often and gives less weight to travel distance. |
| Alternating | Favors switching feet even in slow passages. |

Open **Move preferences** to control side-to-side swings and crossed feet on Dance charts. **Style default** avoids the move when routes tie on fast steps. **Allow** leaves the choice to the style. **Exclude** rules the move out. **Two panels with one foot** applies to Dance and Pump. This version follows Footnotes and excludes these heel-and-toe presses by default. Select **Allow** for the previous behavior.

**Apply** saves move preferences. Style changes save immediately. **Restore defaults** resets the three move choices when you apply. If an excluded move is required, the preview identifies the first affected beat. The music and arrows can continue. Choose **Show affected beat** to pause there or **Allow for this song** to make an exception across difficulties until you close the song. **Use saved moves** clears the exception early.

## Listen to the local song

The four buttons beside the song slider work in pairs. The music notes control the song, and the scissors control the video cut. Hover over a button to see its action. **Play** and **Pause** keep your place. **Replay song** starts at the beginning of the local audio, and **Replay cut** starts at the selected trim point.

You can listen before choosing a video. Drag the song slider to seek, or focus it and use the left and right arrow keys to move in 0.1-second steps.

**Sync video and song** sits beside the fade option and starts checked each time you open the editor. It works with local movies, YouTube downloads and prepared MP4s. **Play song** starts at the song slider and brings the video along when that position falls within the cut. The video’s own play button also starts the song. If you seek the song outside the cut, it continues on its own.

Uncheck **Sync video and song** to listen and scrub the video independently while finding cut points. Your choice stays in effect while you compare videos or switch tabs for this song. The checkbox is disabled when local song audio is unavailable. While YouTube is streaming, Studio pauses local playback and hides these controls. Sync and seeking leave trim points and prepared MP4s unchanged.

## Set when the background plays

In **Video editor**, use **Video starts** below the song slider to choose when the first frame of the cut appears in the song. Drag the song slider and click **Set here**, type a time in song seconds, or enter a chart beat. The two fields stay linked using the song offset and tempo. Times snap to a StepMania note row. Negative seconds start the video before the audio. **Reset** restores the saved start and loop settings.

Check **Loop** beside **Sync video and song** to repeat the cut while the song continues. Uncheck it to play the movie once. With sync enabled, **Play song** lets you check a delayed start and **Play cut** jumps to the movie. A later timed image still takes over at its original beat. To avoid a fade on each repetition of a prepared clip, uncheck **Fade out over the last 2 s** before preparing it.

For an existing background, keep the default trim and choose **Save playback**. Studio backs up the chart and leaves the movie file untouched. **Undo playback changes** restores the previous chart. For a replacement, choose the start and loop settings before installing. You can change them after **Prepare MP4** without encoding again. These settings belong to the SM, SMA or SSC chart and apply to every difficulty. **Save MP4** exports only the cut. DWI uses a fixed start at beat zero and plays once.

## Trim and save

**Start** and **End** are absolute positions in the source movie, in seconds. The initial range begins at zero and ends at the earlier of the source ending and the local song length plus two seconds, rounded down to a tenth. If the audio duration is unknown, the default uses the full source. **Use default** resets the range.

Scrub the source and click **Set here** next to either point, drag the two sliders or enter times in 0.1-second steps. For example, to skip a seven-second intro and keep a 90-second clip, set Start to 7 and End to 97. A warning appears if the video is shorter than the song.

For synchronized playback, **Play cut** uses the song offset. Studio accounts for movies that start before beat zero and for movies that follow a timed image. A delayed start uses the chart’s tempo changes, stops, delays and warps. If Studio cannot read the song timing, only the beat field is available and the preview timing is approximate. Check the actual start, middle and end in StepMania, especially for remixes and custom timing. The app does not match the audio waveforms or reconstruct a shortened game edit automatically.

**Prepare MP4** creates and verifies a silent H.264, yuv420p, 30 fps movie up to 1920 × 1080. A two-second ending fade is enabled by default and shortened for very short clips. The player switches to the rendered clip. Change either endpoint or reset the range to return to the source. **Save MP4** downloads a copy named `Artist - Title.mp4` or `Title.mp4` when the artist is missing. For matching names, Studio adds the pack name in brackets. Within one pack, it also uses the song folder or a number if the folder names look identical. Hover over the link to see the filename. Studio keeps non-Latin text and replaces characters that Windows disallows.

## Install or undo one song

When you open **Video editor**, Studio checks the current song files and tests the proposed background change in memory. If installation is blocked, **Export only** explains why before you encode. You can still use **Prepare for export** and **Save MP4**. Studio checks the files again before writing. A change on disk or insufficient space can still prevent installation.

1. Close StepMania and any tools writing to the song folder. Check the song folder and active chart.
2. Choose how to install the background for every difficulty.
   - **Whole local video** — Pick a file with **Choose a local video** or select a movie under **Current background**. Click **Install full video** to keep the entire video at its original quality and frame rate. This skips the suggested trim and fade. Studio checks the file and removes any audio without re-encoding the video. The shortcut supports H.264 video in yuv420p up to 1920 × 1080. **Use default** brings it back after a custom trim.
   - **Edited clip, other formats or YouTube** — Set the range and fade, click **Prepare MP4**, review the result and click **Install for this song**. If installation is disabled, the panel explains why. **Save MP4** still downloads the prepared clip.
3. Use **Reload Songs/Courses** in StepMania. If the old video persists, check Fast Load and the game's static or random background options.
4. To revert, close StepMania, reopen the song, choose **Undo last installation** and confirm. You can undo earlier installations in turn.

For **SM, SMA and SSC**, Studio backs up the active chart, verifies a new `vm-….mp4` in the song folder and updates the background reference. Studio can replace a single normal-speed background or one movie in a sequence of timed images. It keeps the original start and loop settings unless you edit them. A movie cannot cross or overlap an adjacent timed image. Images, transitions and original media stay in place. **Undo last installation** restores the chart and removes the managed video.

When a chart uses the same movie at several beats, Studio replaces every reference to that movie together. Each cue keeps its original timing, loop setting and transition. The preview follows the first cue and the playback settings are locked for that sequence. Native SMA video changes keep the SMA file format and all per-difficulty timing. A comma inside a local movie name is recognized when the complete filename matches a file in the song folder.

If the chart uses StepMania’s **Centered** effect, Studio keeps it when you replace the movie or adjust its start. StepMania centers the video at its original size and loops it. Turning off **Loop** changes the effect to **StretchNoLoop**, which can scale or crop the video. Studio shows this change before you install or save.

For **DWI**, StepMania plays the only movie in the song folder from beat zero. Studio leaves the `.dwi` file untouched. If one background movie is present, Studio verifies the new cut before moving the old movie into the backup folder. Undo restores that movie under its original name. Folders with multiple movies or a suspected video banner or preview are protected.

Keep `StepMania-Video-Backups/<song ID>/`. If a file has changed since installation, preserve the files and the backup before troubleshooting. Installation requires an unambiguous active chart and local music. Studio protects sequences with different movies or only images, overlapping cues, extra layers, custom effects, unsafe paths and ambiguous charts. **Charts & dance** can still preview the steps in those songs. It leaves other charts, audio, notes and `Save/` alone. It works with files directly inside the song folder and does not follow symlinks.

## Local storage and tests

The server listens only on 127.0.0.1 with a random session URL. Keep that link private. Online searches send your query to YouTube via yt-dlp. Clicking **▶** loads the selected video in YouTube’s privacy-enhanced player. The player request shares the local server address and port as its referrer and omits the private session path. Local file selection sends the file to the local server. The app never reads profile statistics or sends them anywhere.

The launcher prints its cache path, normally `~/.cache/stepmania-video/<game ID>/` in WSL. The library snapshot and per-song index share `library.sqlite`. If the database is damaged, stop the manager and move just `library.sqlite` out of that directory. The next launch rebuilds the catalog while keeping thumbnails and the footing preferences in `footing.json`. Clearing the entire cache resets your footing choices. At startup the app removes media scratch files older than seven days or beyond a 3 GiB budget. During editing, allow room for the source, a preview and the rendered file. You can clear the printed cache directory after stopping the app. Backups are separate from this cache.

Run the unit tests from the project directory with `python3 -B -m unittest discover -s tests -v`. They use disposable folders and generated media.

## Develop and package

The Windows shortcut starts `launcher.py` through WSL. Running `manager.py` directly uses the same launcher. It owns the loopback socket and passes it to one version of the Python server at a time. Each fresh launch gets a new private URL. The song scanner is in `catalog.py`. The preview reads steps on demand in `steps.py`. The media pipeline is in `media.py`, and `install.py` handles backups, installation and undo. The browser interface is in `web/`.

From a source checkout, `python3 tools/bundle.py` builds `dist/StepMania-Video-Manager.zip` with the Windows launcher and portable folder layout. The ZIP includes the offline SMEditor and Footnotes runtimes and their license notices. Song packs, saved data and development materials stay out of the ZIP.

Use `python3 tools/browser_smoke.py --source` to test the checkout directly. Omit `--source` to build and test the portable ZIP. It needs Node.js and Chrome or Chromium. It generates 4,855 sample folders and opens a cached song while a refresh is paused. It also checks that a removed song disappears, exercises both thumbnail views, previews real Footnotes poses and silent charts, trims a local movie and checks the file hashes after undo. The default run stays offline. Add `--online` to also test a live YouTube search and a short video download with yt-dlp.

### Version numbering

Use `MAJOR.MINOR.PATCH` in `release.json`. Choose the next number from the latest published release. The examples below all start at `1.0.0`.

| Change | When to use it | Example | Next version |
| --- | --- | --- | --- |
| Patch | Bug fixes, performance improvements and small conveniences in an existing task | Add a link to open each YouTube result in a new tab | `1.0.1` |
| Minor | A new capability that works with existing installations | Add batch video trimming | `1.1.0` |
| Major | A breaking change or a redesign that requires users to change how they work | Require a new installation because of a launcher protocol change | `2.0.0` |

Use one version for all commits in a release. Choose the highest applicable level, increase that number by one, and reset all numbers to its right to zero. For example, a new feature plus three fixes takes `1.4.7` to `1.5.0`. Documentation and test changes alone need no version increase.

The separate `launcher` field tracks protocol compatibility. Change it only when the existing launcher can no longer run the new manager.

### Publishing an update

The updater uses [GitHub's latest stable release](https://docs.github.com/en/rest/releases/releases#get-the-latest-release) for `chihduo/stepmania-manager`. The [asset digest](https://docs.github.com/en/rest/releases/assets) must match the download. The public repository is the trusted publisher. The client requires no GitHub credentials.

Set the release version using the rule above. Push the reviewed changes and manually run **Actions → Publish manager release → Run workflow** on the release branch. The workflow tests, builds, and publishes the `StepMania-Video-Manager.zip` asset under the corresponding `vX.Y.Z` tag. Ordinary pushes do not trigger a build. For a manual release, attach the same output of `tools/bundle.py` to a stable GitHub Release and mark it latest.

The bootstrap and its protocol remain in the original folder. A breaking launcher change needs a fresh full installation and a new protocol number. Stop the launcher and rename `current.json` to `current.json.bak` if you need to return to the bundled version manually. Keep `versions/` for recovery.

Run `python3 -B tools/update_smoke.py` to exercise the real launcher with a temporary game and staged test releases. It simulates GitHub offline, tests the refresh button and F5, and verifies restart and rollback after a deliberately failed startup. This check requires Chrome or Chromium, Node.js and FFmpeg.

The [sync check](docs/screenshots/sync.png) uses a separate browser worker. It finds rapid increases in spectral energy, compares their times with the scheduled chart rows and checks whether several offsets explain the same accents. The preview retains accent times for the most recently checked recording so you can compare difficulties. Run the signal tests with `node --test tests/sync.test.mjs`.

The preview uses an unmodified copy of StepMania’s [GameplayAssist clap.ogg](https://github.com/chihduo/stepmania/blob/599108fe90bc83d7490349ef02399f793c54b3e9/Themes/_fallback/Sounds/GameplayAssist%20clap.ogg) at web/clap.ogg. The StepMania license notice is in web/footnotes/StepMania-LICENSE.txt.

### SMEditor integration

[Editor screenshot](docs/screenshots/smeditor.png) · [Library shortcuts](docs/screenshots/chart-shortcuts.png)

`web/chart-editor.js` gives the local frame a virtual SSC with a single difficulty and optional audio. `chartedit.py` checks the source revision, validates note data and timing, and patches the selected fields in the SSC. For a legacy file, `legacy.py` first converts every difficulty into a single in-memory SSC. The chart preview and editor use the same source keys. Tests include changing an 80 ms offset, checking sync, copying a Pump chart and restoring original hashes.

The checked-in runtime comes from [SMEditor bff17f0](https://github.com/tillvit/smeditor/tree/bff17f0839109acd5dbcbe6f2febca7002f3f20c). Its license and dependency notices are under `web/smeditor/`, with the Assistant font notice in `web/Assistant-OFL.txt`. To rebuild the editor, use Node.js 22.23 or compatible and a separate checkout of that revision.

```bash
git clone https://github.com/tillvit/smeditor.git ../smeditor
git -C ../smeditor checkout --detach bff17f0839109acd5dbcbe6f2febca7002f3f20c
npm --prefix ../smeditor ci --ignore-scripts --no-audit --no-fund
python3 -B tools/smeditor/build.py ../smeditor
```

The build uses a temporary source copy and writes the browser assets and file manifest to `web/smeditor/`. It omits the remote file picker, site analytics and service worker. The local manager serves the runtime under its own session URL.

### Footnotes integration

See the [Pump to DDR preview](docs/screenshots/autogen.png) and [move preferences](docs/screenshots/moves.png). The browser runs one worker per footing plan. It uses the same timing conversions as the note field. A new plan replaces the previous worker without restarting audio. If the browser declines the bitmap renderer, a 2D canvas displays the same frames.

The [Dance preview](docs/screenshots/charts.png) uses the installed StepMania skin. The [Pump preview](docs/screenshots/fiesta.png) shows SMEditor’s Fiesta skin. The manager reads only the expected PNG sheets for the default skins. It draws animations from the chart clock without executing game Lua. If you rebuild SMEditor, run the browser check to verify the asset names in `web/noteskin.js`.

The Pump preview adapts the lane assignment and reach checks in [StepMania’s NoteDataUtil.cpp](https://github.com/chihduo/stepmania/blob/599108fe90bc83d7490349ef02399f793c54b3e9/src/NoteDataUtil.cpp). The server sends two column maps with each Pump chart. The browser can switch layouts without fetching the chart again.

The adapter in tools/footnotes/ derives from [StepMania’s Footnotes runtime](https://github.com/chihduo/stepmania/tree/599108fe90bc83d7490349ef02399f793c54b3e9/Utils/Footnotes). The bundle uses [Footnotes 2d7f60c](https://github.com/chihduo/footnotes/tree/2d7f60cfd7f9981556392f6f055e78e77564ccbf) and Three.js 0.187.0. The head and hands use the CC0 MakeHuman base mesh. License notices are in web/footnotes/.

The checked-in worker runs offline. To regenerate it, use Node.js 22.12 or later and a Footnotes checkout at the revision above with its dependencies installed by `npm ci`. Run these commands from the manager repository.

~~~sh
node tools/footnotes/build.mjs /path/to/stepmania-dance-bot
node --test tests/footnotes.test.mjs
~~~

The tests cover planner styles, excluded moves, ground contact and shadow rendering. Check the adjacent licenses when updating upstream dependencies.

### Project references

The repository includes [the library](docs/screenshots/library.png) and [the editor](docs/screenshots/editor.png) as captured in the first release. The [initial plan](docs/design/plan.md), [interactive mockup](docs/design/mockup.html) and [mockup screenshot](docs/design/mockup.png) describe the earlier design. The [original shell script](legacy/add-mv-backgrounds.sh) documents the existing pack logs and movie names. The app never runs that script.
