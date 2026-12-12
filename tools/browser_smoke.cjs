// Run via browser_smoke.py, which owns the test server, media and disposable Chrome profile.
const {spawn} = require("node:child_process");
const assert = require("node:assert/strict");
const [browser, url, localFile, mode] = process.argv.slice(2);
const chrome = spawn(browser, [
  "--headless", "--log-level=3", "--user-data-dir=" + process.cwd() + "/profile", "--remote-debugging-pipe",
  "--disable-background-networking", "--no-first-run", "--no-default-browser-check",
  "--disable-extensions", "--disable-component-update", "--disable-sync", "--disable-gpu",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1" + (mode === "online" ? ", EXCLUDE i.ytimg.com" : ""),
  "about:blank"
], {stdio:["ignore", "ignore", "inherit", "pipe", "pipe"]});

let id = 0, sessionId, buffer = "";
const pending = new Map();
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
    } else if (msg.method === "Page.javascriptDialogOpening") {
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

async function seekSong(seconds) {
  await evaluate("songSeek.value=" + seconds + "; songSeek.dispatchEvent(new Event('input'))");
  await waitFor("!audio.seeking && !video.seeking");
}

async function independentPlayback() {
  assert.ok(await evaluate("!$('independent').hidden && !$('music').checked && $('music').disabled"));
  await seekSong(2.1);
  await evaluate("$('play').click()");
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

async function test() {
  const {targetId} = await send("Target.createTarget", {url:"about:blank"});
  sessionId = (await send("Target.attachToTarget", {targetId, flatten:true})).sessionId;
  await send("Page.enable");
  await send("Page.navigate", {url});
  await waitFor("typeof rows !== 'undefined' && rows.length === 4855 && !scanning");
  await testLibrarySearch();
  await evaluate("viewport.scrollTop = viewport.scrollHeight");
  await waitFor("drawn.has(4854)");
  assert.ok(await evaluate("drawn.size < 100"));
  await evaluate("$('roots').lastChild.click()");
  assert.equal(await evaluate("root"), "Songs 2");
  await evaluate("document.querySelector('.card').click()");
  await waitFor("edit && !edit.busy");
  assert.ok(await evaluate("songSeek.disabled && $('playSong').disabled"));
  await evaluate("dialog.close()");
  await waitFor("!edit");

  await evaluate("$('clear').click(); $('query').value='test song'; filter(); document.querySelector('.card').click()");
  await waitFor("edit && !edit.busy && !songSeek.disabled");
  assert.ok(await evaluate("!edit.source && songSeek.max > 5.9"));
  await seekSong(2.3);
  assert.ok(await evaluate("audio.paused && Math.abs(audio.currentTime-2.3)<0.05 && $('songClock').textContent.startsWith('0:02.3')"));
  await evaluate("$('playSong').click()");
  await waitFor("!audio.paused && audio.currentTime>2.4 && songSeek.valueAsNumber>2.3");
  await seekSong(1.1);
  assert.ok(await evaluate("!audio.paused && Math.abs(audio.currentTime-1.1)<0.5"));
  await evaluate("$('playSong').click()");
  await waitFor("audio.paused");
  await evaluate("$('playSong').click(); dialog.close()");
  await waitFor("!edit && audio.paused && !audio.hasAttribute('src')");
  await evaluate("$('each').click()");
  await waitFor("rows.length===3 && document.querySelectorAll('.art img').length===3 && [...document.images].every(i=>i.naturalWidth)");
  await evaluate("document.querySelector('.card').click()");
  await waitFor("edit && !edit.busy && edit.source && video.readyState>=2");
  assert.equal(await evaluate("edit.label"), "demo.mp4");
  assert.equal(await evaluate("songSeek.valueAsNumber"), 0);
  await evaluate("[...$('current').children].find(b=>b.innerText.includes('mv-bg.mp4')).click()");
  await waitFor("!edit.busy && edit.label==='mv-bg.mp4' && video.readyState>=2");
  await independentPlayback();
  if (mode === "online") {
    await evaluate("$('terms').value='StepMania Springtime Kommisar'; $('searchForm').requestSubmit()");
    await waitFor("!edit.busy && $('matches').childElementCount>0");
    await evaluate("$('terms').value='https://youtu.be/jNQXAC9IVRw'; $('searchForm').requestSubmit()");
    await waitFor("!edit.busy && edit.label.includes('youtu.be') && video.readyState>=2");
    await independentPlayback();
  }
  await evaluate("$('render').click()");
  await waitFor("edit.cut && !edit.busy && video.readyState>=2");
  await independentPlayback();
  const {root} = await send("DOM.getDocument");
  const {nodeId} = await send("DOM.querySelector", {nodeId:root.nodeId, selector:"#upload"});
  await send("DOM.setFileInputFiles", {nodeId, files:[localFile]});
  await waitFor("!edit.busy && edit.label==='preview.avi' && video.readyState>=2");
  assert.ok(await evaluate("$('independent').hidden && $('music').checked"));
  await evaluate("video.currentTime=2.4");
  await waitFor("!video.seeking");
  await evaluate("$('from').click(); video.currentTime=5.7");
  await waitFor("!video.seeking");
  await evaluate("$('to').click()");
  assert.deepEqual(await evaluate("[start(),end()]"), [2.4, 5.7]);
  await evaluate("$('play').click()");
  await waitFor("!audio.paused && audio.currentTime>0.1");
  await seekSong(1.3);
  await waitFor("!audio.paused && audio.currentTime>=1.3 && Math.abs(video.currentTime-audio.currentTime-2.65)<0.2");
  assert.deepEqual(await evaluate("[start(),end()]"), [2.4, 5.7]);
  await evaluate("$('render').click()");
  await waitFor("edit.cut && !edit.busy");
  assert.ok(await evaluate("Math.abs(edit.cut.duration-3.3)<0.1"));
  await evaluate("$('play').click()");
  await waitFor("!audio.paused && audio.currentTime<1");
  await seekSong(1.5);
  await waitFor("!audio.paused && audio.currentTime>=1.5 && Math.abs(video.currentTime-audio.currentTime-0.25)<0.2");
  await seekSong(4.5);
  await waitFor("!edit.playing && video.paused && !audio.paused && audio.currentTime>4.6");
  assert.ok(await evaluate("edit.cut && !$('review').hidden"));
  await evaluate("$('each').click(); $('install').click()");
  await waitFor("!edit && rows[0].kind==='Managed'");
  await evaluate("document.querySelector('.card').click()");
  await waitFor("edit && !edit.busy && !$('undo').hidden");
  await evaluate("$('undo').click()");
  await waitFor("!edit && rows[0].kind==='Pack video'");
}

const timeout = setTimeout(() => { chrome.kill(); process.exit(1); }, 145000);
test().catch(error => {console.error(error); process.exitCode=1;}).finally(() => {
  clearTimeout(timeout);
  chrome.kill();
});
