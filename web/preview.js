// Schedule short, overlapping sounds on the audio clock. Reuse the decoded
// StepMania sample and never change its pitch with the song playback rate.
function createClapAssist(toggle) {
  let context, output, loading, sample;
  let next = 0, from = 0;
  const active = new Set();

  function reset(second = 0) {
    for (const sound of active) sound.stop();
    active.clear();
    next = 0;
    from = second;
  }

  // Both enabling claps and starting playback are user gestures, so either
  // can unlock audio in browsers that initially suspend an AudioContext.
  async function enable() {
    if (!toggle.checked) return;
    $("clapError").textContent = "";
    try {
      if (!context) {
        context = new AudioContext({latencyHint:"interactive"});
        output = context.createGain();
        output.gain.value = .65;
        output.connect(context.destination);
      }
      if (context.state !== "running") await context.resume();
      loading ??= fetch("clap.ogg").then(response => {
        if (!response.ok) throw Error("The StepMania clap file could not be loaded.");
        return response.arrayBuffer();
      }).then(bytes => context.decodeAudioData(bytes));
      sample = await loading;
    } catch (error) {
      loading = null;
      if (!toggle.checked) return;
      toggle.checked = false;
      reset();
      $("clapError").textContent = "Claps unavailable. " + error.message;
    }
  }

  function schedule(p, second) {
    if (!toggle.checked || !sample || context.state !== "running") return;
    const now = context.currentTime;
    const until = Math.min(p.duration, second + .12 * p.rate);
    while (next < p.clapTimes.length && p.clapTimes[next] <= until) {
      const hit = p.clapTimes[next++];
      const delay = (hit - second) / p.rate;
      // Do not burst through skipped rows after seeking or a long frame.
      if (hit < from || delay < -.03) continue;
      const sound = context.createBufferSource();
      sound.buffer = sample;
      sound.connect(output);
      sound.onended = () => active.delete(sound);
      active.add(sound);
      sound.start(now + Math.max(0, delay));
    }
  }

  return {enable, reset, schedule};
}

// Compare the scheduled clap rows with the music alone. Playback, speed,
// the sound device and the optional clap sample never enter this analysis.
function createSyncCheck(seek) {
  const toggle = $("checkSync"), panel = $("syncReport"), sections = $("syncSections");
  let chart, task, cached;

  function reset(p) {
    task?.controller.abort();
    task?.worker?.terminate();
    task = null;
    chart = p;
    panel.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
    toggle.disabled = !p?.source.audio;
    toggle.title = toggle.disabled ? "This check needs local music." : "Compare tap times with accents in the music";
    sections.replaceChildren();
  }

  function message(summary, detail, kind = "") {
    panel.className = kind;
    $("syncResult").textContent = summary;
    $("syncDetail").textContent = detail;
  }

  function timingLabel(ms) {
    const amount = Math.round(Math.abs(ms) / 5) * 5;
    if (amount <= 5) return "Near beat";
    return amount + " ms " + (ms < 0 ? "early" : "late");
  }

  function show({overall, varying, total, sections:parts}) {
    if (varying) {
      message("Tap timing varies across the song", "Select a section and listen with Claps to compare.", "warn");
    } else if (!overall) {
      message("No clear timing match", "Accents may be weak or ambiguous. Listen with Claps to check by ear.");
    } else {
      const close = Math.abs(overall.offset) <= 20;
      const title = overall.repeated ? "Taps line up with recurring accents" :
        close ? "Taps look in sync" : "Taps appear about " + timingLabel(overall.offset);
      const count = pretty(overall.count) + " of " + pretty(total) + " tap rows";
      const detail = overall.repeated ? count + " land near accents. Several offsets fit." :
        count + (close ? " land near accents." : " match at this offset.") + " Estimate at 1×.";
      message(title, detail, close ? "good" : "warn");
    }
    parts.forEach((part, i) => {
      if (!part) return;
      const at = Math.max(0, part.at / 1000 - 1);
      const button = node("button", ["Start", "Middle", "End"][i]);
      button.append(node("small", part.repeated ? "Near beat" : timingLabel(part.offset)));
      button.title = "Seek to " + time(at) + " to check with Claps";
      button.onclick = () => seek(at);
      sections.append(button);
    });
  }

  toggle.onclick = async () => {
    const p = chart;
    if (!p?.source.audio || !panel.hidden) return reset(p);
    panel.hidden = false;
    toggle.setAttribute("aria-expanded", "true");
    const rows = [];
    for (const second of p.clapTimes) {
      if (second < 0 || second >= p.duration) continue;
      const beat = p.timing.beat(second);
      // Whole beats help distinguish the main pulse from subdivisions.
      rows.push({time:second * 1000, weight:Math.abs(beat - Math.round(beat)) < .001 ? 2 : 1});
    }
    if (rows.length < 8) {
      message("Too few taps to check", "Choose a chart with at least eight tap rows during the music.");
      return;
    }

    message("Checking tap timing…", "Comparing the chart with the local recording.");
    const job = task = {controller:new AbortController()};
    const audio = p.source.audio;
    function fail(reason) {
      if (task !== job) return;
      job.worker?.terminate();
      task = null;
      message("Could not check sync", reason + " Close and reopen Check sync to retry.", "warn");
    }
    try {
      // Cache only the accent times for the last recording, never the PCM.
      const data = {rows};
      if (cached?.audio === audio) {
        data.peaks = cached.peaks;
      } else {
        const response = await fetch("media/" + audio, {signal:job.controller.signal});
        if (!response.ok) throw Error("The local recording is unavailable.");
        const bytes = await response.arrayBuffer();
        if (job !== task) return;
        const context = new OfflineAudioContext(1, 1, 12000);
        const buffer = await context.decodeAudioData(bytes);
        if (job !== task) return;
        data.rate = buffer.sampleRate;
        data.channels = Array.from({length:buffer.numberOfChannels}, (_, i) => buffer.getChannelData(i).slice());
      }
      const worker = job.worker = new Worker("sync-worker.js", {type:"module"});
      worker.onerror = () => fail("Audio analysis failed. If you just updated, restart the manager.");
      worker.onmessage = ({data}) => {
        if (job !== task) return;
        worker.terminate();
        task = null;
        cached = {audio, peaks:data.peaks};
        show(data.result);
      };
      worker.postMessage(data, data.channels?.map(channel => channel.buffer) || []);
    } catch (error) {
      fail(error.message);
    }
  };
  return {reset};
}

function fillChartChoice(choice, charts) {
  if (!charts.length) throw Error("No supported charts here. Choose Dance Single, Solo or Double, or Pump Single or Double in an SSC, SMA, SM or DWI file.");
  const files = new Set(charts.map(chart => chart.file));
  for (const file of files) {
    const group = node("optgroup");
    group.label = file;
    const options = charts.filter(chart => chart.file === file);
    const order = ["dance-single", "dance-solo", "dance-double", "pump-single", "pump-double"];
    options.sort((a,b) => order.indexOf(a.layout) - order.indexOf(b.layout) || Number(a.meter) - Number(b.meter));
    for (const chart of options) {
      const layout = chart.layout.split("-").map(s => s[0].toUpperCase() + s.slice(1)).join(" ");
      const label = [layout, [chart.difficulty, chart.meter].filter(Boolean).join(" "),
        chart.description, files.size > 1 && file].filter(Boolean).join(" · ");
      group.append(new Option(label, chart.key));
    }
    choice.append(group);
  }
  const first = charts.filter(c => c.file === charts[0].file);
  const single = first.filter(c => c.layout === "dance-single");
  const pool = single.length ? single : first;
  const preferred = pool.find(c => c.difficulty.toLowerCase() === "medium") || pool[0];
  choice.value = edit.chartKey || preferred.key;
  if (!choice.value) choice.selectedIndex = 0;
  choice.disabled = false;
}

function createChartPreview() {
  const sync = createSyncCheck(setPosition);
  const choice = $("chartChoice"), panel = $("chartPanel"), bar = panel.querySelector(".chartBar");
  const music = $("chartAudio"), seek = $("chartSeek"), rate = $("chartRate");
  const canvas = $("dancer");
  const skinChoice = $("chartSkin");
  let preferredSkin = skinChoice.value;
  const unavailable = new Set();

  async function changeSkin(p) {
    const field = p.field;
    const game = p.chart.layout.split("-")[0];
    skinChoice.disabled = true;
    let source = preferredSkin, skin = null;
    while (source !== "simple") {
      skin = await loadNoteskin(game, source, field.angles);
      if (current !== p || field !== p.field) return;
      if (skin) break;
      unavailable.add(game + "/" + source);
      source = source === "stepmania" ? "smeditor" : "simple";
    }
    for (const option of skinChoice.options) {
      option.disabled = unavailable.has(game + "/" + option.value);
    }
    skinChoice.value = source;
    skinChoice.title = source === "smeditor" ? (game === "dance" ? "SMEditor · SM4" : "SMEditor · Fiesta")
                      : source === "stepmania" ? "StepMania default" : "Simple arrows";
    skinChoice.disabled = false;
    field.skin = skin;
    // The Simple choice is synchronous and may precede the first seek.
    if (p.offset !== undefined) {
      field.draw(position(p));
      sample(p);
    }
  }

  skinChoice.onchange = () => {
    if (!current?.field || skinChoice.disabled) return;
    preferredSkin = skinChoice.value;
    changeSkin(current);
  };
  const clapToggle = $("chartClaps"), claps = createClapAssist(clapToggle);
  clapToggle.onchange = () => {
    claps.reset(current?.field ? position(current) : 0);
    claps.enable();
  };
  const layouts = $("chartLayouts"), layoutButtons = layouts.querySelectorAll("button");
  const initialView = {azimuth:0, elevation:Math.PI/4, zoom:1};
  const style = $("footingStyle"), moveDialog = $("moveDialog");
  const moveKeys = ["swing", "crossed", "bracket"];
  let current = null, saving = Promise.resolve();
  const readMoves = () => Object.fromEntries(moveKeys.map(key => [key, $(key).value]));
  // A launcher still running the previous server can lack saved preferences.
  footing ??= {style:style.value, moves:readMoves()};
  style.value = footing.style;

  function changeFooting(moves) {
    const next = {style:style.value, moves};
    footing = next;
    // Plan immediately. Serialize writes so quick switches persist in order.
    saving = saving.then(() => request("footing", next)).then(() => {
      $("footingError").textContent = "";
    }, error => {
      $("footingError").textContent = "Using these choices for this session. Could not save preferences. " + error.message;
    });
    prepareDancer(current);
  }
  style.onchange = () => changeFooting(footing.moves);
  $("movePrefs").onclick = () => {
    const pump = current.chart.layout.startsWith("pump");
    $("styleHint").textContent = style.value + " · " + style.selectedOptions[0].title;
    $("pumpHint").hidden = !pump;
    $("swing").disabled = $("crossed").disabled = pump;
    for (const key of moveKeys) $(key).value = footing.moves[key];
    moveDialog.showModal();
  };
  $("cancelMoves").onclick = () => moveDialog.close();
  $("moveForm").onsubmit = event => {
    event.preventDefault();
    moveDialog.close();
    edit.allowedMoves.clear();
    changeFooting(readMoves());
  };

  function showMoves(conflict) {
    const notice = $("footingNotice");
    notice.hidden = !conflict && !edit.allowedMoves.size;
    if (notice.hidden) return;
    notice.classList.toggle("blocked", !!conflict);
    $("showBeat").hidden = $("allowMoves").hidden = !conflict;
    $("savedMoves").hidden = !edit.allowedMoves.size;
    const names = keys => keys.map(key => $(key + "Name").textContent).join(", ");
    if (conflict) {
      const beat = Number(conflict.beat.toFixed(3));
      $("footingNote").textContent = "Footing stops at beat " + beat + ". This passage requires " +
        names(conflict.moves).toLowerCase() + ".";
    } else {
      $("footingNote").textContent = "Allowed for this song · " + names([...edit.allowedMoves]);
    }
  }
  $("showBeat").onclick = () => {
    if (current.playing) $("chartPlay").click();
    setPosition(current.timing.seconds(current.conflict.beat));
  };
  $("allowMoves").onclick = () => {
    for (const key of current.conflict.moves) edit.allowedMoves.add(key);
    prepareDancer(current);
  };
  $("savedMoves").onclick = () => {
    edit.allowedMoves.clear();
    prepareDancer(current);
  };

  function stopPreview() {
    sync.reset();
    claps.reset();
    if (current) {
      cancelAnimationFrame(current.animation);
      current.worker?.terminate();
      current = null;
    }
    music.pause();
    music.removeAttribute("src");
    music.load();
    // Reset either kind of canvas without creating a context during cleanup.
    canvas.width = canvas.width;
    $("chartInfo").textContent = $("coaching").textContent = "";
    $("chartStage").hidden = layouts.hidden = bar.hidden = $("footingNotice").hidden = true;
    skinChoice.disabled = style.disabled = $("movePrefs").disabled = true;
  }

  async function loadChoices() {
    const pending = current = {};
    choice.replaceChildren();
    choice.disabled = true;
    $("chartMessage").textContent = "Reading charts…";
    try {
      const charts = await request("charts", {song:edit.song.id, stamp:edit.song.stamp});
      if (current !== pending) return;
      fillChartChoice(choice, charts);
      loadChart();
    } catch (error) {
      if (current === pending) $("chartMessage").textContent = error.message;
    }
  }

  // Both the field and Footnotes use the same ordered set of notes. Keep
  // the original untouched so switching back restores every Pump step.
  function setLayout(p, target) {
    const source = p.source;
    const columns = source.autogen?.[target];
    let chart = source;
    if (columns) {
      const notes = [];
      source.notes.forEach((note, i) => {
        if (columns[i] >= 0) notes.push({...note, col:columns[i]});
      });
      notes.sort((a, b) => a.beat - b.beat || a.col - b.col);
      chart = {layout:target, notes, points:source.points};
    }
    const steps = chart.notes.filter(n => n.type !== "Mine");
    // GameplayAssist plays once per judgable row, including lift, hold and
    // roll heads. Use the visible layout after AutoGen has removed steps.
    claps.reset(p.field ? position(p) : 0);
    p.clapTimes = [...new Set(steps.map(note => note.second))];
    sync.reset(p);
    p.field = new Field($("notes"), chart, p.timing);
    p.chart = chart;
    p.first = Math.max(0, steps[0].second - 1);
    $("chartStage").classList.toggle("double", chart.layout.endsWith("double"));
    $("chartInfo").textContent = pretty(steps.length) + " notes";
    if (source.autogen) {
      for (const button of layoutButtons) button.setAttribute("aria-pressed", String(button.value === target));
      const removed = p.originalCount - steps.length;
      const detail = columns ? "StepMania AutoGen · Preview only" : "Original chart";
      $("layoutInfo").textContent = p.field.count + " panels · " + detail +
        (removed ? " · " + pretty(removed) + (removed === 1 ? " note omitted" : " notes omitted") : "");
    }
    p.field.resize();
    changeSkin(p);
  }

  for (const button of layoutButtons) button.onclick = () => {
    const p = current;
    if (!p?.source?.autogen || button.getAttribute("aria-pressed") === "true") return;
    edit.pumpTarget = button.value;
    setLayout(p, button.value);
    prepareDancer(p);
    refresh(p);
  };

  choice.onchange = () => loadChart(current?.field ? position(current) : undefined);
  async function loadChart(start = 0) {
    stopPreview();
    const p = current = {view:{...initialView}, playing:false, ready:false};
    $("chartMessage").textContent = "Reading steps and music…";
    edit.chartKey = choice.value;
    try {
      const chart = await request("chart", {song:edit.song.id, stamp:edit.song.stamp, key:choice.value});
      if (current !== p) return;
      $("where").textContent = edit.song.path + " / " + chart.file;
      const timing = p.timing = chartTiming(chart.points);
      p.source = chart;
      p.originalCount = 0;
      let lastSecond = -Infinity;
      for (const note of chart.notes) {
        note.second = timing.seconds(note.beat);
        if (note.type !== "Mine") p.originalCount++;
        if (!chart.duration) {
          const end = note.hold ? timing.seconds(note.beat + note.hold) : note.second;
          lastSecond = Math.max(lastSecond, end);
        }
      }
      // Keep the same silent timeline even if AutoGen omits a final step.
      p.duration = chart.duration || Math.max(1, lastSecond + 2);
      p.rate = Number(rate.value);
      p.sound = !!chart.audio;
      seek.max = p.duration;
      $("chartMessage").textContent = chart.music_error ? chart.music_error + " Previewing without music." : "";
      $("chartStage").hidden = bar.hidden = false;
      layouts.hidden = !chart.autogen;
      let target = "";
      if (chart.autogen) {
        for (const button of layoutButtons) {
          const map = chart.autogen[button.value];
          button.disabled = !!button.value && !chart.notes.some((n, i) => n.type !== "Mine" && map?.[i] >= 0);
          button.title = button.disabled ? "AutoGen could not keep any playable steps in this layout." : "";
          if (!button.disabled && button.value === edit.pumpTarget) target = button.value;
        }
      }
      setLayout(p, target);
      if (p.sound) {
        music.src = "media/" + chart.audio;
        music.playbackRate = p.rate;
      }
      setPosition(start);
      style.disabled = $("movePrefs").disabled = false;
      prepareDancer(p);
    } catch (error) {
      if (current === p) {
        stopPreview();
        $("chartMessage").textContent = "Cannot preview this chart. " + error.message;
      }
    }
  }

  // Some browsers can draw to a regular canvas but refuse a bitmap renderer.
  function frameRenderer() {
    let bitmap;
    try { bitmap = canvas.getContext("bitmaprenderer"); } catch { /* Use 2D below. */ }
    if (bitmap) return frame => bitmap.transferFromImageBitmap(frame);
    const ctx = canvas.getContext("2d");
    if (!ctx) throw Error("Cannot create a drawing surface for the dancer.");
    return frame => {
      if (canvas.width !== frame.width || canvas.height !== frame.height) {
        canvas.width = frame.width;
        canvas.height = frame.height;
      }
      ctx.globalCompositeOperation = "copy";
      ctx.drawImage(frame, 0, 0);
    };
  }

  // Only replace the planner. Audio, note field, camera and position stay live.
  function prepareDancer(p) {
    const {chart} = p;
    p.worker?.terminate();
    p.worker = null;
    p.ready = p.pending = false;
    p.sentSkin = null;
    p.dirty = true;
    p.conflict = null;
    canvas.width = canvas.width;
    $("coaching").textContent = $("fastSteps").textContent = "";
    $("danceStatus").textContent = "Planning Footnotes steps…";
    showMoves(null);
    let worker = null;
    const fail = message => {
      if (current !== p || worker !== p.worker) return;
      worker?.terminate();
      p.worker = null;
      p.ready = false;
      $("danceStatus").textContent = message + " The chart is still available.";
    };
    try {
      const draw = frameRenderer();
      worker = p.worker = new Worker("dance-worker.js", {type:"module"});
      worker.onerror = () => fail("Could not load the Footnotes dancer.");
      worker.onmessage = ({data}) => {
        if (current !== p || worker !== p.worker) return data.frame?.close();
        if (data.error) return fail(data.error);
        if (data.plan) {
          const {ready, conflict, fastSteps} = data.plan;
          p.conflict = conflict;
          showMoves(conflict);
          if (!ready) return fail("The first step requires an excluded move.");
          p.ready = true;
          if (!conflict && !data.plan.padOnly) $("fastSteps").textContent = fastSteps === 1 ? "1 fast step" : pretty(fastSteps) + " fast steps";
        } else {
          p.pending = false;
          $("danceStatus").textContent = "";
          try {
            draw(data.frame);
          } catch (error) {
            return fail(error.message);
          } finally {
            data.frame.close();
          }
          $("coaching").textContent = data.warning || data.coaching || "Drag to rotate · Scroll to zoom";
          $("coaching").classList.toggle("warn", !!data.warning);
        }
        if (p.dirty) sample(p);
      };
      const moves = {...footing.moves};
      for (const key of edit.allowedMoves) moves[key] = "allow";
      worker.postMessage({footing:{style:footing.style, moves},
        chart:{layout:chart.layout, notes:chart.notes, points:chart.points, end:p.duration, rate:p.rate}});
    } catch (error) { fail(error.message); }
  }

  // Keep just one outstanding frame. A seek during a slow frame replaces the
  // pending position instead of queuing a series of outdated poses.
  function sample(p) {
    p.dirty = true;
    if (!p.ready || p.pending) return;
    p.dirty = false;
    p.pending = true;
    const scale = Math.min(1.65, 1080/canvas.clientWidth, 900/canvas.clientHeight);
    // Send panel pixels once per skin change, never on every animation frame.
    const skin = p.field.skin || null;
    const panels = p.sentSkin === skin ? undefined : skin?.panels || null;
    p.sentSkin = skin;
    p.worker.postMessage({second:position(p), panels, view:{...p.view,
      width:Math.max(2, Math.round(canvas.clientWidth*scale)),
      height:Math.max(2, Math.round(canvas.clientHeight*scale))}});
  }

  // The local audio is the master clock. A monotonic clock substitutes for it
  // only when the selected chart has no playable local audio.
  function position(p) {
    if (p.sound) return music.currentTime;
    const elapsed = p.playing ? (performance.now() - p.started)/1000 * p.rate : 0;
    return Math.min(p.duration, p.offset + elapsed);
  }

  function refresh(p) {
    cancelAnimationFrame(p.animation);
    const second = position(p);
    if (!p.sound && second >= p.duration) {
      p.offset = p.duration;
      p.playing = false;
    }
    if (!p.playing || (p.sound && (music.paused || music.seeking || music.readyState < 3))) {
      claps.reset(second);
    } else {
      claps.schedule(p, second);
    }
    seek.value = second;
    $("chartClock").textContent = time(second) + " / " + time(p.duration);
    $("chartPlay").textContent = p.playing ? "Ⅱ Pause" : "▶ Play";
    $("beatInfo").textContent = "Beat " + Math.max(0, p.timing.beat(second)).toFixed(1) +
      " · " + Math.round(p.timing.bpm(second)) + " BPM";
    p.field.draw(second);
    sample(p);
    if (p.playing) p.animation = requestAnimationFrame(() => refresh(p));
  }

  function setPosition(second) {
    const p = current;
    if (!p?.field) return;
    p.offset = Math.min(p.duration, Math.max(0, second));
    p.started = performance.now();
    claps.reset(p.offset);
    if (p.sound) music.currentTime = p.offset;
    refresh(p);
  }
  seek.oninput = () => setPosition(seek.valueAsNumber);
  $("firstStep").onclick = () => setPosition(current.first);
  rate.onchange = () => {
    const p = current;
    const nextRate = Number(rate.value);
    if (!p?.field || p.rate === nextRate) return;
    p.offset = position(p);
    p.started = performance.now();
    claps.reset(p.offset);
    music.playbackRate = p.rate = nextRate;
    // Footnotes measures the hold release window and foot speed in real time.
    prepareDancer(p);
  };
  $("chartPlay").onclick = () => {
    const p = current;
    if (!p?.field) return;
    if (p.playing) {
      p.offset = position(p);
      music.pause();
      p.playing = false;
    } else {
      if (music.ended || position(p) >= p.duration) setPosition(0);
      p.started = performance.now();
      claps.enable();
      p.playing = true;
      if (p.sound) music.play().catch(error => {
        if (current !== p || error.name === "AbortError" || !p.sound) return;
        p.playing = false;
        $("chartMessage").textContent = error.message;
        refresh(p);
      });
    }
    refresh(p);
  };
  music.onwaiting = () => {
    if (current?.sound) claps.reset(music.currentTime);
  };
  music.onended = () => {
    if (!current?.sound) return;
    current.playing = false;
    refresh(current);
  };
  music.onerror = () => {
    const p = current;
    if (!p?.sound || !music.error) return;
    p.sound = false;
    $("chartMessage").textContent = "Cannot play this audio. Previewing without music.";
    setPosition(seek.valueAsNumber);
  };
  music.onloadedmetadata = () => {
    if (!current?.sound || !Number.isFinite(music.duration)) return;
    current.duration = music.duration;
    seek.max = music.duration;
    music.playbackRate = current.rate;
    refresh(current);
  };
  music.onseeked = () => { if (current?.sound) refresh(current); };

  new ResizeObserver(() => {
    if (!current?.field || panel.hidden) return;
    current.field.resize();
    refresh(current);
  }).observe($("chartStage"));

  $("resetView").onclick = () => {
    current.view = {...initialView};
    sample(current);
  };
  canvas.onpointerdown = event => canvas.setPointerCapture(event.pointerId);
  canvas.onpointermove = event => {
    if (!canvas.hasPointerCapture(event.pointerId) || !current?.field) return;
    const view = current.view;
    view.azimuth -= event.movementX*.012;
    view.elevation = Math.max(.08, Math.min(1.31, view.elevation + event.movementY*.008));
    sample(current);
  };
  canvas.addEventListener("wheel", event => {
    if (!current?.field) return;
    event.preventDefault();
    const view = current.view;
    view.zoom = Math.max(.6, Math.min(2.4, view.zoom * Math.exp(-event.deltaY*.001)));
    sample(current);
  }, {passive:false});

  return {open:loadChoices, close:stopPreview};
}
