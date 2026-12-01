// SPDX-FileCopyrightText: 2026 Wells Riley
// SPDX-License-Identifier: GPL-3.0-or-later
// The Settings window (mac_setup_web.py): playing a chime, the slider's fill,
// and saving without leaving the page, with a toast that says how it went; and
// for every script on the page, going to sign in when the Mini asks.
// The Macintosh Mini ESP32's main/web_settings.js, but for what a save answers:
// here a chime can fail to change too, so the answer says which chime is set
// (chime) and whether the name was the problem (bad_name).
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var form = $("sform"), name = $("h"), note = $("gnote"), said = $("said");
  var out = $("out");

  // A password was set, or changed, from somewhere else: the Mini answers 401
  // to everything, and loading the page again shows where to sign in
  var plain = window.fetch;
  window.fetch = function () {
    return plain.apply(this, arguments).then(function (r) {
      if (r.status === 401) location.reload();
      return r;
    });
  };

  $("play").onclick = async function () {
    var c = $("c").value;
    if (!c) return;
    this.disabled = true;
    try { await fetch("/play", { method: "POST", body: "chime=" + encodeURIComponent(c) }); } catch (e) {}
    this.disabled = false;
  };
  // How far along the slider's colour goes
  var l = $("l");
  l.oninput = function () { l.style.setProperty("--f", l.value / 100); };

  // Saved under a new name, the page came here saying so: not again on reload
  if (location.search === "?saved") history.replaceState(null, "", "/");

  // Toasts. A note fades by itself and is read out from the quiet line the
  // page keeps for it; a problem is an alert and stays until it's closed
  function unpad() { document.body.style.paddingTop = ""; }
  function toast(text, bad) {
    var old = document.querySelectorAll(".toast");
    for (var i = 0; i < old.length; i++) old[i].remove();
    unpad();
    var t = document.createElement("div"), s = document.createElement("span");
    t.className = "toast " + (bad ? "bad" : "ok");
    s.textContent = text;
    t.appendChild(s);
    if (bad) {
      t.setAttribute("role", "alert");
      var x = document.createElement("button");
      x.type = "button"; x.className = "x"; x.textContent = "×";
      x.setAttribute("aria-label", "Close");
      t.appendChild(x);
    } else {
      t.setAttribute("aria-hidden", "true");
      said.textContent = "";
      setTimeout(function () { said.textContent = text; }, 50);
    }
    document.body.appendChild(t);
  }
  document.addEventListener("click", function (e) {
    var x = e.target.closest && e.target.closest(".toast .x");
    if (x) { x.parentNode.remove(); unpad(); }
  });
  document.addEventListener("animationend", function (e) {
    if (e.animationName === "toast-out") e.target.remove();
  });
  // A page that opens with a problem starts below it, so the field it's about shows
  var first = document.querySelector(".toast.bad");
  if (first) document.body.style.paddingTop = (first.offsetHeight + 28) + "px";

  function nameOk(ok) {
    name.classList.toggle("bad", !ok);
    if (ok) name.removeAttribute("aria-invalid"); else name.setAttribute("aria-invalid", "true");
  }
  name.addEventListener("input", function () { nameOk(true); });

  // The web page password: its row says On or Off, and its button opens the
  // dialog that sets it or turns it off there and then, apart from Save
  var pwd = $("pwd"), pw = $("pw"), pwerr = $("pwerr"), pwoff = $("pwoff");
  function pwSay(text) { pwerr.textContent = text || ""; pwerr.hidden = !text; }
  function pwShow(on) {
    $("pwstate").textContent = on ? "On" : "Off";
    $("pwset").textContent = on ? "Change…" : "Set…";
    $("pwlabel").textContent = on ? "New password" : "Password";
    pwoff.hidden = !on;
    out.hidden = !on || !form.hasAttribute("data-live");
  }
  function pwSend(body, done) {
    var all = pwd.querySelectorAll("button");
    for (var i = 0; i < all.length; i++) all[i].disabled = true;
    fetch("/password", { method: "POST", body: body, headers: { "Content-Type": "application/x-www-form-urlencoded" } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (j) {
        pwShow(j.password);
        if (j.error) { pwSay(j.error); pw.focus(); return; }
        pwd.close();
        toast(done);
      })
      .catch(function () { pwSay("Your Mini didn't answer. Try again in a moment."); })
      .finally(function () { for (var i = 0; i < all.length; i++) all[i].disabled = false; });
  }
  $("pwset").onclick = function () { pw.value = ""; pwSay(""); pwd.showModal(); pw.focus(); };
  $("pwno").onclick = function () { pwd.close(); };
  pwoff.onclick = function () { pwSend("off=1", "Password turned off"); };
  $("pwform").addEventListener("submit", function (e) {
    e.preventDefault();
    if (!pw.value) { pwSay("Type a password."); pw.focus(); return; }
    pwSend("pw=" + encodeURIComponent(pw.value), "Password set");
  });
  out.onclick = function () {
    fetch("/signout", { method: "POST" }).catch(function () {}).then(function () { location.href = "/"; });
  };

  if (!form.hasAttribute("data-live")) return;	// during setup, saving goes on to the next page
  var save = form.querySelector("button[type=submit]"), label = save.textContent;
  function leave(to) { location.href = to; }
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    if (save.disabled) return;
    save.disabled = true;
    save.textContent = "Saving…";	// a new chime downloads first
    fetch("/settings", {
      method: "POST",
      headers: { Accept: "application/json" },
      body: new URLSearchParams(new FormData(form))
    }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      // Not an answer to this page (the Mini went back to setting up): show what it shows now
      if (!/json/.test(r.headers.get("Content-Type") || "")) { leave("/"); return null; }
      return r.json();
    }).then(function (j) {
      if (!j) return;
      // Opened by the old name, which is gone: on to the new one
      if (j.go) { leave(j.go); return; }
      if (!j.bad_name) name.value = j.hostname;	// as the Mini took it: "Kitchen Mac" is kitchen-mac
      $("c").value = j.chime;	// a chime that couldn't be downloaded goes back to the one set
      note.textContent = j.note;
      nameOk(!j.bad_name);
      toast(j.error || "Saved", !!j.error);
      if (j.bad_name) name.scrollIntoView({ block: "center", behavior: "smooth" });
    }).catch(function () {
      toast("Your Mini didn't answer. Try saving again in a moment.", true);
    }).finally(function () {
      save.disabled = false;
      save.textContent = label;
    });
  });
})();
