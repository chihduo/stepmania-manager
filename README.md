# StepMania Video Manager

Browse `Songs/` and `Songs 2/` together, compare videos and prepare a silent gameplay movie. The app runs locally and opens in your browser. The game executable and the dashboard do not need an update.

## Start on Windows with Ubuntu / WSL2

1. Extract the ZIP into your game folder. Check that `VideoManager/` is beside `Songs/`, with `manager.py` directly inside `VideoManager/`.
2. Use the same Ubuntu environment as your download script. Python 3.10 or later, FFmpeg with libx264, and FFprobe are required. For YouTube, use a recent yt-dlp and Node.js. No pip packages or web framework are required.
3. Double-click **VideoManager/Start-Video-Manager.cmd**. It uses your default WSL distribution. Keep the console open. If the browser does not start automatically, copy the complete local link from the console into Edge or Chrome.
4. Close the browser tab and press **Ctrl+C** in the console to stop the server.

If your default WSL distribution is different, open your Ubuntu terminal in the game folder and run the following commands. The first checks your tools.

```bash
command -v python3 ffmpeg ffprobe yt-dlp node
python3 VideoManager/manager.py
```

For a first look with installation and undo disabled, run `python3 VideoManager/manager.py --read-only`. Search, trim, preview and **Save MP4** still work. The app reads both physical roots even if the second root is not enabled in the game. The game must already be configured to load your additional songs.

## Run from a source checkout

Open a terminal at the root of this repository. Pass the folder containing your song packs to the app. The game source tree is optional.

```bash
python3 manager.py --game "/path/to/StepMania" --read-only
```

Omit `--read-only` to enable confirmed installs and undo. Add `--no-browser` to print the link without opening a browser. For a Windows game folder, use its WSL path, such as `/mnt/d/Games/StepMania`.

## Review a song

- **All songs** shows a tile for every supported song folder. Tiles load as you scroll. Click a tile to inspect its chart and movie files.
- **All fields** searches across song details and filenames. Choose **Song title**, **Artist**, **Song pack**, **Subtitle**, **Song folder**, **Movie filename**, **Audio filename** or **Chart filename** to narrow the search. For example, select **Artist** and enter `Apink` to exclude matches found only in titles or folders.
- Searches ignore case and match all the words you type in any order. Changing the field keeps your query and sidebar filters. **Clear filters** resets the search to **All fields**. In **Each movie** view, a movie filename search shows only the matching files.
- **Each movie** gives every local movie its own tile. This includes alternate movies, video banners and previews. The active choice is labeled separately. Folders without a movie still appear with artwork or a placeholder. Use **Tile size** to adjust the grid.
- **Rescan** after changing packs or movie files outside the app. The catalog and JPEG thumbnails are cached locally. Updating a movie's timestamp or size causes a new thumbnail to be generated.
- For songs with several chart formats, the manager checks SSC before SMA, then SM and legacy formats. A single local movie can be picked automatically by StepMania. A script-generated `mv-bg.mp4` is labeled **Script**. The old script's pack log is displayed when available.
- Click any local movie in the editor to preview or recut it. Alternatively, edit the suggested YouTube query, paste an HTTPS YouTube video link or choose a video file from Windows. The source limit is 1 GiB. Search fetches up to ten candidates and their thumbnails. Only a selected result or pasted URL starts downloading video. Use media you have permission to use.

## Listen to the local song

Drag the song slider to any point and click **Play song**. You can listen before choosing a video, seek during playback, and pause or resume at the same position. With the slider focused, the left and right arrow keys move in 0.1-second steps.

**Downloaded videos play independently.** Start or pause the local song at any point, then scrub the movie and set the cut points without moving the song slider. **Play cut** plays only the video in this mode. This applies to YouTube searches and links, recognized yt-dlp filenames, the older script’s mv-bg movies and downloads identified by the latest install record.

For other videos, turn off **Sync song with cut** to use the same independent controls. With synchronization enabled, seeking the song during **Play cut** also moves the video. If you seek outside the cut, the song continues on its own. Seeking leaves trim points and prepared MP4s unchanged.

## Trim and save

**Start** and **End** are absolute positions in the source movie, in seconds. The initial range begins at zero and ends at the earlier of the source ending and the local song length plus two seconds, rounded down to a tenth. If the audio duration is unknown, the default uses the full source. **Use default** resets the range.

Scrub the source and click **Set here** next to either point, drag the two sliders or enter times in 0.1-second steps. For example, to skip a seven-second intro and keep a 90-second clip, set Start to 7 and End to 97. A warning appears if the video is shorter than the song.

For synchronized playback, **Play cut** approximates beat zero using the song offset. Check the actual start, middle and end in StepMania, especially for remixes and custom timing. The app does not match the audio waveforms or reconstruct a shortened game edit automatically.

**Prepare MP4** creates and verifies a silent H.264, yuv420p, 30 fps movie up to 1920 × 1080. A two-second ending fade is enabled by default and shortened for very short clips. The player switches to the rendered clip. Change either endpoint or reset the range to return to the source. **Save MP4** downloads a copy through the browser.

## Install or undo one song

1. Close StepMania and any tools writing to the same folder. Review the finished clip, destination folder and active chart. The change applies to all difficulties in that song folder.
2. Choose **Install for this song** and confirm. The app saves a backup in `StepMania-Video-Backups/<song ID>/`, copies a new `vm-….mp4` into the song folder, verifies it, then updates the active chart's background reference. Keep the backup folder. Existing movies, inactive charts, audio, notes and `Save/` are left alone.
3. Use **Reload Songs/Courses** in StepMania and check the result. If the old video persists, check Fast Load and the game's static or random background options.
4. To revert, close StepMania, reopen that song and select **Undo last installation**. It restores the chart bytes and removes only the matching managed video. Each earlier installation can be undone in turn. If a chart or managed movie changed externally, the manager stops. Preserve the files and inspect the corresponding JSON manifest and original `.bak` before repairing manually.

Installation is limited to a single unambiguous SM or SSC chart file with resolvable music and a simple background. Timed sequences, multiple layers, unsafe paths and ambiguous charts are protected. Other formats and unsupported cases can still be browsed and exported. This version manages immediate files in each pack/song folder. It does not follow symlinks, resolve all shared or nested assets, edit foreground layers, or perform unattended batch installs.

## Local storage and tests

The server listens only on 127.0.0.1 with a random session URL. Keep that link private. Online searches send your query to YouTube via yt-dlp. Local file selection sends the file to the local server. The app never reads profile statistics or sends them anywhere.

The launcher prints its cache path, normally `~/.cache/stepmania-video/<game ID>/` in WSL. The SQLite index and thumbnails persist. At startup the app removes media scratch files older than seven days or beyond a 3 GiB budget. During editing, allow room for the source, a preview and the rendered file. You can clear the printed cache directory after stopping the app. Backups are separate from this cache.

Run the unit tests from the project directory with `python3 -B -m unittest discover -s tests -v`. They use disposable folders and generated media.

## Develop and package

The application starts in `manager.py`. The song scanner and chart parser are in `catalog.py`. The media pipeline is in `media.py`, and `install.py` handles backups, installation and undo. The browser interface is in `web/`.

From a source checkout, `python3 tools/bundle.py` builds `dist/StepMania-Video-Manager.zip` with the Windows launcher and portable folder layout. No game assets, saved data or development materials go into the ZIP.

Use `python3 tools/browser_smoke.py` for the optional packaged browser test. It needs Node.js and Chrome or Chromium. It generates 4,855 sample folders, exercises both thumbnail views, trims a local movie and checks the file hashes after undo. The default run stays offline. Add `--online` to also test a live YouTube search and a short video download with yt-dlp.

### Project references

The repository includes [the library](docs/screenshots/library.png) and [the editor](docs/screenshots/editor.png) as captured in the first release. The [initial plan](docs/design/plan.md), [interactive mockup](docs/design/mockup.html) and [mockup screenshot](docs/design/mockup.png) describe the earlier design. The [original shell script](legacy/add-mv-backgrounds.sh) documents the existing pack logs and movie names. The app never runs that script.
