function createChartPreview() {
  const choice = $("chartChoice"), panel = $("chartPanel"), bar = panel.querySelector(".chartBar");
  const music = $("chartAudio"), seek = $("chartSeek"), rate = $("chartRate");
  const canvas = $("dancer");
  const initialView = {azimuth:0, elevation:Math.PI/4, zoom:1};
  let current = null;

  function stopPreview() {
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
    $("chartStage").hidden = bar.hidden = true;
  }

  function close() {
    if (edit && current?.field) edit.chartTime = position(current);
    stopPreview();
  }

  async function loadChoices() {
    const pending = current = {};
    choice.replaceChildren();
    choice.disabled = true;
    $("chartMessage").textContent = "Reading charts…";
    try {
      const charts = await request("charts", {song:edit.song.id});
      if (current !== pending) return;
      if (!charts.length) throw Error("No supported charts here. Choose an SM or SSC song with Dance or Pump Single or Double steps.");
      const files = new Set(charts.map(chart => chart.file));
      for (const file of files) {
        const group = node("optgroup");
        group.label = file;
        const options = charts.filter(chart => chart.file === file);
        const layouts = ["dance-single", "dance-double", "pump-single", "pump-double"];
        options.sort((a,b) => layouts.indexOf(a.layout) - layouts.indexOf(b.layout) || Number(a.meter) - Number(b.meter));
        for (const chart of options) {
          const style = chart.layout.split("-").map(s => s[0].toUpperCase() + s.slice(1)).join(" ");
          const label = [style, [chart.difficulty, chart.meter].filter(Boolean).join(" "),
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
      loadChart(edit.chartTime);
    } catch (error) {
      if (current === pending) $("chartMessage").textContent = error.message;
    }
  }

  choice.onchange = () => loadChart(current?.field ? position(current) : undefined);
  async function loadChart(start) {
    stopPreview();
    const p = current = {view:{...initialView}, playing:false, ready:false};
    $("chartMessage").textContent = "Reading steps and music…";
    edit.chartKey = choice.value;
    try {
      const chart = await request("chart", {song:edit.song.id, key:choice.value});
      if (current !== p) return;
      $("where").textContent = edit.song.path + " / " + chart.file;
      const timing = p.timing = chartTiming(chart.points);
      for (const note of chart.notes) note.second = timing.seconds(note.beat);
      const steps = chart.notes.filter(n => n.type !== "Mine");
      p.field = new Field($("notes"), chart, timing);
      p.first = Math.max(0, steps[0].second - 1);
      p.duration = chart.duration || Math.max(1, p.field.duration + 2);
      p.rate = Number(rate.value);
      p.sound = !!chart.audio;
      seek.max = p.duration;
      $("chartInfo").textContent = pretty(steps.length) + " notes";
      $("chartMessage").textContent = chart.music_error ? chart.music_error + " Previewing silently." : "";
      $("chartStage").classList.toggle("double", chart.layout.endsWith("double"));
      $("chartStage").hidden = bar.hidden = false;
      if (p.sound) {
        music.src = "media/" + chart.audio;
        music.playbackRate = p.rate;
      }
      p.field.resize();
      setPosition(start ?? p.first);
      prepareDancer(p, chart);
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

  function prepareDancer(p, chart) {
    $("danceStatus").textContent = "Planning Footnotes steps…";
    const fail = message => {
      if (current !== p) return;
      p.worker?.terminate();
      p.ready = false;
      $("danceStatus").textContent = message + " The chart is still available.";
    };
    try {
      const draw = frameRenderer();
      const worker = p.worker = new Worker("dance-worker.js", {type:"module"});
      worker.onerror = () => fail("Could not load the Footnotes dancer.");
      worker.onmessage = ({data}) => {
        if (current !== p) return data.frame?.close();
        if (data.error) return fail(data.error);
        if (data.ready) {
          p.ready = true;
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
      // Speed is a review control. Show the same planned footwork in slow motion.
      worker.postMessage({chart:{layout:chart.layout, notes:chart.notes, points:chart.points,
        end:p.duration, rate:1}});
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
    p.worker.postMessage({second:position(p), view:{...p.view,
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
    if (p.sound) music.currentTime = p.offset;
    refresh(p);
  }
  seek.oninput = () => setPosition(seek.valueAsNumber);
  $("firstStep").onclick = () => setPosition(current.first);
  rate.onchange = () => {
    const p = current;
    if (!p?.field) return;
    p.offset = position(p);
    p.started = performance.now();
    music.playbackRate = p.rate = Number(rate.value);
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
  music.onended = () => {
    if (!current?.sound) return;
    current.playing = false;
    refresh(current);
  };
  music.onerror = () => {
    const p = current;
    if (!p?.sound || !music.error) return;
    p.sound = false;
    $("chartMessage").textContent = "Cannot play this audio. Previewing silently.";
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

  return {open:loadChoices, close};
}
