// SMEditor receives a virtual single-chart file. Only validated differences
// come back to the manager. No SMEditor file operation can write a song.
function createChartEditor() {
  const choice = $("editChoice"), difficulty = $("editDifficulty"), meter = $("editMeter");
  const surface = $("editSurface"), feedback = $("editStatus");
  let current;

  function message(text, warning = false) {
    feedback.classList.toggle("warn", warning);
    feedback.textContent = text;
  }

  function controls(ready) {
    for (const el of [difficulty, meter, $("saveChart"), $("copyChart")])
      el.disabled = !ready || readonly;
    $("undoChart").disabled = !current?.doc?.undo || readonly || edit?.writing;
    $("undoChart").title = current?.doc?.undo || "No saved chart edit to undo for this file";
  }

  function close() {
    if (!current) return;
    clearTimeout(current.timeout);
    current.abort.abort();
    current = null;
    surface.replaceChildren();
    controls(false);
  }

  function snapshot(p) {
    const cm = p.app.chartManager, chart = cm.loadedChart;
    if (p.chart !== chart || Object.keys(cm.loadedSM.charts).length !== 1)
      throw Error("Select the chart using the manager’s chart list.");
    if (chart.timingData.usesChartTiming())
      throw Error("Use the main timing tracks in this view. The manager applies changes to the original timing scope.");
    const rows = chart.gameType.parser.serialize(chart.getNotedata(), chart.gameType)
      .replace(/\/\/[^\n]*/g, "").replace(/,\s*/g, ",\n").trim();
    const timing = {OFFSET:"0"};
    const text = cm.loadedSM.timingData.serialize("ssc");
    for (const [, tag, data] of text.matchAll(/#([A-Z]+):([^;]*);/g))
      timing[tag] = data.trim();
    return {rows, timing};
  }

  function changes(p) {
    const {rows, timing} = snapshot(p);
    const difference = {};
    if (rows !== p.base.rows) Object.assign(difference, {rows, baseline:p.base.rows});
    if (meter.value !== p.doc.meter) difference.meter = meter.value;
    if (difficulty.value !== p.doc.difficulty) difference.difficulty = difficulty.value;
    for (const tag of new Set([...Object.keys(timing), ...Object.keys(p.base.timing)])) {
      if (timing[tag] !== p.base.timing[tag]) (difference.timing ??= {})[tag] = timing[tag] ?? "";
    }
    return difference;
  }

  function dirty() {
    if (!current?.base) return false;
    try { return Object.keys(changes(current)).length > 0; }
    catch { return true; }
  }
  function canLeave() {
    return !dirty() || confirm("Discard unsaved chart changes?");
  }
  window.addEventListener("beforeunload", event => {
    if (edit?.writing || dirty()) {
      event.preventDefault();
      event.returnValue = true;
    }
  });

  function ready(p, app, notice) {
    if (current !== p) return;
    clearTimeout(p.timeout);
    try {
      p.app = app;
      p.chart = app.chartManager.loadedChart;
      p.base = snapshot(p);
      if (p.resumeBeat != null) app.chartManager.beat = p.resumeBeat;
      p.frame.requestSave = () => { if (current === p) write("save"); };
      const reminder = readonly ? "Read-only session. Changes cannot be saved." :
        "Use the number keys to place notes. Ctrl+S reviews changes before saving.";
      const format = p.doc.exportOnly ? "An active chart or existing SSC takes priority. Download an SSC copy to keep the song folder unchanged." :
        p.doc.converting ? "Saves every difficulty in " + p.doc.destination + " and keeps the original file." : "";
      message([notice, format, p.doc.warning, reminder].filter(Boolean).join(" "), !!p.doc.warning);
      controls(true);
      if ($("editorHelp").hidden) p.frame.focus();
    } catch (error) { message(error.message, true); }
  }

  async function load(p, notice) {
    p.key = edit.chartKey = choice.value;
    const song = edit.song;
    const selected = choice.selectedOptions[0];
    $("where").textContent = song.path + " / " + selected.parentElement.label;
    message("Opening local chart and music…");
    try {
      p.request = {song:song.id, stamp:song.stamp, key:p.key};
      const doc = await request("edit-open", p.request);
      if (current !== p) return;
      p.doc = doc;
      $("saveChart").textContent = doc.exportOnly ? "Download SSC" : doc.converting ? "Save as SSC" : "Save chart";
      $("copyChart").textContent = doc.exportOnly ? "Download as new" : "Save as new";
      difficulty.value = doc.difficulty;
      meter.value = doc.meter;
      controls(false);
      const frame = p.frame = node("iframe");
      frame.title = "SMEditor · " + selected.text;
      frame.songFiles = new Map([["input.ssc", new File([doc.source], "input.ssc")]]);
      if (doc.audio) {
        const response = await fetch("media/" + doc.audio, {signal:p.abort.signal});
        if (!response.ok) throw Error("The local music changed. Reopen the song.");
        const audio = await response.blob();
        if (current !== p) return;
        frame.songFiles.set(doc.music, new File([audio], doc.music, {type:audio.type}));
      }
      frame.editorReady = app => ready(p, app, notice);
      frame.editorError = error => {
        if (current !== p) return;
        clearTimeout(p.timeout);
        message("Cannot open this chart. " + error, true);
      };
      frame.src = "smeditor/app/index.html";
      surface.replaceChildren(frame);
      p.timeout = setTimeout(() => {
        if (p === current && !p.base)
          message("SMEditor could not start. Check that WebGL is enabled and the complete editor is installed.", true);
      }, 18000);
    } catch (error) {
      if (current === p) message(error.message, true);
    }
  }

  function start() {
    close();
    current = {abort:new AbortController()};
    controls(false);
    return current;
  }

  async function open(notice = "", resumeBeat = null) {
    const p = start();
    p.resumeBeat = resumeBeat;
    choice.disabled = true;
    choice.replaceChildren();
    message("Reading difficulties…");
    try {
      const list = await request("charts", {song:edit.song.id, stamp:edit.song.stamp});
      if (current !== p) return;
      fillChartChoice(choice, list);
      await load(p, notice);
    } catch (error) {
      if (current === p) message(error.message, true);
    }
  }

  choice.onchange = () => {
    if (!canLeave()) { choice.value = current.key; return; }
    load(start(), "");
  };

  function review(p, action, delta) {
    const labels = [];
    if (delta.rows !== undefined) labels.push("Steps");
    if (delta.difficulty || delta.meter || action === "copy")
      labels.push("Difficulty  ·  " + difficulty.value + " " + meter.value);
    for (const tag in delta.timing) {
      const scope = p.doc.localTiming.includes(tag) ? "this chart" : "all charts using shared timing in this file";
      const detail = tag === "OFFSET" ? "  " + p.base.timing.OFFSET + " → " + delta.timing.OFFSET + " s" : "";
      labels.push(tag + detail + "  ·  " + scope);
    }
    const question = action === "copy" ? "Add a new difficulty to the SSC?" : "Save these chart changes?";
    const notes = p.doc.exportOnly ?
      ["Download " + p.doc.destination + " with all difficulties. The song folder will stay unchanged.",
       "Keep the download outside this song folder to avoid competing charts."] :
      [p.doc.converting ? "Create " + p.doc.destination + " with all difficulties. StepMania will load it first and the original file will remain." :
        "Update " + p.doc.destination + " in place.",
       "The original file will be backed up under StepMania-Video-Backups/.", "Close StepMania before saving."];
    return confirm([question, $("where").textContent, choice.selectedOptions[0].text, "",
      ...labels, "", ...notes].join("\n"));
  }

  async function write(action) {
    const p = current;
    if (readonly) { message("Read-only session. Changes cannot be saved.", true); return; }
    if (edit.busy || edit.writing) { message("Wait for the current operation to finish.", true); return; }
    const undo = action === "undo", copy = action === "copy";
    let delta;
    try {
      if (undo) {
        const prompt = p.doc.undoConversion ? "Remove the converted SSC and return to the original file?" :
          "Restore the entire file from before this chart save?";
        if (!canLeave() || !confirm(prompt + "\n\n" + p.doc.undo)) return;
      } else {
        delta = changes(p);
        if (!copy && !Object.keys(delta).length) { message("No changes to save."); return; }
        if (copy && difficulty.value === p.doc.difficulty)
          throw Error("Choose an unused difficulty before creating a copy.");
        if ((copy || delta.meter !== undefined) && (!meter.checkValidity() || !meter.value))
          throw Error("Enter an integer meter from 1 to 999.");
        if (!review(p, action, delta)) return;
      }
    } catch (error) { message(error.message, true); return; }

    const session = edit;
    const cm = p.app?.chartManager;
    if (cm?.chartAudio.isPlaying()) cm.playPause();
    const resumeBeat = cm?.beat;
    session.writing = true;
    choice.disabled = $("close").disabled = surface.inert = true;
    controls(false);
    message(undo ? "Restoring the backup…" : "Checking the original file and saving…");
    let result;
    try {
      result = await request(undo ? "edit-undo" : "edit-save",
        {...p.request, hash:p.doc.hash, changes:delta, copy, exportOnly:p.doc.exportOnly, confirm:true});
    } catch (error) {
      message(error.message, true);
      return;
    } finally {
      session.writing = false;
      choice.disabled = $("close").disabled = surface.inert = false;
      controls(!!p.base);
    }
    if (session !== edit) return;
    if (result.download) {
      const link = node("a");
      link.href = URL.createObjectURL(new Blob([result.content], {type:"application/octet-stream"}));
      link.download = result.download;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 30000);
      message("Download requested for " + link.download + ". Your working copy stays open. The song folder is unchanged.");
      return;
    }
    session.song = {...session.song, ...result.song};
    session.chartKey = result.key;
    songs = songs.map(song => song.id === result.song.id ? result.song : song);
    filter(false);
    // Keep the user's video and trim positions. An existing cut was prepared
    // against the previous file version and must be reviewed again.
    if (session.videoStarted) {
      if (session.cut) {
        changed();
        status("Chart changed. Prepare the MP4 again before installing.");
      }
      $("undo").hidden = true;
      request("detail", {song:session.song.id, stamp:session.song.stamp}).then(detail => {
        if (session !== edit || session.song.stamp !== result.song.stamp) return;
        session.detail = detail;
        loadPlayback(session);
        updateReview(session);
        warn("");
        updateVideoUndo(detail.backup);
      }).catch(error => { if (session === edit) warn(error.message); });
    }
    await open(undo ? "Restored the earlier chart." : "Saved. Switch to Charts & dance to preview and check sync.",
               resumeBeat);
  }

  dialog.addEventListener("keydown", event => {
    if (!current || !(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "s") return;
    event.preventDefault();
    if (current.base) write("save");
  });
  $("saveChart").onclick = () => write("save");
  $("copyChart").onclick = () => write("copy");
  $("undoChart").onclick = () => write("undo");
  return {open, close, canLeave};
}
