"""Media inspection, browser proxies, thumbnails and silent StepMania exports."""
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
from urllib.parse import parse_qs, urlsplit

from catalog import digest, suffix, MOVIES

# Do not let a chart, playlist or uploaded file redirect ffmpeg to the network.
INPUT = ["-protocol_whitelist", "file", "-threads", "2"]
FF = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-filter_threads", "2"]
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
YOUTUBE_FORMAT = "bv[height<=1080]/b[height<=1080]"
SEARCH_PAGE_SIZE = 10
# Metadata checks must leave the media slots available for playback and downloads.
QUALITY_SLOTS = threading.BoundedSemaphore(3)
MAX_FILE = 1024 ** 3
SLOTS = threading.BoundedSemaphore(3)
ENCODES = threading.BoundedSemaphore(1)
LOCKS = [threading.Lock() for _ in range(61)]


def run(args, timeout=60):
    try:
        result = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL,
                                timeout=timeout, text=True, errors="replace")
    except FileNotFoundError as exc:
        raise ValueError(f"{args[0]} is missing. Install it in the same environment as Python.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"{args[0]} took too long. Try a different source or retry.") from exc
    if result.returncode:
        message = result.stderr.strip() or "The file could not be processed."
        raise ValueError(f"{args[0]} failed. {message[-550:]}")
    return result.stdout


def probe(file):
    data = json.loads(run(["ffprobe", "-v", "error", *INPUT, "-print_format", "json",
                           "-show_entries", ("stream=codec_name,codec_type,width,height,pix_fmt,duration:"
                            "stream_disposition=attached_pic:format=duration,format_name:format_tags=major_brand"),
                           file], timeout=20))
    streams = data.get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video"), {})
    fmt = data.get("format", {})
    seconds = float(video.get("duration") or fmt.get("duration") or 0)
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Could not determine media length.")
    return dict(duration=seconds, width=video.get("width"), height=video.get("height"),
                codec=video.get("codec_name"), pix=video.get("pix_fmt"), format=fmt.get("format_name"),
                audio=any(s["codec_type"] == "audio" for s in streams),
                attached=bool(video.get("disposition", {}).get("attached_pic")),
                single_stream=len(streams) == 1, brand=fmt.get("tags", {}).get("major_brand", ""))


def local_mode(meta):
    """Keep compatible H.264 frames at the original frame rate and resolution."""
    if (meta["codec"] != "h264" or meta["pix"] != "yuv420p" or meta["attached"]
            or not 0 < (meta["width"] or 0) <= 1920 or not 0 < (meta["height"] or 0) <= 1080):
        return None
    if ("mp4" in meta["format"] and meta["brand"].lower().startswith(("iso", "mp4", "avc1"))
            and meta["single_stream"] and not meta["audio"]):
        return "copy"
    return "remux"


def identity(file):
    info = file.stat()
    return digest((str(file), info.st_size, info.st_mtime_ns, info.st_ctime_ns))


def video_id(url):
    parsed = urlsplit(url.strip())
    if parsed.scheme == "https" and parsed.hostname in ("youtube.com", "www.youtube.com",
                                                        "m.youtube.com", "music.youtube.com", "youtu.be"):
        if parsed.hostname == "youtu.be":
            key = parsed.path.strip("/")
        elif parsed.path.startswith(("/shorts/", "/embed/", "/live/")):
            key = parsed.path.split("/")[2]
        else:
            key = parse_qs(parsed.query).get("v", [""])[0]
        if VIDEO_ID.fullmatch(key):
            return key
    raise ValueError("Paste a link to a single YouTube video. Channel and playlist links need a video ID.")


def ytdlp():
    args = ["yt-dlp", "--ignore-config", "--no-playlist", "--no-progress",
            "--socket-timeout", "15", "--retries", "2"]
    if shutil.which("node"):
        args.extend(["--js-runtimes", "node"])
    return args


@lru_cache(maxsize=512)
def youtube_quality(key):
    """Probe the same stream we would download. Cache only successful checks."""
    if not VIDEO_ID.fullmatch(key):
        raise ValueError("Invalid YouTube video ID.")
    with QUALITY_SLOTS:
        lines = run([*ytdlp(), "--simulate", "--skip-download", "-f", YOUTUBE_FORMAT,
                     "--print", "%(.{width,height,fps})j",
                     "--print", "%(formats.:.{height,vcodec})j",
                     "https://www.youtube.com/watch?v=" + key], timeout=30).splitlines()
    if not lines:
        raise ValueError("No quality information available.")
    selected = json.loads(lines[0])
    if not isinstance(selected, dict) or not isinstance(selected.get("height"), int) or selected["height"] <= 0:
        raise ValueError("Unknown video resolution.")
    formats = json.loads(lines[1]) if len(lines) > 1 else []
    heights = [selected["height"]]
    if isinstance(formats, list):
        heights.extend(f["height"] for f in formats if isinstance(f, dict)
                       and f.get("vcodec") not in (None, "none") and isinstance(f.get("height"), int))
    fps = selected.get("fps")
    return dict(height=selected["height"], width=selected.get("width"), max_height=max(heights),
                fps=fps if isinstance(fps, (int, float)) and math.isfinite(fps) and fps > 0 else None)


def search(query, song, offset=0):
    if not query.strip() or len(query) > 300:
        raise ValueError("Enter a search phrase of 1–300 characters.")
    if type(offset) is not int or offset < 0 or offset % SEARCH_PAGE_SIZE:
        raise ValueError("Invalid search position. Start a new search.")
    # yt-dlp uses inclusive, one-based positions. Look ahead by one so an
    # exact ten-result search needs no extra click to discover its end.
    end = offset + SEARCH_PAGE_SIZE
    lines = run([*ytdlp(), "--flat-playlist", "--dump-json", "--playlist-items",
                 f"{offset + 1}:{end + 1}", f"ytsearch{end + 1}:{query}"], timeout=50).splitlines()
    results = []
    for line in lines[:SEARCH_PAGE_SIZE]:
        item = json.loads(line)
        key = item.get("id", "")
        if not isinstance(key, str) or not VIDEO_ID.fullmatch(key) or item.get("live_status") == "is_live":
            continue
        title = item.get("title") or key
        channel = item.get("channel") or item.get("uploader") or ""
        found = (title + " " + channel).casefold()
        flags = []
        score = 0
        for field, weight in (("title", 4), ("artist", 3)):
            term = song[field].casefold()
            if term and term in found:
                score += weight
            elif term:
                flags.append("Check " + field)
        if re.search(r"\b(cover|lyrics?|live|remix|practice|reaction|karaoke)\b", title, re.I):
            flags.append("Alternate version")
            score -= 2
        results.append(dict(id=key, title=title, channel=channel, duration=item.get("duration"),
                            flags=flags, score=score))
    # Advance by raw positions, even when a live or invalid entry was skipped.
    results.sort(key=lambda item: -item["score"])
    return {"results": results, "next": end if len(lines) > SEARCH_PAGE_SIZE else None}


def trim(start, end, duration):
    start, end = float(start), float(end)
    if not 0 <= start < end <= duration + 0.001 or end - start < 0.1 - 1e-8:
        raise ValueError("Select at least 0.1 seconds inside the source video.")
    return start, min(end, duration)


def scale(height):
    return (f"scale=w='min(iw,{height * 16 // 9})':h='min(ih,{height})':"
            "force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1")


class Media:
    def __init__(self, cache):
        self.cache = cache
        self.files = {}

    def register(self, file):
        key = identity(file)
        self.files[key] = file
        return key

    def resolve(self, key):
        file = self.files.get(key)
        if not file or not file.is_file() or file.resolve() != file or identity(file) != key:
            raise ValueError("Media changed or expired. Select it again.")
        return file

    def cached(self, name, make):
        target = self.cache / name
        with LOCKS[hash(name) % len(LOCKS)]:
            if not target.exists():
                with tempfile.TemporaryDirectory(dir=self.cache) as private:
                    temp = Path(private) / name
                    make(temp)
                    if not temp.is_file() or not temp.stat().st_size:
                        raise ValueError("The media tool returned an empty file.")
                    os.replace(temp, target)
        return target

    def thumbnail(self, file):
        def create(out):
            with SLOTS:
                # Skip title fades. Very short clips and stills get the first frame.
                positions = [8, 0] if suffix(file.name) in MOVIES else [0]
                for second in positions:
                    try:
                        seek = ["-ss", str(second)] if second else []
                        run([*FF, *INPUT, *seek, "-i", file, "-an", "-frames:v", "1",
                             "-vf", scale(270), "-q:v", "4", "-threads", "1", out], timeout=18)
                        if out.exists() and out.stat().st_size:
                            break
                    except ValueError:
                        if not second:
                            raise
        return self.cached("thumb-" + identity(file) + ".jpg", create)

    def music(self, file):
        with SLOTS:
            meta = probe(file)
        if not meta["audio"]:
            raise ValueError("No audio found in the chart's music file.")
        def create(out):
            with SLOTS:
                run([*FF, *INPUT, "-i", file, "-vn", "-map", "0:a:0", "-b:a", "160k", out], timeout=180)
        proxy = file if suffix(file.name) == ".mp3" else self.cached("song-" + identity(file) + ".mp3", create)
        return {"duration": meta["duration"], "audio": self.register(proxy)}

    def silent_copy(self, key):
        """Wrap the first video stream in MP4 without decoding or encoding it."""
        def create(out):
            with SLOTS:
                run([*FF, *INPUT, "-i", self.resolve(key), "-map", "0:v:0", "-c:v", "copy",
                     "-an", "-map_metadata", "-1", "-map_chapters", "-1", "-movflags", "+faststart", out],
                    timeout=600)
        return self.cached("cut-stream-" + key + ".mp4", create)

    def source(self, file, *, local=False):
        with SLOTS:
            meta = probe(file)
        if not meta["width"]:
            raise ValueError("No video stream in the selected file.")
        key = self.register(file)
        def create(out):
            with SLOTS:
                run([*FF, *INPUT, "-i", file, "-an", "-map", "0:v:0", "-vf", scale(540),
                     "-c:v", "libx264", "-pix_fmt", "yuv420p", "-threads", "3",
                     "-preset", "ultrafast", "-crf", "24", "-movflags", "+faststart", out], timeout=600)
        direct = local_mode(meta) if local else None
        if not (meta["codec"] == "h264" and meta["pix"] == "yuv420p" and "mp4" in meta["format"]):
            if direct:
                try:
                    file = self.silent_copy(key)
                except (OSError, ValueError):
                    direct = None
            if not direct:
                file = self.cached("preview-" + key + ".mp4", create)
        return {**meta, "key": key, "preview": self.register(file), "direct": direct}

    def full_video(self, key):
        """Verify the original or a video-only copy, never a browser preview."""
        source = self.resolve(key)
        with SLOTS:
            original = probe(source)
        mode = local_mode(original)
        if not mode:
            raise ValueError("This video needs conversion. Use Prepare MP4.")
        out = source if mode == "copy" else self.silent_copy(key)
        clip = self.register(out)
        with SLOTS:
            meta = original if mode == "copy" else probe(out)
            if (local_mode(meta) != "copy" or abs(meta["duration"] - original["duration"]) > 0.12):
                raise ValueError("Could not verify the full video. Use Prepare MP4.")
            # Check decodability as for a rendered cut. No video is written here.
            run([*FF, "-xerror", *INPUT, "-i", out, "-map", "0:v:0", "-f", "null", "-"], timeout=600)
        self.resolve(key)
        return dict(clip=clip, duration=meta["duration"], size=out.stat().st_size, mode=mode)

    def download(self, key):
        if not VIDEO_ID.fullmatch(key):
            raise ValueError("Invalid YouTube video ID.")
        def create(out):
            with SLOTS:
                run([*ytdlp(), "--max-filesize", str(MAX_FILE),
                     "-f", YOUTUBE_FORMAT, "-o", str(out),
                     "https://www.youtube.com/watch?v=" + key], timeout=600)
        return self.cached("youtube-" + key + ".video", create)

    def render(self, key, start, end, fade):
        file = self.resolve(key)
        start, end = trim(start, end, probe(file)["duration"])
        length = end - start
        filters = scale(1080) + ",fps=30"
        if fade:
            seconds = min(2, length / 2)
            filters += f",fade=t=out:st={length - seconds:.6f}:d={seconds:.6f}"

        def create(out):
            with ENCODES:
                run([*FF, *INPUT, "-ss", str(start), "-i", file, "-t", str(length),
                     "-map", "0:v:0", "-map_metadata", "-1", "-an", "-vf", filters,
                     "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast",
                     "-threads", "4", "-crf", "23", "-movflags", "+faststart", out], timeout=1800)
                meta = probe(out)
                if (meta["audio"] or meta["codec"] != "h264" or meta["pix"] != "yuv420p"
                        or abs(meta["duration"] - length) > 0.12):
                    raise ValueError("Output duration or format failed verification. Try another cut.")
                run([*FF, "-xerror", *INPUT, "-i", out, "-f", "null", "-"], timeout=600)

        out = self.cached("cut-" + digest((key, start, end, fade)) + ".mp4", create)
        return dict(clip=self.register(out), size=out.stat().st_size, duration=probe(out)["duration"])
