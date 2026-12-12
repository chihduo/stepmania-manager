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

async function test() {
  const {targetId} = await send("Target.createTarget", {url:"about:blank"});
  sessionId = (await send("Target.attachToTarget", {targetId, flatten:true})).sessionId;
  await send("Page.enable");
  await send("Page.navigate", {url});
  await waitFor("typeof rows !== 'undefined' && rows.length === 4855 && !scanning");
  await evaluate("viewport.scrollTop = viewport.scrollHeight");
  await waitFor("drawn.has(4854)");
  assert.ok(await evaluate("drawn.size < 100"));
  await evaluate("$('roots').lastChild.click()");
  assert.equal(await evaluate("root"), "Songs 2");
  await evaluate("$('clear').click(); $('query').value='test song'; filter(); $('each').click()");
  await waitFor("rows.length===2 && document.querySelectorAll('.art img').length===2 && [...document.images].every(i=>i.naturalWidth)");
  await evaluate("document.querySelector('.card').click()");
  await waitFor("edit && !edit.busy && edit.source && video.readyState>=2");
  assert.equal(await evaluate("edit.label"), "demo.mp4");
  if (mode === "online") {
    await evaluate("$('terms').value='StepMania Springtime Kommisar'; $('searchForm').requestSubmit()");
    await waitFor("!edit.busy && $('matches').childElementCount>0");
    await evaluate("$('terms').value='https://youtu.be/jNQXAC9IVRw'; $('searchForm').requestSubmit()");
    await waitFor("!edit.busy && edit.label.includes('youtu.be') && video.readyState>=2");
  }
  const {root} = await send("DOM.getDocument");
  const {nodeId} = await send("DOM.querySelector", {nodeId:root.nodeId, selector:"#upload"});
  await send("DOM.setFileInputFiles", {nodeId, files:[localFile]});
  await waitFor("!edit.busy && edit.label==='preview.avi' && video.readyState>=2");
  await evaluate("video.currentTime=2.4");
  await waitFor("!video.seeking");
  await evaluate("$('from').click(); video.currentTime=5.7");
  await waitFor("!video.seeking");
  await evaluate("$('to').click()");
  assert.deepEqual(await evaluate("[start(),end()]"), [2.4, 5.7]);
  await evaluate("$('play').click()");
  await waitFor("!audio.paused && audio.currentTime>0.1");
  await evaluate("$('render').click()");
  await waitFor("edit.cut && !edit.busy");
  assert.ok(await evaluate("Math.abs(edit.cut.duration-3.3)<0.1"));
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
