// Run via browser_smoke.py, which owns the test server, media and disposable Chrome profile.
const {spawn} = require("node:child_process");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const [browser, url, localFile, mode] = process.argv.slice(2);
const chrome = spawn(browser, [
  "--headless", "--log-level=3", "--user-data-dir=" + process.cwd() + "/profile", "--remote-debugging-pipe",
  "--disable-background-networking", "--no-first-run", "--no-default-browser-check",
  "--disable-extensions", "--disable-component-update", "--disable-sync", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1" + (mode === "online" ? ", EXCLUDE i.ytimg.com" : ""),
  "about:blank"
], {stdio:["ignore", "ignore", "inherit", "pipe", "pipe"]});

let id = 0, sessionId, buffer = "";
const pending = new Map(), embeds = [], dialogs = [];
function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    pending.set(++id, {resolve, reject});
    chrome.stdio[3].write(JSON.stringify({id, method, params, sessionId}) + "\0");
  });
}
chrome.stdio[4].setEncoding("utf-8");
chrome.stdio[4].on("data", chunk => {
  buffer += chunk;
  while (buffer.includes("\0")) {
    const end = buffer.indexOf("\0");
    const msg = JSON.parse(buffer.slice(0, end));
    buffer = buffer.slice(end + 1);
    if (msg.id) {
      const p = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) p.reject(msg.error);
      else p.resolve(msg.result);
    } else if (msg.method === "Fetch.requestPaused") {
      // Serve a blocked embed locally so this test needs no external player or video.
      const {requestId, request} = msg.params;
      embeds.push(request);
      send("Fetch.fulfillRequest", {requestId, responseCode:200,
        responseHeaders:[{name:"Content-Type", value:"text/html"}],
        body:Buffer.from("<p>Embedding unavailable</p>").toString("base64")});
    } else if (msg.method === "Page.javascriptDialogOpening") {
      dialogs.push(msg.params.type);
      send("Page.handleJavaScriptDialog", {accept:true});
    }
  }
});
async function evaluate(expression) {
  const result = await send("Runtime.evaluate", {expression, userGesture:true, returnByValue:true});
  if (result.exceptionDetails) throw Error(result.exceptionDetails.exception.description);
  return result.result.value;
}
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function waitFor(expression) {
  for (let i = 0; i < 300; i++) {
    if (await evaluate(expression)) return;
    await sleep(150);
  }
  throw Error("Timeout for " + expression + " " + await evaluate("document.body.innerText.slice(-500)"));
}

function clickButton(id) {
  return clickSelector("#" + id);
}
async function clickSelector(selector) {
  const point = await evaluate("(() => {const b = document.querySelector(" + JSON.stringify(selector) + "); b.scrollIntoView({block:'nearest'});" +
    "const r = b.getBoundingClientRect(); return {x:r.left+r.width/2, y:r.top+r.height/2};})()");
  for (const type of ["mousePressed", "mouseReleased"])
    await send("Input.dispatchMouseEvent", {type, ...point, button:"left", clickCount:1});
}

async function seekSong(seconds) {
  await evaluate("songSeek.value=" + seconds + "; songSeek.dispatchEvent(new Event('input'))");
  await waitFor("!audio.seeking && !video.seeking");
}

async function checkSyncOption(checked, disabled = false) {
  assert.deepEqual(await evaluate("[$('music').getClientRects().length, $('music').checked, $('music').disabled]"),
    [1, checked, disabled]);
}

async function checkInstallButton(enabled, canExport = true) {
  // HTMLElement.click() alone would also work on a completely hidden button.
  const state = await evaluate(`(() => {
    const install = $("install"), r = install.getBoundingClientRect();
    return [document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === install,
      !install.disabled, !!$("export").getClientRects().length && !!$("export").href];
  })()`);
  assert.deepEqual(state, [true, enabled, canExport], "The correct installation and export controls should be visible");
}

async function uploadVideo(file) {
  const {root} = await send("DOM.getDocument");
  const {nodeId} = await send("DOM.querySelector", {nodeId:root.nodeId, selector:"#upload"});
  await send("DOM.setFileInputFiles", {nodeId, files:[file]});
}

async function testFullInstall() {
  const path = require("node:path");
  const before = dialogs.length;
  assert.equal(await evaluate("searchLibrary('title','Test Song')"), 1);
  await clickSelector(".card");
  await waitFor("edit && !edit.busy && edit.detail.audio");
  const original = path.join(path.dirname(localFile), "demo.mp4");
  await uploadVideo(original);
  await waitFor("!edit.busy && edit.source && video.readyState>=2");
  await checkInstallButton(true, false);
  assert.ok(await evaluate("!edit.cut && $('install').innerText==='Install full video' && $('fade').checked && end()<edit.source.duration"));
  await evaluate("$('start').value=.5; $('start').dispatchEvent(new Event('input'))");
  assert.ok(await evaluate("$('review').hidden && $('install').disabled"));
  await clickButton("reset");
  await clickButton("install");
  await waitFor("!edit && rows[0].kind==='Managed'");
  const installed = path.join(path.dirname(localFile), await evaluate("rows[0].video"));
  assert.ok(fs.readFileSync(original).equals(fs.readFileSync(installed)));
  assert.equal(dialogs.length, before);
  await clickSelector(".card");
  await waitFor("edit && !edit.busy && !$('undo').hidden");
  await clickButton("undo");
  await waitFor("!edit && rows[0].video==='demo.mp4'");
  assert.ok(!fs.existsSync(installed));
  assert.deepEqual(dialogs.slice(before), ["confirm"]);
  await clickButton("clear");
}

async function testMoviePlayback() {
  assert.equal(await evaluate("searchLibrary('title','Test Song')"), 1);
  const open = async () => {
    await clickSelector(".card");
    await waitFor("edit && !edit.busy && edit.detail.audio && !songSeek.disabled");
  };
  await open();
  assert.ok(await evaluate("$('syncOption').nextElementSibling.contains($('loop')) && !$('loop').disabled"));
  assert.deepEqual(await evaluate("[movieSeconds.valueAsNumber, movieBeat.valueAsNumber, $('loop').checked]"),
    [-.25, 0, false]);
  // The song switches from 120 to 150 BPM at beat 8. Ignore split step timing.
  await evaluate("movieSeconds.value=4.55; movieSeconds.dispatchEvent(new Event('input'))");
  assert.equal(await evaluate("movieBeat.valueAsNumber"), 10);
  await evaluate("movieBeat.value=20; movieBeat.dispatchEvent(new Event('input'))");
  assert.ok(await evaluate("$('install').disabled && $('movieHint').innerText.includes('before the song ends')"));
  await clickButton("movieReset");
  assert.ok(await evaluate("$('review').hidden && movieBeat.valueAsNumber===0"));
  await seekSong(1.5);
  await clickButton("movieHere");
  await clickButton("loop");
  assert.deepEqual(await evaluate("[movieSeconds.valueAsNumber, movieBeat.valueAsNumber, $('loop').checked]"),
    [1.5, 3.5, true]);
  assert.ok(await evaluate("!edit.source && !$('install').disabled && $('install').innerText==='Save playback'"));
  await clickSelector("#current .source");
  await waitFor("!edit.busy && edit.source && video.readyState>=2");
  assert.ok(await evaluate("$('install').innerText==='Save playback' && videoAt(1)===null && videoAt(2)===.5"));
  await clickButton("install");
  await waitFor("!edit && rows[0].movie_beat===3.5 && rows[0].video==='demo.mp4'");
  await open();
  assert.ok(await evaluate("$('loop').checked && movieSeconds.valueAsNumber===1.5 && $('undo').innerText==='Undo playback changes'"));
  await clickButton("undo");
  await waitFor("!edit && rows[0].movie_beat===0");
  await open();
  await clickSelector("#current .source");
  await waitFor("!edit.busy && edit.source && video.readyState>=2");
  await evaluate("$('start').value=1; $('end').value=1.8; $('end').dispatchEvent(new Event('input'))");
  await clickButton("loop");
  assert.ok(await evaluate("!$('length').classList.contains('warn')"));
  await clickButton("music");
  await seekSong(1);
  await clickButton("playCut");
  await waitFor("!video.paused && video.currentTime>1.25");
  await waitFor("!video.paused && video.currentTime<1.2");
  assert.ok(await evaluate("audio.paused && Math.abs(audio.currentTime-1)<.01"));
  await clickButton("music");
  await waitFor("!video.paused && !audio.paused && audio.currentTime>1.8 && video.currentTime<1.82");
  await seekSong(4.1);
  await waitFor("!audio.paused && audio.currentTime>=4.1 && !video.paused && video.currentTime<1.82");
  await clickButton("playCut");
  await waitFor("video.paused && audio.paused");
  await clickButton("render");
  await waitFor("!edit.busy && edit.cut && video.readyState>=2");
  const ref = await evaluate("edit.cut.ref");
  await seekSong(1);
  await clickButton("movieHere");
  await clickButton("replayCut");
  await waitFor("!video.paused && !audio.paused && audio.currentTime>2.7 && video.currentTime<.85");
  await clickButton("loop");
  assert.ok(await evaluate("videoAt(2)===null && !$('install').disabled"));
  await clickButton("loop");
  assert.equal(await evaluate("edit.cut.ref"), ref);
  await waitFor("!video.paused && audio.currentTime>3.5");
  await seekSong(5.7);
  await waitFor("audio.paused && video.paused && audio.currentTime>5.8");
  await clickButton("install");
  await waitFor("!edit && rows[0].kind==='Managed' && rows[0].movie_beat===2.5");
  await open();
  assert.ok(await evaluate("$('loop').checked && movieSeconds.valueAsNumber===1"));
  await clickButton("undo");
  await waitFor("!edit && rows[0].video==='demo.mp4'");
  await clickButton("clear");
}

async function testCenteredMovie() {
  assert.equal(await evaluate("searchLibrary('title','Fixture 0014')"), 1);
  await clickSelector(".card");
  await waitFor("edit && !edit.busy && edit.detail.audio");
  assert.ok(await evaluate("!edit.song.block && $('loop').checked"));
  await clickSelector("#current .source");
  await waitFor("!edit.busy && edit.source && video.readyState>=2");
  await clickButton("render");
  await waitFor("!edit.busy && edit.cut && video.readyState>=2");
  await checkInstallButton(true);
  assert.ok(await evaluate("$('change').innerText.includes('keeps the Centered effect')"));
  await clickButton("loop");
  assert.ok(await evaluate("$('change').innerText.includes('replaces Centered with StretchNoLoop')"));
  await clickButton("loop");
  await clickButton("install");
  await waitFor("!edit && rows[0].kind==='Managed'");
  await clickSelector(".card");
  await waitFor("edit && !edit.busy && !$('undo').hidden");
  assert.ok(await evaluate("edit.detail.playback.effect==='centered' && $('loop').checked"));
  await clickButton("undo");
  await waitFor("!edit && rows[0].video==='Scene.avi' && rows[0].movies.length===1");
  await clickButton("clear");
}

async function testEarlyMovie() {
  assert.equal(await evaluate("searchLibrary('title','Fixture 0012')"), 1);
  await clickSelector(".card");
  await waitFor("edit && !edit.busy && edit.detail.audio");
  await clickSelector("#current .source");
  await waitFor("!edit.busy && edit.source && video.readyState>=2");
  assert.ok(await evaluate("!$('review').hidden && !$('install').disabled && $('install').innerText==='Install full video'"));
  await evaluate("$('start').value=1.2; $('start').dispatchEvent(new Event('input'))");
  const lead = 23 / 48 * 60 / 126 - .221;
  assert.ok(await evaluate("!$('loop').checked && videoAt(6)===null"));
  await evaluate("movieBeat.value=12; movieBeat.dispatchEvent(new Event('input'))");
  assert.ok(await evaluate("$('movieHint').innerText.includes('before the image')"));
  await clickButton("movieReset");
  assert.ok(Math.abs(await evaluate("videoAt(1)") - (2.2 + lead)) < .00001);
  await clickButton("render");
  await waitFor("!edit.busy && edit.cut && video.readyState>=2");
  await checkInstallButton(true);
  assert.ok(Math.abs(await evaluate("videoAt(1)") - (1 + lead)) < .00001);
  assert.ok(await evaluate("$('change').innerText.includes('-0.483') && $('change').innerText.includes('Timed images')"));
  await clickButton("install");
  await waitFor("!edit && rows[0].kind==='Managed' && rows[0].movie_beat===-.483");
  assert.ok(await evaluate("rows[0].targets[0]===rows[0].video && rows[0].targets[1]==='Ending.png'"));
  await clickSelector(".card");
  await waitFor("edit && !edit.busy && !$('undo').hidden");
  await clickButton("undo");
  await waitFor("!edit && rows[0].video==='Intro.mp4' && rows[0].movies.length===1");
  assert.deepEqual(await evaluate("rows[0].targets"), ["Intro.mp4", "Ending.png"]);
  await clickButton("clear");
}

async function testRepeatedSma() {
  assert.equal(await evaluate("searchLibrary('title','Fixture 0016')"), 1);
  await clickSelector(".card");
  await waitFor("edit && !edit.busy && edit.detail.audio");
  assert.ok(await evaluate("edit.song.chart==='Movie.sma' && $('installNotice').hidden"));
  assert.ok(await evaluate("$('movieHint').innerText.includes('2 times') && $('loop').disabled && movieBeat.disabled"));
  await clickSelector("#current .source");
  await waitFor("!edit.busy && edit.source && video.readyState>=2");
  assert.ok(await evaluate("$('change').innerText.includes('replace the same movie at 2 cues') && !$('install').disabled"));
  await clickButton("install");
  await waitFor("!edit && rows[0].kind==='Managed'");
  assert.ok(await evaluate("rows[0].targets[0]===rows[0].video && rows[0].targets[2]===rows[0].video"));
  assert.ok(await evaluate("rows[0].targets[1]==='black.png' && rows[0].chart==='Movie.sma'"));
  await clickSelector(".card");
  await waitFor("edit && !edit.busy && !$('undo').hidden");
  await clickButton("undo");
  await waitFor("!edit && rows[0].video==='Scene.mp4'");
  assert.deepEqual(await evaluate("rows[0].targets"), ["Scene.mp4","black.png","Scene.mp4"]);
  await clickButton("clear");
}

async function testDwiInstall() {
  const before = dialogs.length;
  for (const index of [4, 2]) {
    assert.equal(await evaluate("searchLibrary('title','Fixture 000" + index + "')"), 1);
    if (index === 4) {
      await clickSelector('#kinds button[title="Export only"]');
      assert.ok(await evaluate("rows.length===1 && document.querySelector('.card .flag').innerText==='Export only'"));
    }
    await clickSelector(".card");
    await waitFor("edit && !edit.busy && edit.detail.audio");
    assert.equal(await evaluate("Number(edit.song.offset)"), -.25);
    assert.equal(await evaluate("$('installNotice').hidden"), index === 2);
    if (index === 4)
      assert.ok(await evaluate("$('installNotice').innerText.includes('several movies') && $('render').innerText==='Prepare for export'"));
    assert.ok(await evaluate("$('loop').disabled && movieSeconds.disabled && movieBeat.disabled"));
    await clickSelector("#current .source");
    await waitFor("!edit.busy && edit.source && video.readyState>=2");
    await clickButton("render");
    await waitFor("!edit.busy && edit.cut && video.readyState>=2");
    await checkInstallButton(index === 2);
    if (index === 4) {
      assert.ok(await evaluate("$('change').innerText.includes('several movies')"));
      await clickButton("install");
      assert.ok(await evaluate("dialog.open && !edit.busy && edit.cut && $('install').disabled"));
      await clickButton("close");
      await waitFor("!edit");
      await clickButton("clear");
      continue;
    }
    assert.ok(await evaluate("$('change').innerText.includes('Pack.mp4') && $('change').innerText.includes('DWI file stays unchanged')"));
    await clickButton("install");
    await waitFor("!edit && rows[0].kind==='Managed' && rows[0].movies.length===1");
    assert.equal(dialogs.length, before);
    await clickSelector(".card");
    await waitFor("edit && !edit.busy && !$('undo').hidden");
    await clickButton("undo");
    await waitFor("!edit && rows[0].video==='Pack.mp4' && rows[0].movies.length===1");
    assert.deepEqual(dialogs.slice(before), ["confirm"]);
  }
  await clickButton("clear");
}

async function testVideoSync() {
  await checkSyncOption(true);
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('.songbar button')].map(b =>
    !b.textContent.trim() && b.querySelector('svg[aria-hidden=true]')?.getBoundingClientRect().width>0 &&
    b.getAttribute('aria-label')===b.title && b.title)`), ["Play song", "Replay song", "Play cut", "Replay cut"]);
  assert.ok(await evaluate("$('fade').parentElement.nextElementSibling===$('syncOption')"));
  const together = "!video.paused && !audio.paused && Math.abs(video.currentTime-audio.currentTime-.25)<.2";
  await clickButton("playCut");
  await waitFor(together + " && audio.currentTime>.1");
  assert.ok(await evaluate(`$('playSong').title==='Pause song' && $('playCut').title==='Pause cut' &&
    [...document.querySelectorAll('.playback .action')].every(icon => icon.getAttribute('href')==='#pauseIcon')`));
  await clickButton("music");
  await waitFor("!video.paused && audio.paused");
  await seekSong(4);
  await clickButton("music");
  await waitFor(together);
  await clickButton("playCut");
  await waitFor("video.paused && audio.paused");

  // Starting from the song uses the current slider position.
  await seekSong(1.5);
  await clickButton("playSong");
  await waitFor(together + " && audio.currentTime>1.5");
  await clickButton("replaySong");
  await waitFor(together + " && audio.currentTime<1");
  await clickButton("playSong");
  await waitFor("video.paused && audio.paused");

  // The video's native controls also start, seek and pause the song.
  await evaluate("video.play()");
  await waitFor(together);
  await evaluate("video.currentTime=3.25; video.playbackRate=.5");
  await waitFor(together + " && audio.currentTime>=3 && audio.playbackRate===.5");
  await evaluate("video.pause(); video.playbackRate=1");
  await waitFor("audio.paused && audio.playbackRate===1");

  // With a negative offset, the song begins before the first video frame.
  const offset = await evaluate("edit.song.offset");
  await evaluate("edit.song.offset=-.5");
  await seekSong(0);
  await clickButton("playSong");
  await waitFor("!video.paused && !audio.paused && audio.currentTime>.5 && Math.abs(video.currentTime-audio.currentTime+.5)<.2");
  await clickButton("playSong");
  await waitFor("video.paused && audio.paused");
  await evaluate("edit.song.offset=" + JSON.stringify(offset));
}

async function independentPlayback() {
  await checkSyncOption(false);
  await seekSong(2.1);
  await evaluate("$('playCut').click()");
  await waitFor("edit.playing && !video.paused && video.currentTime>0.1");
  assert.ok(await evaluate("audio.paused && Math.abs(audio.currentTime-2.1)<0.05"));
  await seekSong(4.4);
  assert.ok(await evaluate("!video.paused && video.currentTime<2"));
  await evaluate("$('playSong').click()");
  await waitFor("!audio.paused && audio.currentTime>4.5");
  assert.ok(await evaluate("!video.paused"));
  await evaluate("video.currentTime=2.7");
  await waitFor("!video.seeking");
  await evaluate("$('from').click()");
  assert.ok(await evaluate("video.paused && !audio.paused && audio.currentTime>4.5"));
  await evaluate("$('playSong').click()");
  await waitFor("audio.paused");
}

async function testCutControls() {
  // The same 2.4–5.7 s selection starts at 2.4 in the source and 0 in the rendered file.
  const first = await evaluate("edit.previewCut ? 0 : 2.4");
  await clickButton("music");
  await seekSong(2);
  await clickButton("playCut");
  await waitFor("!video.paused && video.currentTime>" + (first + .1));
  await evaluate("video.currentTime=" + (first + 1.5));
  await waitFor("!video.seeking");
  await clickButton("playCut");
  await waitFor("video.paused && $('playCut').title==='Play cut'");
  const paused = await evaluate("video.currentTime");
  await clickButton("playCut");
  await waitFor("!video.paused && !video.seeking");
  assert.ok(Math.abs(await evaluate("video.currentTime") - paused) < .7);
  await clickButton("replayCut");
  await waitFor("!video.paused && !video.seeking && Math.abs(video.currentTime-" + first + ")<.7");
  assert.ok(await evaluate("audio.paused && Math.abs(audio.currentTime-2)<.05"));
  await clickButton("playCut");
  // Starting the song alone leaves the paused cut in place until sync is re-enabled.
  const held = await evaluate("video.currentTime");
  await clickButton("replaySong");
  await waitFor("!audio.paused && audio.currentTime<1");
  assert.ok(await evaluate("video.paused && video.currentTime===" + held));
  await clickButton("music");
  await waitFor("!video.paused && !audio.paused && Math.abs(video.currentTime-audio.currentTime-.25-" + first + ")<.2");
  await clickButton("replayCut");
  await waitFor("!video.paused && !audio.paused && audio.currentTime<1");
}

async function testVideoSearch() {
  const title = "Candidate 1 — Official music video with an extended introduction and a live dance performance";
  const channel = "ExtraLongChannelNameWithoutSpacesForTestingFullVideoDetails";
  await send("Fetch.enable", {patterns:[{urlPattern:"https://www.youtube-nocookie.com/embed/*"}]});
  const state = "[edit.label, start(), end(), audio.currentTime, video.currentTime, video.currentSrc, syncToggle.checked, $('fade').checked, edit.cut]";
  const before = await evaluate(state);
  // Append while quality checks are pending. Simulate a transient failure
  // and a ranking change that repeats a video on the next page.
  await evaluate(`{
    const original = window.fetch;
    window.checks = [];
    window.pages = [];
    window.downloads = [];
    window.fetch = async (action, options) => {
      // Exercise a downloaded result offline with the current fixture movie.
      if (action === "youtube") {
        downloads.push(JSON.parse(options.body).url);
        return Response.json(edit.source);
      }
      if (action === "search") {
        const {query, offset} = JSON.parse(options.body);
        pages.push([query, offset]);
        if (pages.length === 2) return Response.json({error:"Try again"}, {status:400});
        const ids = query === "Refined" ? [5] : offset ? [4,5,5,6] : [1,2,3,4];
        const results = ids.map(i => ({
          id:"1234567890" + i, title:i===1 ? ${JSON.stringify(title)} : "Candidate " + i,
          flags:i===1 ? ["Check artist", "Alternate version"] : [], duration:90,
          channel:i===1 ? ${JSON.stringify(channel)} : "Test"
        }));
        return Response.json({results, next: query === "Demo" && !offset ? 10 : null});
      }
      if (action === "quality") return new Promise(resolve => {
        checks.push(value => resolve(Response.json(value)));
      });
      return original(action, options);
    };
    window.restoreFetch = () => { window.fetch = original; };
    $("terms").value = "Demo";
    $("searchForm").requestSubmit();
  }`);
  await waitFor("!edit.busy && checks.length===3");
  assert.equal(await evaluate("document.querySelectorAll('#matches button:not(:disabled) .quality').length"), 4);
  assert.ok(await evaluate("!$('matchFooter').hidden && !$('loadMore').hidden"));
  await evaluate("window.firstResult=$('matches').firstChild; $('loadMore').click()");
  await waitFor("!edit.busy && $('alert').textContent.includes('Try again')");
  assert.ok(await evaluate("!$('loadMore').disabled && $('matches').childElementCount===4"));
  await evaluate("$('loadMore').click()");
  await waitFor("!edit.busy && $('matches').childElementCount===6");
  assert.ok(await evaluate("firstResult===$('matches').firstChild && checks.length===3 && $('loadMore').hidden"));
  assert.ok(await evaluate("$('matchCount').textContent.includes('6 videos') && $('matchCount').textContent.includes('End of results')"));
  // Stream a newly appended result while quality checks are still pending.
  const watch = "https://www.youtube.com/watch?v=1234567890";
  assert.equal(await evaluate("document.querySelectorAll('#matches .previewButton').length"), 6);
  assert.ok(await evaluate(`[...document.querySelectorAll('#matches .previewButton')].every(b =>
    !b.textContent.trim() && b.querySelector('svg[aria-hidden=true]')?.getBoundingClientRect().width>0 &&
    b.getAttribute('aria-label').includes(b.parentElement.querySelector('b').textContent) &&
    b.getAttribute('aria-pressed')==='false' && !b.closest('.source'))`));
  assert.equal(embeds.length, 0);
  async function preview(index, id = index) {
    const count = embeds.length;
    await clickSelector("#matches > :nth-child(" + index + ") .previewButton");
    for (let i=0; i<50 && embeds.length===count; i++) await sleep(50);
    assert.equal(embeds.length, count+1);
    const request = embeds[count], src = new URL(request.url);
    assert.equal(src.origin + src.pathname, "https://www.youtube-nocookie.com/embed/1234567890" + id);
    assert.equal(src.searchParams.get("autoplay"), "1");
    assert.equal(request.headers.Referer || request.headers.referer, new URL(url).origin + "/");
    assert.equal(await evaluate("$('openYouTube').href"), watch + id);
    assert.ok(await evaluate(`$('videoEditor').hidden && !$('youtubePreview').hidden &&
      document.querySelectorAll('#youtubePlayer iframe').length===1 && video.paused && audio.paused &&
      document.querySelectorAll('#matches [aria-pressed=true]').length===1`));
  }
  await preview(6);
  await evaluate("window.firstFrame=$('youtubePlayer').firstChild");
  await preview(1);
  assert.ok(await evaluate("!firstFrame.isConnected && !$('youtubeTitle').hidden"));
  assert.equal(await evaluate("$('youtubeTitle').textContent"), title);
  assert.equal(await evaluate("location.href"), url);
  assert.deepEqual(await evaluate("downloads"), []);
  assert.ok(await evaluate(`$('openYouTube').target==='_blank' &&
    $('openYouTube').relList.contains('noopener') && $('openYouTube').relList.contains('noreferrer')`));
  await clickButton("openYouTube");
  let tab;
  for (let i=0; i<50 && !tab; i++) {
    const {targetInfos} = await send("Target.getTargets");
    tab = targetInfos.find(t => t.type==="page" && t.url===watch+"1");
    if (!tab) await sleep(50);
  }
  assert.ok(tab, "The fallback should open the current preview on YouTube");
  await send("Target.closeTarget", {targetId:tab.targetId});
  await clickButton("backToEditor");
  assert.ok(await evaluate(`!$('videoEditor').hidden && $('youtubePreview').hidden && !$('youtubePlayer').firstChild &&
    !document.querySelector('#matches [aria-pressed=true]') && document.activeElement===firstResult.querySelector('.previewButton')`));
  assert.deepEqual(await evaluate(state), before);
  assert.deepEqual(await evaluate("downloads"), []);
  await evaluate("checks[1]({height:720}); checks[0]({width:1920,height:1080,fps:59.94,max_height:2160}); checks[2]({})");
  await waitFor("checks.length===6");
  await evaluate("checks[3]({height:480,fps:30}); checks[4]({height:720}); checks[5]({height:1080})");
  await waitFor("!$('matches').textContent.includes('Checking quality')");
  assert.deepEqual(await evaluate("Array.from(document.querySelectorAll('.quality'), n=>n.innerText.split('\\n').join(' '))"),
    ["1080p 59.94 fps Up to 2160p on YouTube", "720p", "Quality unavailable", "480p 30 fps", "720p", "1080p"]);
  assert.ok(await evaluate("$('matches').querySelector('button').title.includes('1920 × 1080') && !edit.busy"));
  assert.deepEqual(await evaluate("Array.from(firstResult.querySelectorAll('b, small'), el => el.textContent)"),
    [title, "1:30.0 · Check artist · Alternate version · " + channel]);
  const [originalWidth, originalHeight] = await evaluate("[innerWidth, innerHeight]");
  for (const width of [1200, 768, 375]) {
    await send("Emulation.setDeviceMetricsOverride", {width, height:780, deviceScaleFactor:1, mobile:false});
    await waitFor("innerWidth===" + width + " && innerHeight===780");
    assert.ok(await evaluate(`[...firstResult.querySelectorAll('b, small, .quality')].every(el =>
      el.clientWidth>0 && el.scrollWidth<=el.clientWidth && el.scrollHeight<=el.clientHeight &&
      el.getBoundingClientRect().right<=firstResult.querySelector('.previewButton').getBoundingClientRect().left)`),
      "Full video details should fit beside the icon at width " + width);
  }
  await send("Emulation.clearDeviceMetricsOverride");
  // Chrome can acknowledge the reset while hit testing still uses the mobile viewport.
  await waitFor("innerWidth===" + originalWidth + " && innerHeight===" + originalHeight);
  await evaluate("$('terms').value='Refined'; $('terms').dispatchEvent(new Event('input'))");
  assert.ok(await evaluate("$('matchFooter').hidden"));
  await evaluate("$('searchForm').requestSubmit()");
  await waitFor("!edit.busy && checks.length===7 && $('matches').childElementCount===1");
  assert.deepEqual(await evaluate("pages"), [["Demo",0], ["Demo",10], ["Demo",10], ["Refined",0]]);
  assert.deepEqual(await evaluate(state), before);
  await evaluate("checks[6]({height:720}); video.play(); audio.play()");
  await waitFor("!audio.paused && !video.paused");
  await preview(1, 5);
  await clickButton("chartTab");
  assert.ok(await evaluate("!$('youtubePlayer').firstChild && $('youtubePreview').hidden"));
  await clickButton("videoTab");
  await preview(1, 5);
  await evaluate("$('matches').querySelector('.source').click()");
  await waitFor("!edit.busy && edit.label.startsWith('Candidate 5') && video.readyState>=2");
  assert.deepEqual(await evaluate("downloads"), [watch + "5"]);
  assert.ok(await evaluate("!$('youtubePlayer').firstChild && !$('videoEditor').hidden"));
  await send("Fetch.disable");

  // Pasting a shared video replaces the suggested text. Only submission loads it.
  const short = "https://youtu.be/abcDE_123-4?si=share";
  await evaluate(`{
    const field = $("terms"), data = new DataTransfer();
    field.value = "Artist Song MV";
    field.focus();
    data.setData("text/plain", "  youtu.be/abcDE_123-4?si=share  ");
    field.dispatchEvent(new ClipboardEvent("paste", {clipboardData:data, cancelable:true}));
  }`);
  assert.deepEqual(await evaluate("[$('terms').value, $('searchAction').textContent, $('matches').hidden, $('matchFooter').hidden]"),
    [short, "Load", true, true]);
  assert.deepEqual(await evaluate("downloads"), [watch + "5"]);
  await send("Input.dispatchKeyEvent", {type:"keyDown", key:"Enter", code:"Enter", text:"\r", windowsVirtualKeyCode:13});
  await send("Input.dispatchKeyEvent", {type:"keyUp", key:"Enter", code:"Enter", windowsVirtualKeyCode:13});
  await waitFor("!edit.busy && edit.downloaded && downloads.length===2 && video.readyState>=2");
  assert.equal(await evaluate("edit.label"), short);

  const enterQuery = text => evaluate(`$('terms').value=${JSON.stringify(text)}; $('terms').dispatchEvent(new Event('input'))`);
  // The label changes on input, before a click, Enter, or any new request.
  await enterQuery("");
  assert.equal(await evaluate("$('searchAction').textContent"), "Search");
  await send("Input.insertText", {text:"www.youtube.com/watch?v=12345678901"});
  assert.equal(await evaluate("$('searchAction').textContent"), "Load");
  await evaluate("$('terms').select()");
  await send("Input.insertText", {text:"Artist Song MV"});
  assert.equal(await evaluate("$('searchAction').textContent"), "Search");
  assert.deepEqual(await evaluate("[pages.length, downloads.length]"), [4, 2]);

  await enterQuery("https://youtube.com.example.org/watch?v=12345678901");
  await clickButton("searchAction");
  assert.ok(await evaluate("!$('alert').hidden && $('alert').textContent.includes('YouTube')"));
  assert.equal(await evaluate("edit.label"), short);
  await enterQuery("Refined");
  assert.deepEqual(await evaluate("[$('searchAction').textContent, $('matches').hidden, $('matchFooter').hidden]"),
    ["Search", false, false]);
  await enterQuery("http://music.youtube.com/watch?list=playlist&v=12345678907");
  await clickButton("searchAction");
  await waitFor("!edit.busy && downloads.length===3 && video.readyState>=2");
  assert.deepEqual(await evaluate("downloads"), [watch + "5", short, "https://music.youtube.com/watch?list=playlist&v=12345678907"]);
  assert.deepEqual(await evaluate("[pages.length, checks.length]"), [4, 7]);
  await evaluate("restoreFetch()");
}

const planned = "!$('chartStage').hidden && !$('chartSkin').disabled && !$('danceStatus').textContent && $('coaching').textContent.length>0";

async function testSkins() {
  // This disposable installation has songs but no game NoteSkins.
  assert.ok(await evaluate("$('chartSkin').options[0].disabled && $('chartSkin').title.includes('SM4')"));
  const position = "[$('chartAudio').paused,$('chartAudio').currentTime,$('chartSeek').value,$('beatInfo').textContent]";
  const before = await evaluate(position);
  await evaluate("window.skinned=$('notes').toDataURL(); window.pad=$('dancer').toDataURL();" +
    "$('chartSkin').value='simple'; $('chartSkin').dispatchEvent(new Event('change'))");
  await waitFor("$('notes').toDataURL()!==skinned && $('dancer').toDataURL()!==pad");
  assert.deepEqual(await evaluate(position), before);
  await evaluate("$('chartSkin').value='smeditor'; $('chartSkin').dispatchEvent(new Event('change'))");
  await waitFor("$('notes').toDataURL()===skinned && $('dancer').toDataURL()===pad");
  assert.deepEqual(await evaluate(position), before);
}

async function testFooting() {
  assert.equal(await evaluate("$('footingStyle').value"), "Minimal effort");
  assert.equal(await evaluate("$('footingStyle').options.length"), 4);
  await clickButton("movePrefs");
  assert.ok(await evaluate("$('moveDialog').open && !$('swing').disabled && $('bracket').value==='exclude'"));
  await evaluate("$('bracket').value='allow'");
  await clickButton("cancelMoves");
  await clickButton("movePrefs");
  assert.equal(await evaluate("$('bracket').value"), "exclude");
  await evaluate("$('swing').value='exclude'; $('crossed').value='allow'; $('bracket').value='allow'");
  await clickButton("applyMoves");
  await waitFor(planned);
  assert.ok(await evaluate("$('chartAudio').paused && Math.abs($('chartAudio').currentTime-2.05)<.02"));
  await clickButton("movePrefs");
  assert.deepEqual(await evaluate("[$('swing').value, $('crossed').value, $('bracket').value]"), ["exclude", "allow", "allow"]);
  await clickButton("restoreMoves");
  await clickButton("applyMoves");
  await waitFor(planned);
  assert.deepEqual(await evaluate("footing.moves"), {swing:"default", crossed:"default", bracket:"exclude"});
}

async function testHoldRelease() {
  assert.equal(await evaluate("searchLibrary('title','Fixture 0010')"), 1);
  await clickSelector(".chartShortcut");
  await waitFor(planned);
  assert.ok(await evaluate("$('footingNotice').hidden && $('fastSteps').textContent"));
  await evaluate("$('chartSeek').value=1; $('chartSeek').dispatchEvent(new Event('input'))");
  await waitFor("!$('chartAudio').seeking && $('chartAudio').currentTime===1");
  // Half speed stretches the overlap to 250 ms. Replan while paused, then
  // change speed during playback and make sure the original audio continues.
  await evaluate("$('chartRate').value='0.5'; $('chartRate').dispatchEvent(new Event('change'))");
  await waitFor(planned + " && !$('footingNotice').hidden");
  assert.ok(await evaluate("$('footingNote').textContent.includes('beat 2') && !$('fastSteps').textContent"));
  assert.ok(await evaluate("$('chartAudio').paused && $('chartAudio').currentTime===1"));
  await clickButton("chartPlay");
  await waitFor("$('chartAudio').currentTime>1.1");
  await evaluate("$('chartRate').value='1.25'; $('chartRate').dispatchEvent(new Event('change'))");
  await waitFor(planned + " && $('footingNotice').hidden && $('fastSteps').textContent");
  assert.ok(await evaluate("!$('chartAudio').paused && $('chartAudio').playbackRate===1.25 && $('chartAudio').currentTime>1.1"));
  await clickButton("close");
  await waitFor("!edit");
  await clickButton("clear");
}

async function testMoveConflict() {
  await evaluate("$('chartChoice').selectedIndex=3; $('chartChoice').dispatchEvent(new Event('change'))");
  await waitFor(planned + " && !$('footingNotice').hidden");
  assert.ok(await evaluate("$('footingNote').textContent.includes('beat 5') && $('footingNote').textContent.includes('two panels')"));
  await clickButton("showBeat");
  assert.ok(await evaluate("$('beatInfo').textContent.startsWith('Beat 5.0 ')"));
  const atBeat = await evaluate("$('chartSeek').value");
  await clickButton("allowMoves");
  await waitFor(planned + " && !$('savedMoves').hidden && $('allowMoves').hidden");
  assert.equal(await evaluate("$('chartSeek').value"), atBeat);
  assert.equal(await evaluate("footing.moves.bracket"), "exclude");
  await clickButton("savedMoves");
  await waitFor(planned + " && !$('allowMoves').hidden");
  await clickButton("allowMoves");
  await waitFor(planned);
}

async function testLegacyCharts() {
  for (const [number, ext, layout] of [
    ["0002","dwi","dance-single"], ["0006","sma","pump-single"], ["0008","sm","dance-solo"]
  ]) {
    assert.equal(await evaluate("searchLibrary('title','Fixture " + number + "')"), 1);
    await clickSelector(".chartShortcut");
    await waitFor(planned);
    assert.ok(await evaluate("$('where').textContent.endsWith('Original." + ext + "')"));
    if (layout === "dance-solo") {
      assert.ok(await evaluate("$('chartChoice').selectedOptions[0].text.includes('Dance Solo · Hard 14')"));
      assert.ok(await evaluate("$('chartInfo').textContent==='7 notes' && $('coaching').textContent.includes('Pad only')"));
      // The previous Dance Single preview already cached the four-panel skin.
      assert.ok(await evaluate("loadedSkins.has('dance/smeditor/6') && $('chartSkin').value==='smeditor'"));
      await evaluate("window.idlePad=$('dancer').toDataURL(); $('chartSeek').value=.8; $('chartSeek').dispatchEvent(new Event('input'))");
      await waitFor("$('dancer').toDataURL()!==idlePad");
    }
    await clickButton("editTab");
    await waitFor(editorReady);
    assert.equal(await evaluate(editorManager + ".loadedChart.gameType.id"), layout);
    assert.equal(await evaluate(editorManager + ".loadedSM.timingData.getOffset()"), ext === "sma" ? 0 : -.25);
    assert.equal(await evaluate("$('saveChart').textContent"), "Save as SSC");
    await evaluate("$('editMeter').value='6'");
    await clickButton("saveChart");
    await waitFor(editorReady + " && $('editStatus').textContent.includes('Saved.')");
    assert.ok(await evaluate("$('where').textContent.endsWith('Original.ssc') && $('editMeter').value==='6'"));
    await clickButton("chartTab");
    await waitFor(planned);
    assert.ok(await evaluate("$('where').textContent.endsWith('Original.ssc')"));
    if (layout === "dance-solo")
      assert.ok(await evaluate("$('chartChoice').selectedOptions[0].text.includes('Dance Solo · Hard 6') && $('chartInfo').textContent==='7 notes'"));
    await clickButton("editTab");
    await waitFor(editorReady);
    await clickButton("undoChart");
    await waitFor(editorReady + " && $('editStatus').textContent.includes('Restored')");
    assert.ok(await evaluate("$('where').textContent.endsWith('Original." + ext + "') && edit.song.charts.length===1"));
    await clickButton("close");
    await waitFor("!edit");
    await evaluate("$('clear').click()");
  }
}

async function testSyncCheck() {
  assert.equal(await evaluate("searchLibrary('title','Fixture 0000')"), 1);
  await clickSelector(".chartShortcut");
  await waitFor(planned);
  assert.ok(await evaluate("$('syncReport').hidden && !$('checkSync').disabled"));
  await clickButton("checkSync");
  await waitFor("$('syncResult').innerText.includes('ms late')");
  const offset = await evaluate("parseInt($('syncResult').innerText.match(/[0-9]+/)[0])");
  assert.ok(Math.abs(offset - 80) <= 10);
  assert.ok(await evaluate("$('syncDetail').textContent.includes('48 of 48') && $('syncSections').childElementCount===3"));
  assert.ok(await evaluate("$('chartAudio').paused && $('chartAudio').currentTime===0 && !$('chartClaps').checked"));
  await clickButton("chartPlay");
  await waitFor("!$('chartAudio').paused");
  await clickSelector("#syncSections button:last-child");
  await waitFor("!$('chartAudio').seeking && $('chartAudio').currentTime>17");
  assert.ok(await evaluate("!$('chartAudio').paused"));
  await clickButton("checkSync");
  assert.ok(await evaluate("$('syncReport').hidden"));
  // Correct the known 80 ms delay in SMEditor, then re-run the existing
  // audio analysis against the saved file, without rescanning the library.
  await clickButton("editTab");
  await waitFor(editorReady);
  assert.ok(await evaluate("$('chartAudio').paused && !edit.videoStarted"));
  await evaluate(editorManager + ".beat=12; " + editorManager + ".loadedSM.timingData.setOffset(-.50);" +
    "document.querySelector('#editSurface iframe').contentWindow.focus()");
  for (const type of ["keyDown", "keyUp"])
    await send("Input.dispatchKeyEvent", {type, key:"s", code:"KeyS", modifiers:2, windowsVirtualKeyCode:83});
  await waitFor(editorReady + " && $('editStatus').textContent.includes('Saved.')");
  assert.ok(await evaluate("$('where').textContent.endsWith('Example.ssc')"));
  assert.ok(await evaluate("Math.abs(" + editorManager + ".beat-12)<.001"));
  await clickButton("chartTab");
  await waitFor(planned);
  await clickButton("checkSync");
  await waitFor("$('syncResult').textContent.includes('Taps look in sync')");
  await clickButton("editTab");
  await waitFor(editorReady);
  await clickButton("undoChart");
  await waitFor(editorReady + " && $('editStatus').textContent.includes('Restored')");
  assert.ok(await evaluate("Math.abs(" + editorManager + ".loadedSM.timingData.getOffset()+.58)<.00001"));
  await clickButton("close");
  await waitFor("!edit");
  await evaluate("$('clear').click()");
}

async function testPumpLayouts() {
  assert.ok(await evaluate("$('chartSkin').title.includes('Fiesta')"));
  assert.ok(await evaluate("!$('chartLayouts').hidden && $('originalPIU').getAttribute('aria-pressed')==='true'"));
  await waitFor("!$('chartAudio').seeking");
  const source = await evaluate("[$('chartAudio').currentTime, $('chartAudio').src, $('beatInfo').textContent]");
  await clickButton("checkSync");
  await waitFor("$('syncResult').innerText.includes('No clear timing match')");
  await clickButton("checkSync");
  await evaluate("window.pumpImage=$('notes').toDataURL(); window.pumpPose=$('dancer').toDataURL()");
  await clickButton("ddrSingle");
  await waitFor(planned);
  assert.ok(await evaluate("$('chartSkin').title.includes('SM4')"));
  assert.ok(await evaluate("$('layoutInfo').textContent.includes('4 panels') && !$('chartStage').classList.contains('double')"));
  assert.ok(await evaluate("$('notes').toDataURL()!==pumpImage && $('dancer').toDataURL()!==pumpPose"));
  assert.deepEqual(await evaluate("[$('chartAudio').currentTime, $('chartAudio').src, $('beatInfo').textContent]"), source);
  await clickButton("movePrefs");
  assert.ok(await evaluate("!$('swing').disabled && !$('crossed').disabled"));
  await clickButton("cancelMoves");
  await evaluate("$('checkSync').click(); $('originalPIU').click()");
  await waitFor(planned);
  assert.ok(await evaluate("$('syncReport').hidden && $('checkSync').getAttribute('aria-expanded')==='false'"));
  assert.ok(await evaluate("$('notes').toDataURL()===pumpImage && $('dancer').toDataURL()===pumpPose"));
  await clickButton("chartPlay");
  await waitFor("!$('chartAudio').paused");
  await clickButton("ddrDouble");
  await waitFor(planned);
  assert.ok(await evaluate("$('layoutInfo').textContent.includes('8 panels') && $('chartStage').classList.contains('double')"));
  assert.ok(await evaluate("!$('chartAudio').paused && $('chartAudio').playbackRate===.5 && $('chartAudio').currentTime>" + source[0]));
  // The second source is a silent Pump Double chart. The preferred preview
  // follows the song, and wide jumps lose taps only in the Dance layout.
  await evaluate("$('chartChoice').selectedIndex=4; $('chartChoice').dispatchEvent(new Event('change'))");
  await waitFor(planned);
  assert.ok(await evaluate("$('ddrDouble').getAttribute('aria-pressed')==='true' && $('chartInfo').textContent==='6 notes'"));
  assert.ok(await evaluate("$('checkSync').disabled && $('syncReport').hidden"));
  assert.ok(await evaluate("$('layoutInfo').textContent.includes('2 notes omitted') && !$('chartAudio').hasAttribute('src')"));
  await evaluate("$('chartSeek').value=2.7; $('chartSeek').dispatchEvent(new Event('input')); $('chartPlay').click()");
  await waitFor("$('chartSeek').valueAsNumber>2.8");
  await clickButton("originalPIU");
  await waitFor(planned);
  assert.ok(await evaluate("$('chartSeek').valueAsNumber>2.8 && $('chartInfo').textContent==='8 notes' && $('layoutInfo').textContent.includes('10 panels')"));
}

async function assertChartStart() {
  await waitFor("$('chartAudio').readyState >= 2 && !$('chartAudio').seeking");
  assert.deepEqual(await evaluate("[$('chartAudio').paused, $('chartAudio').currentTime, $('chartSeek').valueAsNumber]"),
    [true, 0, 0]);
  assert.ok(await evaluate("$('chartClock').textContent.startsWith('0:00.0 / ')"));
}

const editorReady = "document.querySelector('#editSurface iframe')?.requestSave && !$('saveChart').disabled";
const editorManager = "document.querySelector('#editSurface iframe').contentWindow.app.chartManager";

async function checkHelp(tab, example) {
  const state = await evaluate("(() => {" +
    "const button=$('helpButton'), panel=$(button.getAttribute('aria-controls'));" +
    "const topics=[...panel.querySelectorAll('dl')].filter(item=>item.getClientRects().length);" +
    "return [button.getAttribute('aria-expanded'),button.getAttribute('aria-label')," +
    "$('helpTitle').innerText,topics.length,panel.innerText];})()");
  assert.deepEqual(state.slice(0,4), ["true",tab+" help",tab+" help",1]);
  assert.ok(state[4].includes(example), "Help should describe " + example);
}

async function testEditorHelp() {
  assert.equal(await evaluate("searchLibrary('title','Test Song')"), 1);
  await clickSelector(".card");
  await waitFor("edit && !edit.busy && !songSeek.disabled");
  assert.ok(await evaluate("$('editorHelp').hidden && $('helpButton').querySelector('svg') &&" +
    " $('helpButton').getAttribute('aria-expanded')==='false'"));
  await clickButton("playSong");
  await waitFor("!audio.paused && audio.currentTime>.1");
  await clickButton("helpButton");
  await checkHelp("Video editor", "Video starts");
  assert.ok(await evaluate("!audio.paused && document.activeElement===$('editorHelp')"));
  await clickButton("chartTab");
  await waitFor(planned);
  await checkHelp("Charts & dance", "Check sync");
  await clickButton("editTab");
  await waitFor(editorReady);
  await checkHelp("Edit charts", "Save as new");
  for (const type of ["keyDown", "keyUp"])
    await send("Input.dispatchKeyEvent", {type, key:"Escape", code:"Escape", windowsVirtualKeyCode:27});
  await waitFor("$('editorHelp').hidden && dialog.open && document.activeElement===$('helpButton')");
  await clickButton("videoTab");
  await clickButton("helpButton");
  await clickSelector("#songName");
  assert.ok(await evaluate("$('editorHelp').hidden && $('helpButton').getAttribute('aria-expanded')==='false'"));
  await send("Emulation.setDeviceMetricsOverride", {width:360,height:740,deviceScaleFactor:1,mobile:false});
  try {
    await clickButton("helpButton");
    await checkHelp("Video editor", "Save playback");
    assert.ok(await evaluate("['videoTab','chartTab','editTab','helpButton','editorHelp'].every(id=>{" +
      "const r=$(id).getBoundingClientRect();return r.width>0 && r.left>=0 && r.right<=innerWidth;})"));
    await clickButton("helpButton");
    assert.ok(await evaluate("$('editorHelp').hidden"));
  } finally {
    await send("Emulation.clearDeviceMetricsOverride");
  }
  await clickButton("close");
  await waitFor("!edit");
  await clickButton("clear");
}

async function testChartEditing() {
  const ready = editorReady, editor = editorManager;
  await clickSelector(".editShortcut");
  await waitFor(ready);
  assert.ok(await evaluate("!edit.videoStarted && $('editChoice').options.length===5"));
  await waitFor(editor + ".chartAudio.getSongLength()>5.9");
  const notes = editor + ".loadedChart.getNotedata().length";
  const count = await evaluate(notes);
  await evaluate(editor + ".beat=0; document.querySelector('#editSurface iframe').contentWindow.focus()");
  for (const type of ["keyDown","keyUp"])
    await send("Input.dispatchKeyEvent", {type, key:"2", code:"Digit2", windowsVirtualKeyCode:50, text:type==="keyDown"?"2":""});
  assert.equal(await evaluate(notes), count+1);
  await clickButton("helpButton");
  await checkHelp("Edit charts", "Edit Timing");
  await evaluate("window.oldConfirm=confirm; window.confirm=()=>false; $('chartTab').click(); window.confirm=oldConfirm");
  assert.ok(await evaluate("!$('editPanel').hidden"), "Declining to discard the edit keeps it open");
  await checkHelp("Edit charts", "Edit Timing");
  await clickButton("closeHelp");
  assert.equal(await evaluate(notes), count+1);
  await clickButton("saveChart");
  await waitFor(ready + " && $('editStatus').textContent.includes('Saved.')");
  assert.equal(await evaluate(notes), count+1);
  await clickButton("chartTab");
  await waitFor(planned);
  // The preview omits the mine from its playable note count.
  assert.equal(await evaluate("$('chartInfo').textContent"), "10 notes");
  await clickButton("editTab");
  await waitFor(ready);
  await clickButton("undoChart");
  await waitFor(ready + " && $('editStatus').textContent.includes('Restored')");
  assert.equal(await evaluate(notes), count);
  await evaluate("$('editChoice').selectedIndex=1; $('editChoice').dispatchEvent(new Event('change'))");
  await waitFor(ready);
  assert.equal(await evaluate(editor + ".loadedChart.gameType.id"), "pump-single");
  await evaluate("$('editDifficulty').value='Challenge'; $('editMeter').value='9'");
  await clickButton("copyChart");
  await waitFor(ready + " && $('editChoice').options.length===6");
  assert.equal(await evaluate(editor + ".loadedChart.difficulty"), "Challenge");
  await clickButton("undoChart");
  await waitFor(ready + " && $('editChoice').options.length===5");
  await evaluate("$('editChoice').selectedIndex=2; $('editChoice').dispatchEvent(new Event('change'))");
  await waitFor(ready);
  assert.ok(await evaluate("$('editStatus').classList.contains('warn') && $('where').textContent.endsWith('Inactive.sm')"));
  assert.equal(await evaluate("$('saveChart').textContent"), "Download SSC");
  await send("Browser.setDownloadBehavior", {behavior:"allow", downloadPath:process.cwd()});
  await evaluate("$('editMeter').value='6'");
  await clickButton("saveChart");
  await waitFor("$('editStatus').textContent.includes('Download requested')");
  for (let attempt=0; attempt<60 && !fs.existsSync("Inactive.ssc"); attempt++) await sleep(100);
  const exported = fs.readFileSync("Inactive.ssc", "utf8");
  assert.equal(exported.match(/#NOTEDATA:/g)?.length, 3);
  assert.ok(exported.includes("#METER:6;") && exported.includes("#STEPSTYPE:pump-double;"));
  assert.ok(await evaluate("edit.song.chart==='Song.ssc' && edit.song.charts.length===2"));
  await clickButton("close");
  await waitFor("!edit && !document.querySelector('#editSurface iframe')");
}

async function testChartPreview() {
  const state = "[edit.label, start(), end(), audio.currentTime, video.currentTime]";
  const before = await evaluate(state);
  await evaluate("$('playSong').click()");
  await clickButton("chartTab");
  assert.ok(await evaluate("$('chartTab').getAttribute('aria-pressed')==='true' && $('videoPanel').hidden"));
  await waitFor(planned);
  assert.ok(await evaluate("audio.paused && video.paused && $('videoPanel').hidden"));
  assert.equal(await evaluate("$('chartChoice').options.length"), 5);
  assert.ok(await evaluate("$('chartLayouts').hidden"));
  assert.ok(await evaluate("$('chartChoice').selectedOptions[0].text.includes('Dance Single · Easy 3')"));
  await assertChartStart();
  await evaluate("window.noteImage=$('notes').toDataURL(); window.poseImage=$('dancer').toDataURL()");
  assert.ok(await evaluate("poseImage.length>10000 && noteImage.length>1000"));
  await evaluate("$('chartSeek').value=2.05;$('chartSeek').dispatchEvent(new Event('input'))");
  await waitFor("!$('chartAudio').seeking && $('dancer').toDataURL()!==poseImage && $('notes').toDataURL()!==noteImage");
  assert.ok(await evaluate("$('beatInfo').textContent.includes('Beat 4.6') && $('chartAudio').paused"));
  await testSkins();
  await testFooting();
  await evaluate("$('chartRate').value='0.5'; $('chartRate').dispatchEvent(new Event('change')); $('chartPlay').click()");
  await waitFor("!$('chartAudio').paused && $('chartAudio').currentTime>2.25");
  assert.ok(await evaluate("$('chartAudio').playbackRate===.5 && Math.abs($('chartSeek').valueAsNumber-$('chartAudio').currentTime)<.1"));
  await evaluate("for(const value of ['Natural','Free style','Alternating']) {" +
    "$('footingStyle').value=value; $('footingStyle').dispatchEvent(new Event('change'));}");
  await waitFor(planned);
  assert.ok(await evaluate("!$('chartAudio').paused && $('chartAudio').currentTime>2.25 && $('chartAudio').playbackRate===.5"));
  // Only First step skips to one second before the first note at 1.25 s.
  await evaluate("$('chartPlay').click(); $('firstStep').click()");
  await waitFor("$('chartAudio').paused && Math.abs($('chartSeek').valueAsNumber-.25)<.02");
  await evaluate("$('chartChoice').selectedIndex=1; $('chartChoice').dispatchEvent(new Event('change'))");
  await waitFor(planned);
  assert.ok(await evaluate("$('beatInfo').textContent.includes('140 BPM') && $('chartInfo').textContent==='8 notes'"));
  assert.equal(await evaluate("$('chartSeek').valueAsNumber"), .25, "Changing charts keeps your place");
  await clickButton("movePrefs");
  assert.ok(await evaluate("$('swing').disabled && $('crossed').disabled && !$('bracket').disabled"));
  await clickButton("cancelMoves");
  await testPumpLayouts();
  await evaluate("$('chartChoice').selectedIndex=2; $('chartChoice').dispatchEvent(new Event('change'))");
  await waitFor(planned);
  assert.ok(await evaluate("$('chartLayouts').hidden"));
  assert.ok(await evaluate("$('chartMessage').textContent.includes('without music') && $('where').textContent.endsWith('Inactive.sm')"));
  assert.ok(await evaluate("!$('chartAudio').hasAttribute('src') && $('chartInfo').textContent==='7 notes'"));
  // Beat 1 starts at .75, hits at 1.25, and ends at 1.50. Beat 2 warps to 3.
  for (const [t, beat] of [[.5, '0.5'], [1, '1.0'], [1.4, '1.0'], [2.25, '3.5']]) {
    await evaluate("$('chartSeek').value="+t+"; $('chartSeek').dispatchEvent(new Event('input'))");
    assert.ok(await evaluate("$('beatInfo').textContent.startsWith('Beat "+beat+" ')"));
  }
  await evaluate("$('chartPlay').click()");
  await waitFor("$('chartSeek').valueAsNumber>2.35");
  await testMoveConflict();
  await clickButton("videoTab");
  assert.ok(await evaluate("$('where').textContent.endsWith('Song.ssc')"));
  assert.ok(await evaluate("$('chartAudio').paused && !$('chartAudio').hasAttribute('src') && $('chartPanel').hidden"));
  const after = await evaluate(state);
  assert.deepEqual(after.slice(0,3), before.slice(0,3));
  assert.ok(Math.abs(after[3]-before[3])<.1 && Math.abs(after[4]-before[4])<.05);
}

async function testClaps() {
  assert.ok(await evaluate("!$('chartClaps').checked"));
  // Observe the real Web Audio calls, including the decoded StepMania buffer.
  await evaluate(`{
    const prototype = AudioBufferSourceNode.prototype, start = prototype.start;
    window.clapStarts = [];
    prototype.start = function(when) {
      const song = $('chartAudio');
      clapStarts.push({position:song.currentTime+(when-this.context.currentTime)*song.playbackRate,
        duration:this.buffer.duration, pitch:this.playbackRate.value});
      return start.call(this, when);
    };
    window.restoreClapTest = () => { prototype.start = start; };
  }`);
  await clickButton("chartClaps");
  await clickButton("chartPlay");
  await waitFor("$('chartAudio').currentTime>1.85");
  await evaluate("$('chartPlay').click()");
  assert.equal(await evaluate("clapStarts.length"), 2, "One clap for the jump and one for the hold head");
  await evaluate("$('chartSeek').value=2; $('chartSeek').dispatchEvent(new Event('input'));" +
    "$('chartRate').value='0.5'; $('chartRate').dispatchEvent(new Event('change')); $('chartPlay').click()");
  await waitFor("$('chartAudio').currentTime>2.92");
  await evaluate("$('chartClaps').click()");
  await waitFor("$('chartAudio').currentTime>3.45");
  const sounds = await evaluate("clapStarts");
  assert.equal(sounds.length, 3, "No clap for the hold tail, mine or disabled row");
  for (const [i, at] of [1.25, 1.75, 2.25].entries()) {
    assert.ok(Math.abs(sounds[i].position-at)<.045, JSON.stringify(sounds));
    assert.ok(Math.abs(sounds[i].duration-.214)<.005 && sounds[i].pitch===1);
  }
  await evaluate("restoreClapTest()");
}

async function testChartShortcut(eachMovie) {
  const loads = "performance.getEntriesByType('resource').filter(e=>e.name.endsWith('/detail') || e.name.endsWith('/local')).length";
  const before = await evaluate(loads);
  assert.ok(await evaluate("[...drawn.values()].every(tile=>tile.querySelector('.chartShortcut') && tile.offsetHeight<stride)"));
  if (eachMovie) {
    // Move between chart buttons without falling back to thumbnail navigation.
    await evaluate("drawn.get(0).querySelector('.chartShortcut').focus()");
    for (const [key, code] of [["ArrowRight",39], ["Enter",13]]) {
      for (const type of ["keyDown","keyUp"]) {
        const text = key === "Enter" && type === "keyDown" ? "\r" : "";
        await send("Input.dispatchKeyEvent", {type, key, code:key, windowsVirtualKeyCode:code, text});
      }
      if (key === "ArrowRight")
        assert.ok(await evaluate("document.activeElement===drawn.get(1).querySelector('.chartShortcut')"));
    }
  } else {
    await clickSelector(".chartShortcut");
  }
  await waitFor(planned);
  assert.ok(await evaluate("dialog.open && $('videoPanel').hidden && $('chartTab').getAttribute('aria-pressed')==='true'"));
  assert.ok(await evaluate("!edit.source && !audio.hasAttribute('src') && !video.hasAttribute('src')"));
  assert.equal(await evaluate(loads), before);
  await assertChartStart();
  if (eachMovie) {
    assert.ok(await evaluate("edit.song.file===rows[1].file"));
    await evaluate("$('chartSeek').value=2; $('chartSeek').dispatchEvent(new Event('input'))");
    await waitFor("!$('chartAudio').seeking && $('chartAudio').currentTime===2");
    await clickButton("videoTab");
    await waitFor("!edit.busy && edit.source && video.readyState>=2");
    assert.ok(await evaluate("edit.label===rows[1].file && !songSeek.disabled"));
    await clickButton("chartTab");
    await waitFor(planned);
    await assertChartStart();
  } else {
    await testClaps();
  }
  await clickButton("close");
  await waitFor("!edit && $('chartAudio').paused && !$('chartAudio').hasAttribute('src')");
}

async function testPreviewFallback() {
  // Recreate the old silent failure with a fresh page, missing module requests
  // and a browser which refuses the optional bitmap renderer.
  await send("Network.enable");
  await send("Network.setBlockedURLs", {urls:["*/preview.js", "*/field.js", "*/timing.js", "*/smeditor/assets/*.png"]});
  await send("Page.addScriptToEvaluateOnNewDocument", {source:
    "window.fallbackTest=true; const context=HTMLCanvasElement.prototype.getContext;" +
    "HTMLCanvasElement.prototype.getContext=function(type,...args){" +
    "if(type==='bitmaprenderer') throw Error('Unsupported renderer'); return context.call(this,type,...args); }"});
  await send("Page.reload", {ignoreCache:true});
  await waitFor("window.fallbackTest && typeof rows!=='undefined' && rows.length===4855 && !scanning");
  await evaluate("$('query').value='test song'; filter(); document.querySelector('.card').click()");
  await waitFor("edit && !edit.busy");
  await clickButton("chartTab");
  await waitFor(planned);
  assert.ok(await evaluate("$('chartSkin').value==='simple' && $('notes').toDataURL().length>1000"));
  assert.ok(await evaluate("$('dancer').getContext('2d') && $('dancer').toDataURL().length>10000"));
  assert.equal(await evaluate("$('footingStyle').value"), "Alternating");
  assert.ok(await evaluate("!edit.allowedMoves.size && footing.moves.bracket==='exclude' && !$('footingError').textContent"));
  await clickButton("videoTab");
  assert.ok(await evaluate("!$('videoPanel').hidden && $('chartPanel').hidden"));
}

async function checkMovieDates(count) {
  const visible = await evaluate(`[...$("current").children].filter(button => {
    const file = button.querySelector("b").textContent;
    const stamp = button.querySelector("time");
    return stamp?.getClientRects().length && stamp.innerText &&
      Date.parse(stamp.dateTime) === edit.detail.movie_mtime_ms[file];
  }).length`);
  assert.equal(visible, count);
}

async function testWarmStart() {
  await waitFor("typeof rows!=='undefined' && scanning && rows.length===4856 && !$('scanStatus').hidden");
  assert.ok(await evaluate("managerVersion && $('appVersion').textContent==='v'+managerVersion"));
  assert.ok(await evaluate("songs.some(s=>s.title==='Retired song') && $('rescan').disabled"));
  await evaluate("$('scope').value='title';$('query').value='test song';$('query').dispatchEvent(new Event('input'))");
  assert.equal(await evaluate("rows.length"), 1);
  await clickSelector(".card");
  await waitFor("!scanning && songs.length===4855 && edit && !edit.busy");
  assert.ok(await evaluate("dialog.open && edit.song.title==='Test Song' && $('scanStatus').hidden"));
  assert.deepEqual(await evaluate("[$('scope').value,$('query').value,rows.length]"), ["title","test song",1]);
  assert.ok(await evaluate("!songs.some(s=>s.title==='Retired song')"));
  await clickButton("close");
  await waitFor("!edit");
  await clickButton("clear");
  // An unchanged manual scan should keep the same grid and scroll position.
  await evaluate("viewport.scrollTop=800; paint(); window.tile=document.querySelector('.songTile'); window.topBefore=viewport.scrollTop");
  await clickButton("rescan");
  await waitFor("!scanning && !$('rescan').disabled");
  assert.ok(await evaluate("tile.isConnected && viewport.scrollTop===topBefore && $('warnings').hidden"));
  await evaluate("viewport.scrollTop=0;paint()");
}

async function testLibrarySearch() {
  await evaluate('window.searchLibrary = (scope, query) => {' +
    'const input = document.getElementById("query"), field = document.getElementById("scope");' +
    'if (query !== undefined) { input.value = query; input.dispatchEvent(new Event("input")); }' +
    'field.value = scope; field.dispatchEvent(new Event("change")); return rows.length; }');
  assert.equal(await evaluate("searchLibrary('all', 'TeSt DeMo')"), 1);
  assert.equal(await evaluate("searchLibrary('title')"), 0);
  assert.equal(await evaluate("searchLibrary('title', 'SoNg   TEST')"), 1);
  assert.equal(await evaluate("searchLibrary('artist')"), 0);
  assert.equal(await evaluate("searchLibrary('artist', 'dEmO')"), 1);
  assert.equal(await evaluate("searchLibrary('pack', 'dance')"), 1);
  assert.equal(await evaluate("searchLibrary('folder')"), 0);
  assert.equal(await evaluate("searchLibrary('folder', 'Test Song')"), 1);
  assert.equal(await evaluate("searchLibrary('subtitle', 'mix')"), 1);
  assert.equal(await evaluate("searchLibrary('music', 'mp3')"), 1);
  assert.equal(await evaluate("searchLibrary('chart', 'inactive.sm')"), 1);
  assert.equal(await evaluate("searchLibrary('movie', 'preview mp4')"), 0);
  assert.equal(await evaluate("searchLibrary('movie', 'PREVIEW')"), 1);
  await evaluate("$('each').click()");
  assert.deepEqual(await evaluate("rows.map(s => s.file)"), ["preview.avi"]);
  assert.equal(await evaluate("rows[0].movies[rows[0].movieIndex]"), "preview.avi");
  await evaluate("$('each').click(); $('roots').lastChild.click()");
  assert.equal(await evaluate("searchLibrary('artist', 'demo')"), 0);
  assert.equal(await evaluate("searchLibrary('artist', 'sample')"), 2427);
  await evaluate("$('clear').click()");
  assert.deepEqual(await evaluate("[$('scope').value, $('query').value, rows.length]"), ["all", "", 4855]);
}

async function testUpdates() {
  async function loaded(version, count = 1, rollback = false) {
    // During a same-tab navigation the old execution context may disappear.
    for (let tries=0; tries<150; tries++) {
      try {
        if (await evaluate("typeof managerVersion!=='undefined' && managerVersion===" + JSON.stringify(version) +
            " && window.testBuild===managerVersion && !scanning && rows.length===" + count + " && !$('checkUpdate').disabled" +
            (rollback ? " && $('updateText').textContent.includes('Restored')" : ""))) {
          assert.equal(await evaluate("location.href"), url);
          assert.equal(await evaluate("document.title"), "StepMania Studio");
          assert.equal(await evaluate("document.querySelector('.brand').textContent"), "StepMania Studio v" + version);
          return;
        }
      } catch (error) {
        if (!/context|navigat/i.test(error.message)) throw error;
      }
      await sleep(100);
    }
    throw Error("Could not load " + version + " " + await evaluate("document.body.innerText.slice(0,300)"));
  }
  async function check(version) {
    await clickButton("checkUpdate");
    await waitFor("!$('refreshUpdate').hidden && $('updateText').innerText.includes('" + version + "')");
    assert.ok(await evaluate("$('releaseNotes').href.endsWith('/releases/tag/v" + version + "')"));
    assert.ok(await evaluate("$('appVersion').textContent==='v'+managerVersion"));
  }
  await loaded("1.0.0");
  assert.ok(await evaluate("$('updateBar').hidden"));
  for (const width of [320, 375, 731, 768, 1200]) {
    await send("Emulation.setDeviceMetricsOverride", {width, height:750, deviceScaleFactor:1, mobile:false});
    assert.ok(await evaluate("$('appVersion').getBoundingClientRect().width>0 && $('checkUpdate').getBoundingClientRect().width>70 && document.body.scrollWidth<=innerWidth"));
  }
  await check("1.1.0");
  await evaluate("navigator.locks.request('stepmania-editor',{mode:'shared'},()=>new Promise(r=>window.releaseEditor=r))");
  await waitFor("!!window.releaseEditor");
  await clickButton("refreshUpdate");
  await waitFor("$('updateText').textContent.includes('other tab')");
  await evaluate("releaseEditor()");
  await clickButton("refreshUpdate");
  await loaded("1.1.0");
  await check("1.2.0");
  await send("Page.reload", {ignoreCache:false});
  await loaded("1.2.0");
  // The pack added outside Studio during the first upgrade is still unscanned.
  await clickButton("rescan");
  await waitFor("!scanning && rows.length===2 && rows.some(s => s.title==='Extra')");
  await check("1.3.0");
  await clickButton("refreshUpdate");
  await loaded("1.2.0", 2, true);
}

async function test() {
  const {targetId} = await send("Target.createTarget", {url:"about:blank"});
  sessionId = (await send("Target.attachToTarget", {targetId, flatten:true})).sessionId;
  await send("Page.enable");
  await send("Page.navigate", {url});
  if (mode === "updates") return testUpdates();
  await testWarmStart();
  await waitFor("typeof rows !== 'undefined' && rows.length === 4855 && !scanning");
  await testLibrarySearch();
  await testEditorHelp();
  await testDwiInstall();
  await testRepeatedSma();
  await testFullInstall();
  await testMoviePlayback();
  await testCenteredMovie();
  await testEarlyMovie();
  await testLegacyCharts();
  await testHoldRelease();
  await testSyncCheck();
  await evaluate("viewport.scrollTop = viewport.scrollHeight");
  await waitFor("drawn.has(4854)");
  assert.ok(await evaluate("drawn.size < 100"));
  await evaluate("$('roots').lastChild.click()");
  assert.equal(await evaluate("root"), "Songs 2");
  await evaluate("document.querySelector('.card').click()");
  await waitFor("edit && !edit.busy");
  assert.ok(await evaluate("songSeek.disabled && $('playSong').disabled && $('replaySong').disabled"));
  await checkSyncOption(true, true);
  // An old server can serve the main editor without the accompanying player.
  await evaluate("window.savedPreview=createChartPreview; createChartPreview=undefined");
  await clickButton("chartTab");
  assert.ok(await evaluate("$('videoPanel').hidden && $('chartMessage').innerText.includes('restart')"));
  await clickButton("videoTab");
  await evaluate("createChartPreview=window.savedPreview");
  await clickButton("chartTab");
  await waitFor("$('chartMessage').textContent.includes('No supported charts')");
  assert.ok(await evaluate("$('chartChoice').disabled && $('chartStage').hidden"));
  await evaluate("dialog.close()");
  await waitFor("!edit");

  await evaluate("$('clear').click(); $('query').value='test song'; filter()");
  await testChartEditing();
  await testChartShortcut(false);
  await evaluate("document.querySelector('.card').click()");
  await waitFor("edit && !edit.busy && !songSeek.disabled");
  assert.ok(await evaluate("!edit.source && songSeek.max > 5.9 && !$('music').matches(':disabled')"));
  assert.ok(await evaluate("$('playCut').disabled && $('replayCut').disabled && $('fade').disabled && $('render').disabled"));
  await checkSyncOption(true);
  await clickButton("music");
  await checkMovieDates(3);
  await seekSong(2.3);
  assert.ok(await evaluate("audio.paused && Math.abs(audio.currentTime-2.3)<0.05 && $('songClock').textContent.startsWith('0:02.3')"));
  await evaluate("$('playSong').click()");
  await waitFor("!audio.paused && audio.currentTime>2.4 && songSeek.valueAsNumber>2.3");
  await seekSong(1.1);
  assert.ok(await evaluate("!audio.paused && Math.abs(audio.currentTime-1.1)<0.5"));
  await evaluate("$('playSong').click()");
  await waitFor("audio.paused && $('playSong').title==='Play song'");
  const paused = await evaluate("audio.currentTime");
  await clickButton("playSong");
  await waitFor("!audio.paused && !audio.seeking");
  assert.ok(Math.abs(await evaluate("audio.currentTime") - paused) < .7);
  await clickButton("replaySong");
  await waitFor("!audio.paused && audio.currentTime<.7");
  await evaluate("dialog.close()");
  await waitFor("!edit && audio.paused && !audio.hasAttribute('src')");
  await evaluate("$('each').click()");
  await waitFor("rows.length===3 && document.querySelectorAll('.art img').length===3 && [...document.images].every(i=>i.naturalWidth)");
  await testChartShortcut(true);
  await evaluate("document.querySelector('.card').click()");
  await waitFor("edit && !edit.busy && edit.source && video.readyState>=2");
  assert.equal(await evaluate("edit.label"), "demo.mp4");
  await checkSyncOption(true);
  assert.equal(await evaluate("songSeek.valueAsNumber"), 0);
  await evaluate("[...$('current').children].find(b=>b.innerText.includes('mv-bg.mp4')).click()");
  await waitFor("!edit.busy && edit.label==='mv-bg.mp4' && video.readyState>=2");
  await testVideoSync();
  await clickButton("music");
  await independentPlayback();
  await testChartPreview();
  await checkSyncOption(false);
  if (mode === "online") {
    await evaluate("$('terms').value='StepMania Springtime Kommisar'; $('searchForm').requestSubmit()");
    await waitFor("!edit.busy && $('matches').childElementCount>0");
    await waitFor("document.querySelector('#matches .quality strong') !== null");
    assert.ok(await evaluate("document.querySelectorAll('#matches .quality').length===$('matches').childElementCount"));
    await evaluate("$('terms').value='https://youtu.be/jNQXAC9IVRw'; $('searchForm').requestSubmit()");
    await waitFor("!edit.busy && edit.label.includes('youtu.be') && video.readyState>=2");
  } else {
    await testVideoSearch();
  }
  await checkSyncOption(false);
  await clickButton("music");
  await clickButton("playCut");
  await waitFor("!audio.paused && !video.paused && audio.currentTime>.1");
  await clickButton("playCut");
  await clickButton("music");
  await evaluate("$('render').click()");
  await waitFor("edit.cut && !edit.busy && video.readyState>=2");
  await checkInstallButton(true);
  await independentPlayback();
  await uploadVideo(localFile);
  await waitFor("!edit.busy && edit.label==='preview.avi' && video.readyState>=2");
  assert.ok(await evaluate("$('review').hidden && $('install').disabled && !$('render').disabled"));
  await checkSyncOption(false);
  await clickButton("music");
  await evaluate("video.currentTime=2.4");
  await waitFor("!video.seeking");
  await evaluate("$('from').click(); video.currentTime=5.7");
  await waitFor("!video.seeking");
  await evaluate("$('to').click()");
  assert.deepEqual(await evaluate("[start(),end()]"), [2.4, 5.7]);
  await testCutControls();
  await seekSong(1.3);
  await waitFor("!audio.paused && audio.currentTime>=1.3 && Math.abs(video.currentTime-audio.currentTime-2.65)<0.2");
  assert.deepEqual(await evaluate("[start(),end()]"), [2.4, 5.7]);
  await evaluate("$('render').click()");
  await waitFor("edit.cut && !edit.busy");
  assert.ok(await evaluate("Math.abs(edit.cut.duration-3.3)<0.1"));
  const filename = "Demo - Test Song.mp4";
  assert.deepEqual(await evaluate("[$('export').download, $('export').title]"), [filename, filename]);
  await send("Browser.setDownloadBehavior", {behavior:"allow", downloadPath:process.cwd()});
  await clickButton("export");
  for (let attempt=0; attempt<60 && !fs.existsSync(filename); attempt++) await sleep(100);
  assert.equal(fs.statSync(filename).size, await evaluate("edit.cut.size"));
  await testCutControls();
  await seekSong(1.5);
  await waitFor("!audio.paused && audio.currentTime>=1.5 && Math.abs(video.currentTime-audio.currentTime-0.25)<0.2");
  await seekSong(4.5);
  await waitFor("!edit.playing && video.paused && !audio.paused && audio.currentTime>4.6");
  assert.ok(await evaluate("edit.cut && !$('review').hidden"));
  const beforeInstall = dialogs.length;
  await evaluate("$('each').click()");
  await clickButton("install");
  await waitFor("!edit && rows[0].kind==='Managed'");
  assert.equal(dialogs.length, beforeInstall, "Install should proceed without a dialog");
  await evaluate("document.querySelector('.card').click()");
  await waitFor("edit && !edit.busy && !$('undo').hidden");
  await checkMovieDates(4);
  await evaluate("$('undo').click()");
  await waitFor("!edit && rows[0].kind==='Pack video'");
  assert.deepEqual(dialogs.slice(beforeInstall), ["confirm"], "Undo should still ask for confirmation");
  await testPreviewFallback();
}

const timeout = setTimeout(() => { chrome.kill(); process.exit(1); }, 145000);
test().catch(error => {console.error(error); process.exitCode=1;}).finally(() => {
  clearTimeout(timeout);
  chrome.kill();
});
