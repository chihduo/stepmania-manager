"use strict";
const $ = id => document.getElementById(id);
const node = (type, text, cls) => {
  const el = document.createElement(type);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
};
const pretty = n => n.toLocaleString();
function time(value) {
  if (!Number.isFinite(value)) return "—";
  const ticks = Math.round(value * 10);
  return Math.floor(ticks / 600) + ":" + ((ticks % 600) / 10).toFixed(1).padStart(4, "0");
}
let managerVersion = "";
async function request(action, data) {
  const options = data === undefined ? {} : {
    method: "POST",
    headers: {"X-Video-Manager": "1", "X-Manager-Version": managerVersion},
    body: data instanceof File ? data : JSON.stringify(data)
  };
  const response = await fetch(action, options);
  const result = await response.json();
  if (!response.ok) throw Error(result.error || "Request failed. Please try again.");
  return result;
}

let songs = [], rows = [], readonly = true;
let footing;
let root = "", pack = "", kind = "", scanning = false;
const sort = new Intl.Collator(undefined, {numeric:true, sensitivity:"base"});
const grid = $("grid"), viewport = $("viewport");
let columns = 1, stride = 1, width = 1, drawn = new Map();
const protectedSong = s => s.block || ["Check banner", "Check preview", "Broken link", "Unlinked"].includes(s.kind);
const thumb = (s, index = "cover") => "thumb/" + s.id + "/" + index + "?v=" + s.stamp;
function songTile(song) {
  const tile = node("div", undefined, "songTile");
  const button = node("button", undefined, "card");
  button.setAttribute("aria-haspopup", "dialog");
  button.title = song.path + "\n" + song.chart + "\n" + (song.block || song.note);
  const art = node("span", undefined, "art");
  if (song.thumb) {
    const img = node("img");
    img.alt = "";
    img.decoding = "async";
    img.onerror = () => img.replaceWith(node("span", "Preview unavailable"));
    img.src = thumb(song, song.movieIndex ?? "cover");
    art.append(img);
  } else art.append("No artwork");
  const active = !song.file || song.video === song.file;
  const label = active ? (song.video ? "▶  " : "") + song.kind : "Other movie";
  if (song.file) button.title += "\n" + song.file;
  art.append(node("span", label, "tag" + (protectedSong(song) ? " warn" : song.kind === "Managed" ? " done" : "")));
  if (song.movies.length > 1 || song.block)
    art.append(node("span", song.block ? "Protected" : song.movies.length + " files", "flag"));
  const meta = node("span", undefined, "meta");
  meta.append(node("b", song.title), node("small", song.file || song.artist || "Unknown artist"),
    node("span", song.root + " / " + song.pack, "place"));
  button.append(art, meta);
  button.onclick = () => openEditor(song);

  const charts = node("button", "Charts & dance", "chartShortcut");
  charts.setAttribute("aria-haspopup", "dialog");
  charts.setAttribute("aria-label", "Charts & dance for " + [song.title, song.artist, song.file].filter(Boolean).join(" · "));
  charts.onclick = () => openEditor(song, true);
  const modify = node("button", "Edit charts", "editShortcut");
  modify.setAttribute("aria-haspopup", "dialog");
  modify.setAttribute("aria-label", "Edit charts for " + [song.title, song.artist, song.file].filter(Boolean).join(" · "));
  modify.onclick = () => openEditor(song, "edit");
  const actions = node("div", undefined, "tileActions");
  actions.append(charts, modify);
  tile.append(button, actions);
  return tile;
}

// Keep only a few rows around the viewport in the DOM, even for thousands of songs.
function paint() {
  if (!rows.length) return;
  const first = Math.max(0, Math.floor(viewport.scrollTop / stride) - 1) * columns;
  const end = Math.min(rows.length, (Math.ceil((viewport.scrollTop + viewport.clientHeight) / stride) + 1) * columns);
  for (const [index, tile] of drawn) {
    if (index < first || index >= end) {
      tile.remove();
      drawn.delete(index);
    }
  }
  for (let i = first; i < end; ++i) {
    if (drawn.has(i)) continue;
    const tile = songTile(rows[i]);
    tile.style.width = width + "px";
    tile.style.left = ((i % columns) * (width + 14)) + "px";
    tile.style.top = (Math.floor(i / columns) * stride) + "px";
    tile.onkeydown = event => {
      const delta = {ArrowLeft:-1, ArrowRight:1, ArrowDown:columns, ArrowUp:-columns}[event.key];
      if (!delta || !rows[i + delta]) return;
      event.preventDefault();
      const top = Math.floor((i + delta) / columns) * stride;
      if (top < viewport.scrollTop) viewport.scrollTop = top;
      if (top + stride > viewport.scrollTop + viewport.clientHeight)
        viewport.scrollTop = top + stride - viewport.clientHeight;
      paint();
      const action = "." + event.target.closest("button").className;
      drawn.get(i + delta)?.querySelector(action).focus({preventScroll:true});
    };
    drawn.set(i, tile);
    grid.append(tile);
  }
}
function layout(reset) {
  const anchor = reset ? 0 : Math.floor(viewport.scrollTop / stride) * columns;
  const available = grid.clientWidth;
  const preferred = Math.min(available < 500 ? 160 : 400, Number($("size").value));
  columns = Math.max(1, Math.floor((available + 14) / (preferred + 14)));
  width = (available + 14) / columns - 14;
  const shortcut = parseFloat(getComputedStyle(grid).getPropertyValue("--chart-height"));
  stride = Math.ceil((width - 2) * 9 / 16) + 100 + shortcut;
  grid.style.height = Math.ceil(rows.length / columns) * stride + "px";
  grid.replaceChildren();
  drawn.clear();
  viewport.scrollTop = Math.floor(anchor / columns) * stride;
  paint();
}
function choosing(id, values, selected, label, change) {
  const nav = $(id);
  nav.replaceChildren();
  for (const [key, count] of values) {
    const button = node("button");
    button.title = key || label;
    button.classList.toggle("on", selected === key);
    button.setAttribute("aria-pressed", selected === key);
    button.append(node("span", key || label), node("small", pretty(count)));
    button.onclick = () => { change(key); filter(); };
    nav.append(button);
  }
}
function counts(items, field) {
  const frequencies = new Map();
  for (const s of items) frequencies.set(s[field], (frequencies.get(s[field]) || 0) + 1);
  return [["", items.length], ...[...frequencies].sort(([a], [b]) => sort.compare(a, b))];
}
// Search each filename separately so words from different files cannot form a match.
function searchValues(song, scope) {
  switch (scope) {
    case "title": case "artist": case "pack": case "subtitle": case "music":
      return [song[scope] || ""];
    case "folder": return [song.path.split("/").pop()];
    case "movie": return song.movies;
    case "chart": return song.charts;
    default: return [[song.title, song.artist, song.subtitle, song.path, song.music,
                      ...song.charts, ...song.movies].join(" ")];
  }
}
function filter(reset = true) {
  const byRoot = songs.filter(s => !root || s.root === root);
  const byPack = byRoot.filter(s => !pack || s.pack === pack);
  const types = counts(byPack, "kind");
  types.push(["Needs attention", byPack.filter(protectedSong).length]);
  if (kind && !types.some(([value]) => value === kind)) kind = "";
  choosing("roots", counts(songs, "root"), root, "All songs", v => {root = v; pack = kind = "";});
  choosing("packs", counts(byRoot, "pack"), pack, "All packs", v => {pack = v; kind = "";});
  choosing("kinds", types, kind, "All backgrounds", v => kind = v);
  const scope = $("scope").value;
  const terms = $("query").value.toLowerCase().split(/\s+/).filter(Boolean);
  const matchesText = value => {
    const text = value.toLowerCase();
    return terms.every(term => text.includes(term));
  };
  const field = $("sort").value;
  rows = byPack.filter(s => {
    if (kind && !(kind === "Needs attention" ? protectedSong(s) : s.kind === kind)) return false;
    return !terms.length || searchValues(s, scope).some(matchesText);
  }).sort((a,b) => sort.compare(a[field], b[field]) || sort.compare(a.title,b.title) || sort.compare(a.path,b.path));
  const matches = rows.length, withVideo = rows.filter(s => s.video).length;
  if ($("each").checked) {
    rows = rows.flatMap(s => s.movies.length ?
      s.movies.map((file, movieIndex) => ({...s, movieIndex, file, thumb:file})) : [s]);
    if (scope === "movie" && terms.length) rows = rows.filter(s => matchesText(s.file));
  }
  $("heading").textContent = [root, pack, kind].filter(Boolean).join(" / ") || "All songs";
  $("total").textContent = pretty(matches) + " of " + pretty(songs.length) + " songs  ·  " +
    pretty(withVideo) + " with video" + ($("each").checked ? "  ·  " + pretty(rows.length) + " tiles" : "") + (readonly ? "  ·  Read-only" : "");
  $("empty").hidden = rows.length !== 0;
  layout(reset);
}
// Replace the grid without disturbing a live preview, cut, or unsaved chart.
let libraryRevision = -1;
function showLibrary(result) {
  const scroll = viewport.scrollTop;
  const anchor = rows[Math.floor(scroll / stride) * columns];
  const offset = scroll % stride;
  songs = result.songs;
  libraryRevision = result.revision;
  readonly = result.readonly;
  footing ??= result.footing;
  if (root && !songs.some(s => s.root === root)) root = pack = kind = "";
  if (pack && !songs.some(s => (!root || s.root === root) && s.pack === pack)) pack = kind = "";
  filter(false);
  if (scroll && anchor) {
    const index = rows.findIndex(s => s.id === anchor.id && s.file === anchor.file);
    viewport.scrollTop = index < 0 ? scroll : Math.floor(index/columns)*stride + offset;
    paint();
  }
}

async function scan(rescan) {
  if (scanning) return;
  scanning = true;
  $("rescan").disabled = true;
  const progress = $("scanStatus"), warnings = $("warnings");
  let startup;
  try {
    if (rescan) {
      warnings.hidden = true;
      await request("rescan", {});
    }
    // One full response at startup, then just counts until a new revision
    // is ready. An unchanged scan never reloads thousands of tiles.
    let full = !rescan;
    while (true) {
      const previous = songs;
      const result = await request(full ? "library" : "library-status");
      if (managerVersion && result.release?.current !== managerVersion)
        throw Error("The manager changed in another tab. Refresh this page.");
      if (!managerVersion && result.release?.current) {
        startup = result.release;
        managerVersion = startup.current;
        $("appVersion").textContent = "v" + managerVersion;
      }
      if (result.songs) {
        // A save or undo finished while this response was in flight.
        if (previous !== songs) continue;
        showLibrary(result);
      }
      if (!result.scanning) {
        if (libraryRevision !== result.revision) {
          full = true;
          continue;
        }
        if (result.errors.length) {
          warnings.textContent = result.errors.slice(0, 3).join("\n");
          warnings.hidden = false;
        }
        return;
      }
      if (libraryRevision < 0) {
        $("total").textContent = "Scanning folders… " + pretty(result.count);
      } else {
        progress.hidden = false;
        progress.textContent = (rescan ? "Rescanning… " : "Checking for changes… ") + pretty(result.count);
      }
      full = false;
      await new Promise(done => setTimeout(done, 500));
    }
  } catch (e) {
    warnings.hidden = false;
    warnings.textContent = e.message + " Check the launcher and rescan.";
  } finally {
    progress.hidden = true;
    scanning = false;
    $("rescan").disabled = false;
    if (startup) updatePanel?.initialize(startup);
  }
}
$("rescan").onclick = () => scan(true);
$("clear").onclick = () => {
  root = kind = pack = $("query").value = "";
  $("scope").value = "all";
  filter();
};
$("scope").onchange = $("each").onchange = $("query").oninput = $("sort").onchange = () => filter();
$("size").oninput = () => layout(false);
viewport.onscroll = paint;
new ResizeObserver(() => layout(false)).observe(viewport);

const dialog = $("editor"), video = $("video"), audio = $("audio");
const syncToggle = $("music");
let edit = null;
function status(text, busy = false) {
  $("status").textContent = text;
  $("status").classList.toggle("busy", busy);
}
function warn(text) {
  $("alert").hidden = !text;
  $("alert").textContent = text;
}
async function task(message, work, write = false) {
  const session = edit;
  if (!session) return;
  if (session.busy) { warn("Please wait for the current operation to finish."); return; }
  session.busy = true;
  session.writing = write;
  warn("");
  status(message, true);
  $("close").disabled = write;
  if (write) $("trim").disabled = $("fade").disabled = true;
  for (const id of ["render", "install", "undo", "upload", "loadMore"]) $(id).disabled = true;
  try {
    const summary = await work(session);
    if (session === edit) status(summary || "Ready.");
  } catch (e) {
    if (session === edit) {
      warn(e.message);
      status("Could not finish. Check the message above and retry.");
    }
  } finally {
    if (session === edit) {
      session.busy = session.writing = false;
      for (const id of ["close", "undo", "upload", "loadMore"]) $(id).disabled = false;
      if (write) $("trim").disabled = $("fade").disabled = !session.source;
      updateReview(session);
      $("render").disabled = !valid();
    }
  }
}
function sourceButton(image, title, desc, load) {
  const button = node("button", undefined, "source");
  button.type = "button";
  const img = node("img");
  img.src = image;
  img.alt = "";
  const caption = node("span");
  caption.append(node("b", title), node("small", desc));
  button.title = title + "\n" + desc;
  button.append(img, caption);
  button.onclick = () => load(button);
  return button;
}
const movieDate = new Intl.DateTimeFormat(undefined, {dateStyle:"medium", timeStyle:"medium"});
function showModified(button, milliseconds) {
  const label = node("small", "Modification time unavailable", "modified");
  if (Number.isFinite(milliseconds)) {
    const date = new Date(milliseconds);
    const stamp = node("time", movieDate.format(date));
    stamp.dateTime = date.toISOString();
    label.replaceChildren("Modified ", stamp);
  }
  button.querySelector("small").after(label);
  button.title += "\n" + label.textContent;
}
function openEditor(song, charts = false) {
  edit = {song, detail:{}, source:null, cut:null, busy:false, playing:null,
    allowedMoves:new Set()};
  $("songName").textContent = [song.title, song.artist].filter(Boolean).join("  ·  ");
  $("where").textContent = song.path + " / " + song.chart;
  dialog.showModal();
  updatePanel?.editing();
  switchView(charts);
  if (charts) $(charts === "edit" ? "editTab" : "chartTab").focus({preventScroll:true});
}

// A direct chart preview needs neither the editor audio nor a movie proxy.
// Initialize these once, on the first visit to Video editor for this song.
function startVideoEditor(session) {
  session.videoStarted = true;
  const {song} = session;
  $("terms").value = [song.artist, song.title, song.subtitle, "MV"].filter(Boolean).join(" ");
  $("matches").replaceChildren();
  updateSearchControls();
  $("undo").hidden = $("review").hidden = true;
  $("trim").disabled = $("fade").disabled = true;
  $("playCut").disabled = $("replayCut").disabled = true;
  $("sourceLabel").textContent = $("length").textContent = "";
  $("intro").hidden = false;
  $("clock").textContent = "0:00.0";
  $("fade").checked = true;
  syncToggle.checked = true;
  updateSongBar();
  $("upload").value = "";
  const choices = song.movies.map((file, index) => {
    const active = file === song.video;
    const button = sourceButton(thumb(song,index), file,
      active ? "Active movie · Preview or recut" : "Other movie in folder",
      selected => loadSource("local", {index}, file, selected));
    return {file, active, button};
  });
  choices.sort((a,b) => Number(b.active) - Number(a.active));
  $("current").replaceChildren(...choices.map(c => c.button));
  const info = [song.note, song.block, song.history && "Script log · " + song.history].filter(Boolean);
  $("summary").textContent = info.join("\n");
  document.querySelector(".sources").scrollTop = 0;
  task("Reading song audio…", async () => {
    const detail = await request("detail", {song:song.id, stamp:song.stamp});
    if (edit !== session) return;
    session.detail = detail;
    for (const {file, button} of choices) showModified(button, detail.movie_mtime_ms?.[file]);
    if (detail.audio) audio.src = "media/" + detail.audio;
    if (detail.music_error) warn(detail.music_error);
    if (detail.duration) info.unshift("Song " + time(detail.duration) + " · " + song.music);
    if (song.movie_beat) {
      const delay = Math.round(-1000 * ((Number(song.offset) || 0) + song.movie_lead));
      const timing = song.movie_lead == null ? "Timing unavailable. Preview uses beat zero." :
        delay === 0 ? "The movie and song start together." :
        "The movie starts " + Math.abs(delay) + " ms " + (delay > 0 ? "after" : "before") + " the song.";
      info.push("Movie at beat " + song.movie_beat + ". " + timing);
    } else if (Math.abs(Number(song.offset)) >= 0.1) {
      info.push("Chart offset " + Number(song.offset) + " s. Preview approximates beat zero.");
    }
    $("summary").textContent = info.join("\n");
    updateVideoUndo(detail.backup);
    return "Choose an existing movie, search YouTube, paste a link or open a local file.";
  }).then(() => {
    if (song.file && edit === session && !session.busy)
      loadSource("local", {index:song.movieIndex}, song.file,
        choices.find(c => c.file === song.file)?.button);
  });
}
// A manual sync choice lasts for this editor session, across all sources.
const syncEnabled = () => syncToggle.checked && !syncToggle.disabled;
const synced = () => edit?.playing && syncEnabled();
function releaseSong() {
  audio.pause();
  audio.playbackRate = 1;
}
function stopCut() {
  if (synced()) releaseSong();
  video.pause();
  if (edit) edit.playing = null;
  updateCutButton();
}

// Leave the local media elements and trim controls mounted while YouTube plays.
function closeYouTubePreview(restoreFocus = false) {
  const trigger = edit?.previewButton;
  if (!trigger) return;
  $("youtubePlayer").replaceChildren();
  $("youtubePreview").hidden = true;
  $("videoEditor").hidden = false;
  $("openYouTube").removeAttribute("href");
  trigger.setAttribute("aria-pressed", "false");
  edit.previewButton = null;
  if (restoreFocus) ($("matches").hidden ? $("terms") : trigger).focus();
}

function previewYouTube(item, url, trigger) {
  if (edit.previewButton === trigger) return closeYouTubePreview(true);
  if (edit.busy) return warn("Please wait for the current operation to finish.");
  stopCut();
  audio.pause();
  edit.previewButton?.setAttribute("aria-pressed", "false");
  edit.previewButton = trigger;
  trigger.setAttribute("aria-pressed", "true");
  $("videoEditor").hidden = true;
  $("youtubePreview").hidden = false;
  $("youtubeTitle").textContent = item.title;
  $("openYouTube").href = url;

  const frame = node("iframe");
  frame.title = "YouTube preview of " + item.title;
  // YouTube requires a referrer. Only send the origin, never the private session path.
  frame.referrerPolicy = "strict-origin-when-cross-origin";
  frame.allow = "autoplay; encrypted-media; picture-in-picture";
  frame.allowFullscreen = true;
  frame.src = "https://www.youtube-nocookie.com/embed/" + item.id + "?autoplay=1&playsinline=1";
  $("youtubePlayer").replaceChildren(frame);
  $("backToEditor").focus({preventScroll:true});
  $("youtubePreview").scrollIntoView({block:"nearest"});
}
$("backToEditor").onclick = () => closeYouTubePreview(true);

// Change the view before starting any chart, canvas or worker initialization.
// A failed preview must always leave the editor and its other tab usable.
function updateVideoUndo(record) {
  const chart = record?.kind === "chart";
  $("undo").hidden = !record || chart || readonly;
  if (chart) warn("Undo the latest save to " + record.chart + " in Edit charts before restoring an earlier video.");
  else if (record && record.state !== "installed") warn("Interrupted operation. Use Undo to restore the previous version.");
}

let chartPlayer, chartEditor;
function switchView(charts) {
  if (edit?.writing || (edit && chartEditor && !chartEditor.canLeave())) return;
  chartEditor?.close();
  const editing = charts === "edit";
  dialog.classList.toggle("editing", editing);
  $("videoPanel").hidden = !!charts;
  $("chartPanel").hidden = charts !== true;
  $("editPanel").hidden = !editing;
  $("videoTab").setAttribute("aria-pressed", String(!charts));
  $("chartTab").setAttribute("aria-pressed", String(charts === true));
  $("editTab").setAttribute("aria-pressed", String(editing));
  dialog.scrollTop = 0;
  if (!charts) {
    chartPlayer?.close();
    if (edit) {
      $("where").textContent = edit.song.path + " / " + edit.song.chart;
      if (!edit.videoStarted) startVideoEditor(edit);
    }
    return;
  }
  closeYouTubePreview();
  stopCut();
  audio.pause();
  if (editing) {
    chartPlayer?.close();
    if (typeof createChartEditor !== "function") {
      $("editStatus").textContent = "Missing chart editor. Restore the full VideoManager folder and restart.";
      return;
    }
    chartEditor ??= createChartEditor();
    chartEditor.open();
    return;
  }
  $("chartMessage").textContent = "Opening chart preview…";
  if (typeof createChartPreview !== "function") {
    $("chartMessage").textContent = "Chart files are missing or the manager is out of date. " +
      "Stop the manager, extract the full VideoManager folder, then restart it and open the new link.";
    return;
  }
  try {
    chartPlayer ??= createChartPreview();
    chartPlayer.open();
  } catch (error) {
    $("chartMessage").textContent = "Cannot open the chart preview. " + error.message;
  }
}
$("videoTab").onclick = () => { if ($("videoPanel").hidden) switchView(false); };
$("chartTab").onclick = () => { if ($("chartPanel").hidden) switchView(true); };
$("editTab").onclick = () => { if ($("editPanel").hidden) switchView("edit"); };
function canCloseEditor() {
  return !edit?.writing && (!chartEditor || chartEditor.canLeave());
}
dialog.oncancel = e => {
  if (edit?.previewButton) {
    e.preventDefault();
    closeYouTubePreview(true);
  } else if (!canCloseEditor()) e.preventDefault();
};
$("close").onclick = () => { if (canCloseEditor()) dialog.close(); };
dialog.onclose = () => {
  closeYouTubePreview();
  stopCut();
  audio.pause();
  edit = null;
  switchView(false);
  $("chartRate").value = "1";
  for (const el of [video,audio]) {
    el.removeAttribute("src");
    el.load();
  }
};

function isDownload(action, label, backup) {
  if (action === "youtube") return true;
  // Recognize the original shell script, yt-dlp filenames and older install records.
  const downloadedName = name => /^mv-bg\.(mp4|avi)$/i.test(name) ||
    /\[[\w-]{11}\](?:\.\w+)?$/.test(name);
  if (downloadedName(label)) return true;
  if (action !== "local" || backup?.movie !== label) return false;
  const previous = backup.details?.source || "";
  return backup.details?.downloaded === true || /^https:\/\//i.test(previous) || downloadedName(previous);
}

function loadSource(action, args, label, button) {
  task(action === "youtube" ? "Downloading selected video and preparing a preview…" : "Preparing preview…", async session => {
    closeYouTubePreview();
    stopCut();
    const source = await request(action, args instanceof File ? args : {song:session.song.id, stamp:session.song.stamp, ...args});
    if (edit !== session) return;
    session.source = source;
    session.label = label;
    session.downloaded = isDownload(action, label, session.detail.backup);
    session.previewCut = false;
    for (const el of document.querySelectorAll(".source")) el.classList.toggle("on", el === button);
    $("intro").hidden = true;
    $("trim").disabled = $("fade").disabled = false;
    $("sourceLabel").textContent = label + " · " + source.width + " × " + source.height + " · " + time(source.duration);
    video.src = "media/" + source.preview;
    video.muted = true;
    for (const field of ["in","out","start","end"]) $(field).max = Math.floor(10 * source.duration) / 10;
    resetTrim();
    if (window.innerWidth < 731) document.querySelector(".player").scrollIntoView();
    else if (action === "upload" && source.direct) $("review").scrollIntoView({block:"nearest"});
    if (source.direct && !installBlock(session))
      return "Close StepMania to install the full video. Use Prepare MP4 to apply the trim and fade settings.";
    if (action !== "youtube" && !source.direct)
      return "This format needs conversion. Use Prepare MP4 to create a compatible video.";
    return "Scrub the movie, then use Set here for either endpoint. Times are in seconds.";
  });
}
$("upload").onchange = () => {
  const file = $("upload").files[0];
  if (file) loadSource("upload", file, file.name);
  $("upload").value = "";
};
function showQuality(button, quality) {
  const label = button.querySelector(".quality");
  if (!quality.height) {
    label.textContent = "Quality unavailable";
    button.title += "\nYou can still select this video. Search again to retry the quality check.";
    return;
  }
  const resolution = quality.height + "p";
  const fps = quality.fps ? Math.round(quality.fps * 100) / 100 + " fps" : "";
  label.replaceChildren(node("strong", resolution));
  if (fps) label.append(node("span", fps));
  const dimensions = quality.width ? quality.width + " × " + quality.height : resolution;
  button.title += "\nDownload at " + [dimensions, fps].filter(Boolean).join(" · ");
  if (quality.max_height > quality.height) {
    const higher = "Up to " + quality.max_height + "p on YouTube";
    label.append(node("span", higher));
    button.title += "\n" + higher + ". Manager downloads are capped at 1080p.";
  }
}

// Share three quality workers across all pages of the same search. Replacing
// the search or closing the editor retires that queue, including late replies.
async function checkQualities(session, search) {
  search.workers++;
  try {
    while (edit === session && session.search === search && search.queue.length) {
      const {url, button} = search.queue.shift();
      const quality = await request("quality", {song:session.song.id, url}).catch(() => ({}));
      if (edit === session && session.search === search) showQuality(button, quality);
    }
  } finally {
    search.workers--;
  }
}

// Recognize links locally. The server validates the video ID before downloading.
function directYouTubeUrl(text) {
  const address = text.trim().replace(/^(?:https?:)?\/\//i, "");
  return /^(?:(?:www\.|m\.|music\.)?youtube\.com|youtu\.be)\/\S+$/i.test(address)
    ? "https://" + address : "";
}

function updateSearchControls() {
  const query = $("terms").value.trim();
  const direct = !!directYouTubeUrl(query);
  $("searchAction").textContent = direct ? "Load" : "Search";
  $("matches").hidden = direct;
  const search = edit?.search;
  const more = search?.next != null;
  const count = search?.ids.size || 0;
  $("matchFooter").hidden = direct || !search || (!count && !more) || query !== search.query;
  $("matchCount").textContent = pretty(count) + (count === 1 ? " video" : " videos") +
    (more ? " shown" : " · End of results");
  $("loadMore").hidden = !more;
}

function searchVideos(more) {
  const query = $("terms").value.trim();
  if (more && (edit?.search?.next == null || edit.search.query !== query)) return;
  const link = directYouTubeUrl(query);
  if (link) {
    updateSearchControls();
    return loadSource("youtube", {url:link}, link);
  }
  if (/^(?:[\w+.-]+:)?\/\//.test(query)) return warn("Paste a YouTube video link or enter search terms.");
  task(more ? "Loading more YouTube videos…" : "Searching YouTube…", async session => {
    if (!more) {
      closeYouTubePreview();
      session.search = {query, next:null, ids:new Set(), queue:[], workers:0};
      $("matches").replaceChildren();
      updateSearchControls();
    }
    const search = session.search;
    const {results, next} = await request("search", {query, song:session.song.id, offset:search.next ?? 0});
    if (session !== edit) return;
    const previous = search.ids.size;
    for (const item of results) {
      // YouTube rankings can shift between requests. Keep earlier rows intact.
      if (search.ids.has(item.id)) continue;
      search.ids.add(item.id);
      const url = "https://www.youtube.com/watch?v=" + item.id;
      const detail = [time(item.duration), ...item.flags, item.channel].filter(Boolean).join(" · ");
      const button = sourceButton("https://i.ytimg.com/vi/" + item.id + "/mqdefault.jpg",
        item.title, detail, selected => loadSource("youtube", {url}, item.title + " [" + item.id + "]", selected));
      button.querySelector("b").after(node("span", "Checking quality…", "quality"));
      const preview = $("youtubePreviewButton").content.firstElementChild.cloneNode(true);
      preview.setAttribute("aria-label", "Preview " + item.title + " here with YouTube audio");
      preview.onclick = () => previewYouTube(item, url, preview);
      const result = node("div", undefined, "youtubeResult");
      result.append(button, preview);
      $("matches").append(result);
      search.queue.push({url, button});
    }
    search.next = next;
    updateSearchControls();
    const slots = Math.min(3 - search.workers, search.queue.length);
    for (let i = 0; i < slots; i++) checkQualities(session, search);
    const firstNew = $("matches").children[previous];
    if (!firstNew) return next != null ? "No new videos in this batch. Try Load more or change the search." :
      (previous ? "No more videos found. Try changing the search." : "No matches. Edit the search or paste a video link.");
    if (more && !$("videoPanel").hidden) firstNew.scrollIntoView({block:"start"});
    return "Use ▶ to preview here. Select the thumbnail or title to download for editing.";
  });
}
$("terms").oninput = updateSearchControls;
$("terms").onpaste = event => {
  const link = directYouTubeUrl(event.clipboardData?.getData("text/plain") || "");
  if (!link) return;
  // A pasted link should work even if the suggested artist and title are still in the field.
  event.preventDefault();
  $("terms").value = link;
  updateSearchControls();
};
$("loadMore").onclick = () => searchVideos(true);
$("searchForm").onsubmit = e => {
  e.preventDefault();
  searchVideos(false);
};

const start = () => $("start").valueAsNumber, end = () => $("end").valueAsNumber;
function valid() {
  return !!edit?.source && start() >= 0 && end() <= edit.source.duration && end() - start() >= 0.099999;
}
function defaultEnd(session) {
  const target = session.detail.duration ? session.detail.duration + 2 : session.source.duration;
  return Math.floor(10 * Math.min(target, session.source.duration)) / 10;
}
function resetTrim() {
  $("start").value = 0;
  $("end").value = defaultEnd(edit);
  changed("start");
}
function changed(endpoint) {
  stopCut();
  if (edit.previewCut) {
    edit.previewCut = false;
    video.src = "media/" + edit.source.preview;
  }
  edit.cut = null;
  updateReview(edit);
  const a = start(), b = end(), duration = edit.source.duration;
  $("in").value = a;
  $("out").value = b;
  const ok = valid();
  $("render").disabled = !ok || edit.busy;
  $("playCut").disabled = $("replayCut").disabled = !ok;
  const difference = edit.detail.duration - (b - a);
  $("length").textContent = ok ?
    time(b-a) + " selected  ·  " + (difference > 0.1 ? difference.toFixed(1) + " s shorter than the song" :
      "Default is 0 to song length + 2 s, capped at source end.") :
    "Choose at least 0.1 s inside the source, with the end after the start.";
  $("length").classList.toggle("warn", !ok || difference > 0.1);
  $("selection").style.marginLeft = (ok ? a * 100 / duration : 0) + "%";
  $("selection").style.width = (ok ? (b-a) * 100 / duration : 0) + "%";
  if (ok && endpoint) video.currentTime = endpoint === "end" ? Math.max(a,b-0.05) : a;
}
$("reset").onclick = resetTrim;
$("fade").onchange = () => changed("start");
for (const [id,slider,mark] of [["start","in","from"],["end","out","to"]]) {
  $(id).oninput = () => changed(id);
  $(slider).oninput = () => {$(id).value = $(slider).value; changed(id);};
  $(mark).onclick = () => {
    const t = video.currentTime + (edit.previewCut ? start() : 0);
    $(id).value = Math.min(Math.round(t*10)/10, Number($(id).max));
    changed(id);
  };
}

function updatePlayButton(button, subject, playing) {
  const label = (playing ? "Pause " : "Play ") + subject;
  if (button.title === label) return;
  button.title = label;
  button.setAttribute("aria-label", label);
  button.querySelector(".action").setAttribute("href", playing ? "#pauseIcon" : "#playIcon");
}
function updateCutButton() {
  updatePlayButton($("playCut"), "cut", edit?.playing === "cut" && !video.paused);
}
const songSeek = $("songSeek");
function updateSongBar() {
  const ready = edit?.detail.audio && !audio.error && Number.isFinite(audio.duration) && audio.duration > 0;
  const position = ready ? audio.currentTime : 0;
  syncToggle.disabled = songSeek.disabled = $("playSong").disabled = $("replaySong").disabled = !ready;
  $("syncOption").title = ready ? "" : "Sync requires local song audio.";
  songSeek.max = ready ? audio.duration : 0;
  songSeek.value = position;
  $("songClock").textContent = time(position) + " / " + (ready ? time(audio.duration) : "—");
  songSeek.setAttribute("aria-valuetext", $("songClock").textContent);
  updatePlayButton($("playSong"), "song", !audio.paused);
}
for (const event of ["loadedmetadata", "durationchange", "timeupdate", "play", "pause", "ended", "error"])
  audio.addEventListener(event, updateSongBar);

function playSong() {
  const session = edit;
  audio.play().catch(error => {
    if (session !== edit || error.name === "AbortError") return;
    if (synced()) {
      syncToggle.checked = false;
      releaseSong();
    }
    warn("Song audio could not start. " + error.message);
  });
}

// The source uses absolute movie time, whereas the prepared MP4 starts at zero.
const cutStart = () => edit.previewCut ? 0 : start();
// At audio time zero, an early background has already advanced by its lead.
const songOrigin = () => cutStart() + (Number(edit.song.offset) || 0) + (edit.song.movie_lead ?? 0);
function videoAt(position) {
  if (!valid()) return null;
  const target = position + songOrigin();
  return target >= cutStart() && target < cutStart() + end() - start() ? target : null;
}
function syncVideo() {
  if (edit?.playing || !syncEnabled()) return false;
  const target = videoAt(audio.ended ? 0 : audio.currentTime);
  if (target === null) return false;
  playCut(target);
  return true;
}
function startSong(replay) {
  if (synced()) stopCut();
  if (replay) audio.currentTime = 0;
  if (!syncVideo()) playSong();
}
$("playSong").onclick = () => {
  if (audio.paused) return startSong(false);
  if (synced()) video.pause();
  audio.pause();
};
$("replaySong").onclick = () => startSong(true);
// With a negative chart offset the song can start before the first frame.
// Join it once the song position reaches the selected video range.
audio.ontimeupdate = () => {
  if (!audio.paused && !audio.ended) syncVideo();
};
songSeek.oninput = () => {
  const position = songSeek.valueAsNumber;
  if (synced()) {
    const target = videoAt(position);
    if (target !== null) {
      video.currentTime = target;
    } else {
      // The local song can extend beyond either end of the movie.
      const resume = !video.paused;
      stopCut();
      if (resume) playSong();
    }
  }
  audio.currentTime = position;
  updateSongBar();
};

function syncMusic() {
  if (!synced() || video.paused || video.seeking || video.readyState < 3) return;
  const elapsed = video.currentTime - songOrigin();
  if (!valid() || elapsed < 0 || elapsed >= edit.detail.duration) return audio.pause();
  if (audio.playbackRate !== video.playbackRate) audio.playbackRate = video.playbackRate;
  if (Math.abs(audio.currentTime - elapsed) > 0.15) audio.currentTime = elapsed;
  if (audio.paused) playSong();
}
syncToggle.onchange = () => {
  if (syncToggle.checked) {
    if (video.paused && !audio.paused) startSong(false);
    else syncMusic();
  } else if (edit.playing) releaseSong();
};
async function playCut(position) {
  if (syncEnabled()) {
    audio.pause();
    audio.currentTime = Math.max(0, Math.min(audio.duration, position - songOrigin()));
  }
  video.muted = true;
  video.currentTime = position;
  edit.playing = "cut";
  try {
    await video.play();
    updateCutButton();
  } catch (e) {
    if (e.name === "AbortError") return;
    stopCut();
    warn(e.message);
  }
}
$("playCut").onclick = () => {
  // A pause keeps the active cut. Reaching its end or changing the trim clears it.
  const resume = edit.playing === "cut" && !video.ended;
  if (resume && !video.paused) return video.pause();
  playCut(resume ? video.currentTime : cutStart());
};
$("replayCut").onclick = () => playCut(cutStart());
video.onplay = updateCutButton;
// The video's own play button can preview the whole source beyond the trim.
video.onplaying = () => {
  if (!edit?.source || video.paused) return;
  edit.playing ??= "source";
  syncMusic();
};
video.onratechange = syncMusic;
video.onwaiting = video.onseeking = () => {
  if (synced()) audio.pause();
};
video.onpause = () => {
  if (!video.paused) return;
  if (synced()) releaseSong();
  if (edit?.playing === "source") edit.playing = null;
  updateCutButton();
};
video.onended = () => { if (edit?.playing) stopCut(); };
video.ontimeupdate = () => {
  if (!edit?.source) return;
  const t = video.currentTime + (edit.previewCut ? start() : 0);
  $("clock").textContent = time(t) + " / " + time(edit.source.duration);
  if (!edit.playing) return;
  if (edit.playing === "cut" && (t >= end() || t < start() - 0.05)) stopCut();
  else syncMusic();
};
video.onerror = () => {
  if (edit && video.hasAttribute("src")) warn("The browser could not play this movie. Try another source or reload the song.");
};

function installBlock(session) {
  if (readonly) return "Read-only session. Restart Studio without --read-only to install.";
  if (session.song.block) return session.song.block;
  if (!session.detail.audio) return "Song audio unavailable. Check the music file and reopen this song.";
  return "";
}

function installSummary(song) {
  if (song.chart.toLowerCase().endsWith(".dwi")) {
    const backup = song.video ? "Studio will move " + song.video + " to the backup folder. " : "";
    return backup + "StepMania will play this cut from beat zero for every difficulty. The DWI file stays unchanged.";
  }
  if (song.targets.length > 1) {
    return "Studio will back up " + song.chart + " and replace the movie at beat " + song.movie_beat +
      " for every difficulty. Timed images, transitions and original files stay in place.";
  }
  const timing = song.movie_beat < 0 ? " The start at beat " + song.movie_beat + " and the transition stay unchanged." : "";
  return "Installation backs up " + song.chart +
    " and updates the background for every difficulty." + timing + " The original movie stays in place.";
}

function updateReview(session) {
  const {cut, source} = session;
  // Keep the shortcut separate from a custom trim. Use default brings it back.
  const full = source?.direct && start() === 0 &&
    (end() === defaultEnd(session) || end() === Number($("end").max));
  const block = installBlock(session);
  $("review").hidden = !cut && !full;
  $("install").disabled = session.busy || $("review").hidden || !!block;
  if ($("review").hidden) return;
  $("install").textContent = cut ? "Install for this song" : "Install full video";
  $("export").hidden = !cut;
  $("export").download = $("export").title = cut?.download || "";
  if (cut) $("export").href = "export/" + cut.ref;
  else $("export").removeAttribute("href");
  $("review").classList.toggle("blocked", !!block);
  const summary = cut ?
    "Verified MP4 · " + time(cut.duration) + " · " + (cut.size / 1048576).toFixed(1) + " MiB · " :
    "Full video · " + time(source.duration) + " · No trim, fade or re-encoding. " +
    (source.audio ? "Audio will be removed. " : "");
  const unavailable = cut ? "Export only. " : "Use Prepare MP4 to export a copy. ";
  $("change").textContent = summary + (block ? unavailable + block : installSummary(session.song));
}

$("render").onclick = () => task("Encoding and verifying a silent MP4…", async session => {
  stopCut();
  const data = {song:session.song.id,stamp:session.song.stamp,key:session.source.key,start:start(),end:end(),
                fade:$("fade").checked,source:session.label,downloaded:session.downloaded};
  const result = await request("render",data);
  if (edit !== session) return;
  if (data.start !== start() || data.end !== end() || data.fade !== $("fade").checked)
    return "The trim changed during encoding. Prepare the new cut to review it.";
  session.cut = result;
  session.previewCut = true;
  updateReview(session);
  video.src = "media/" + result.clip;
  video.muted = true;
  $("review").scrollIntoView({block:"nearest"});
  if (installBlock(session)) return "Installation unavailable. Use Save MP4 to download the finished cut.";
  return "The player now shows the finished cut. Close StepMania before installing.";
});
function writeSong(action) {
  const s = edit.song;
  if (action === "undo") {
    const backup = edit.detail.backup;
    const description = backup?.kind !== "dwi" ?
      "Restore the previous chart and remove its unchanged, managed replacement video?" :
      (backup.previous_movie ? "Remove the installed video and restore " + backup.previous_movie.name + "?" :
        "Remove the installed video and leave the DWI file unchanged?");
    if (!confirm(description + "\n" + s.path + "\n\nClose StepMania before continuing.")) return;
  }
  const full = action === "install" && !edit.cut;
  task(full ? "Checking the full video without re-encoding…" : "Verifying and updating this song…", async session => {
    closeYouTubePreview();
    stopCut();
    audio.pause();
    const target = {song:s.id, stamp:s.stamp};
    let ref = session.cut?.ref;
    if (full) {
      const original = await request("prepare-local", {...target, key:session.source.key,
        source:session.label, downloaded:session.downloaded});
      if (edit !== session) return;
      ref = original.ref;
      status("Installing the full video…", true);
    }
    const updated = await request(action, {...target, ref, confirm:true});
    songs = songs.map(item => item.id === s.id ? updated : item);
    filter(false);
    dialog.close();
    $("warnings").textContent = (action === "undo" ? "Restored " : "Installed video for ") + s.path +
      ". Use Reload Songs/Courses in StepMania to check the result.";
    $("warnings").hidden = false;
  }, true);
}
$("install").onclick = () => writeSong("install");
$("undo").onclick = () => writeSong("undo");
const updatePanel = typeof createUpdatePanel === "function" ? createUpdatePanel() : null;
scan(false);
