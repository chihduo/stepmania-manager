"use strict";

// Only a click on Check update contacts GitHub. Reloads can activate a package
// that this running manager has already downloaded and verified.
function createUpdatePanel() {
  const check = $("checkUpdate"), bar = $("updateBar"), refresh = $("refreshUpdate");
  const notes = $("releaseNotes"), dismiss = $("dismissUpdate");
  const editorLock = "stepmania-editor";
  let ready = "", applying = false;

  function show(message, error = false) {
    bar.hidden = false;
    bar.classList.toggle("error", error);
    $("updateText").textContent = message;
    refresh.hidden = notes.hidden = !ready;
    dismiss.hidden = !!ready || check.disabled && !error;
    if (ready) notes.href = "https://github.com/chihduo/stepmania-manager/releases/tag/v" + ready;
  }
  function prepared(version) {
    ready = version;
    show("Version " + version + " is ready. Refresh now or press F5 to use it.");
  }

  check.onclick = async () => {
    if (ready) return prepared(ready);
    check.disabled = true;
    show("Checking for updates to version " + managerVersion + "…");
    try {
      const result = await request("check-update", {});
      check.disabled = false;
      if (result.ready) prepared(result.ready);
      else show(result.message);
    } catch (error) {
      check.disabled = false;
      show("Update check failed. " + error.message, true);
    }
  };
  dismiss.onclick = () => { bar.hidden = true; };

  async function activate() {
    if (applying || !ready) return;
    if (edit || scanning) return show("Finish editing or scanning, then refresh again.", true);
    applying = true;
    check.disabled = refresh.disabled = true;
    $("viewport").inert = true;
    try {
      show("Starting version " + ready + "…");
      await request("apply-update", {version:ready});
      try { sessionStorage.setItem("managerUpdate", ready); } catch {}
      location.reload();
    } catch (error) {
      $("viewport").inert = false;
      applying = check.disabled = refresh.disabled = false;
      show(error.message, true);
    }
  }

  function apply() {
    if (!navigator.locks) return activate();
    return navigator.locks.request(editorLock, {ifAvailable:true}, lock => {
      if (lock) return activate();
      show("Close the editor in the other tab, then refresh again.", true);
    });
  }
  refresh.onclick = apply;
  window.addEventListener("beforeunload", event => {
    if (ready && edit && !applying) {
      event.preventDefault();
      event.returnValue = true;
    }
  });

  function editing() {
    // Coordinate tabs on this private origin without a heartbeat or network poll.
    navigator.locks?.request(editorLock, {mode:"shared"}, () => {
      if (dialog.open) return new Promise(done => dialog.addEventListener("close", done, {once:true}));
    });
  }

  function initialize(release) {
    check.disabled = false;
    check.title = "Installed version " + release.current;
    let expected;
    try {
      expected = sessionStorage.getItem("managerUpdate");
      sessionStorage.removeItem("managerUpdate");
    } catch {}
    if (release.ready) {
      prepared(release.ready);
      if (performance.getEntriesByType("navigation")[0]?.type === "reload") apply();
    } else if (release.notice) {
      show(release.notice, true);
    } else if (expected === release.current) {
      show("Updated to version " + release.current + ".");
    }
  }
  return {initialize, editing};
}
