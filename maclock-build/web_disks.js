// SPDX-FileCopyrightText: 2026 Wells Riley
// SPDX-License-Identifier: GPL-3.0-or-later
// The Disks window on the Mini's web page, and adding a disk during setup
// (mac_disks.py has the other side). The Macintosh Mini ESP32's main/web_disks.js,
// with what the Pi adds: disk images in the home folder that aren't the Mac's show
// too, with Mount and Unmount, one note says a restart applies what's changed, and a copy
// is asked for with the key /disks.json gives. An upload goes in pieces of about 1 MB,
// compressed by the browser when it can, so a mostly empty disk goes fast
// and the page never holds more than a piece.
var MiniDisks = (function () {
  "use strict";
  var PIECE = 1 << 20;	// sent at a time
  var SPAN = 64 << 20;	// of the file, at most, in one compressed piece: an empty disk packs very small,
                        // and the Mini has to write all of it out before it answers
  var FORMATS = "A Mac disk image (.hda, .dsk, .img, .hfv), or a .zip of one.";
  var ICON = '<svg class="dico" width="32" height="10" viewBox="0 0 32 10" shape-rendering="crispEdges" aria-hidden="true">' +
    '<rect x="1" y="1" width="30" height="8" fill="#fff"/><path d="M1 0h30v1H1zM0 1h1v8H0zM31 1h1v8h-1zM1 9h30v1H1zM4 6h2v1H4z"/></svg>';
  var DOTS = '<svg width="13" height="3" viewBox="0 0 13 3" aria-hidden="true"><circle cx="1.5" cy="1.5" r="1.5"/>' +
    '<circle cx="6.5" cy="1.5" r="1.5"/><circle cx="11.5" cy="1.5" r="1.5"/></svg>';

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function size(n) {
    var mb = n / 1048576;
    if (mb >= 1024) return (mb / 1024).toFixed(1).replace(/\.0$/, "") + " GB";
    return mb >= 1 ? Math.round(mb) + " MB" : (n ? Math.max(1, Math.round(n / 1024)) : 0) + " KB";
  }
  function quoted(s) { return "“" + s + "”"; }
  // The last two words stay together, so a message never ends with one word on a line
  function glue(s) { return s.replace(/ (\S+)$/, "\u00a0$1"); }
  function post(url, fields) {
    var body = Object.keys(fields || {}).map(function (k) { return k + "=" + encodeURIComponent(fields[k]); }).join("&");
    return fetch(url, { method: "POST", body: body, headers: { "Content-Type": "application/x-www-form-urlencoded" } })
      .then(function (r) { return r.json(); });
  }
  function list() {
    return fetch("/disks.json", { cache: "no-store" }).then(function (r) { return r.json(); });
  }
  function bar(fraction) {
    return '<div class="prog"><i style="width:' + Math.round(Math.max(0, Math.min(1, fraction)) * 100) + '%"></i></div>';
  }

  // ------------------------------------------------------------ upload
  async function upload(file, progress) {
    var head = new Uint8Array(await file.slice(0, 4).arrayBuffer());
    var zip = head[0] === 0x50 && head[1] === 0x4b && head[2] === 3 && head[3] === 4;
    var deflate = !zip && typeof CompressionStream === "function";
    var sent = 0, read = 0, result = null;
    async function piece(blob, last) {
      var r = await fetch("/disks/upload", { method: "POST", body: blob, headers: {
        "X-Disk-Name": encodeURIComponent(file.name), "X-Disk-Size": String(file.size), "X-Disk-Offset": String(sent),
        "X-Disk-Done": String(read), "X-Disk-Deflate": deflate ? "1" : "0", "X-Disk-Last": last ? "1" : "0" } });
      var j = await r.json();
      if (j.error) { var e = new Error(j.error); e.mini = true; throw e; }
      sent += blob.size;
      return j;
    }
    if (!deflate) {
      for (var o = 0; ; o += PIECE) {
        var end = Math.min(file.size, o + PIECE);
        read = end;
        result = await piece(file.slice(o, end), end >= file.size);
        progress(file.size ? read / file.size : 1);
        if (end >= file.size) return result;
      }
    }
    var counter = new TransformStream({ transform: function (chunk, c) { read += chunk.byteLength; c.enqueue(chunk); } });
    var reader = file.stream().pipeThrough(counter).pipeThrough(new CompressionStream("deflate-raw")).getReader();
    var parts = [], have = 0, from = 0;
    for (;;) {
      var x = await reader.read();
      if (!x.done) { parts.push(x.value); have += x.value.byteLength; }
      if (have >= PIECE || (have && read - from >= SPAN) || x.done) {
        result = await piece(new Blob(parts), x.done);
        parts = []; have = 0; from = read;
        progress(file.size ? read / file.size : 1);
      }
      if (x.done) return result;
    }
  }

  // The two ways to add a disk: Upload… opens the file picker and sends what's
  // picked; or a link and Download. opts.done(file) once an upload is in,
  // opts.linked() once a link is downloading, opts.cancel() if offered,
  // opts.busy(on) around an upload, opts.hint to list the formats.
  function addForm(el, opts, error) {
    el.innerHTML = (error ? '<div class="err">' + esc(error) + "</div>" : "") +
      '<input id="dfile" type="file" hidden><div class="up"><button id="dup" type="button">Upload…</button>' +
      (opts.cancel ? '<button id="dcancel" type="button">Cancel</button>' : "") + "</div>" +
      '<div class="addrow"><input id="durl" type="url" inputmode="url" autocapitalize="off" autocorrect="off" spellcheck="false"' +
      ' placeholder="Or paste a link" aria-label="A link to a disk image"><button id="dlink" type="button">Download</button></div>' +
      (opts.hint ? '<p class="hint">' + FORMATS + "</p>" : "");
    var $ = function (id) { return el.querySelector("#" + id); };
    if (opts.cancel) $("dcancel").onclick = function () { opts.cancel(); };
    $("dup").onclick = function () { $("dfile").click(); };
    $("dfile").onchange = function () {
      var f = this.files[0];
      if (!f) return;
      opts.busy && opts.busy(true);
      var show = function (fraction) {
        el.innerHTML = "<p>Uploading <b>" + esc(f.name) + "</b>…</p>" + bar(fraction) +
          '<p class="small">' + Math.floor(fraction * 100) + "% · " + size(fraction * f.size) + " of " + size(f.size) +
          " · keep this page open</p>";
      };
      show(0);
      upload(f, show).then(function (j) {
        opts.busy && opts.busy(false);
        opts.done(j.file);
      }, function (e) {
        opts.busy && opts.busy(false);
        addForm(el, opts, e.mini ? e.message : "The upload stopped part way. Try again, and keep the page open until it’s done.");
      });
    };
    $("dlink").onclick = function () {
      var u = $("durl").value.trim();
      if (!u) { $("durl").focus(); return; }
      this.disabled = true;
      post("/disks/link", { url: u }).then(function (j) {
        if (j.error) addForm(el, opts, j.error);
        else opts.linked();
      }, function () { addForm(el, opts, "The Mini didn’t answer. Try again."); });
    };
  }

  // ------------------------------------------------------------ setup
  function setupAdd(el) {
    addForm(el, {
      hint: true,
      done: function () { location.href = "/"; },
      linked: function () { location.href = "/"; }
    });
  }

  // ------------------------------------------------------------ the Disks window
  // One line a disk, each with a ⋯ menu of what it can do; Add a Disk… opens
  // the two ways to add one.
  function window_(body) {
    // watching: the job this page started (a link, our disk, a copy), once known; -1 while it's
    // the next one after watchFrom
    var data = null, mode = "list", watching = 0, watchFrom = 0, added = null, error = "", timer = 0;
    var restarting = false, wentDown = false, sawBusy = false, restartAt = 0, menu = null;
    // What Restart does, as the Mini tells the screen (web_screen.js): "asks" asks Mac OS
    // first, through Maclock Status; "now" restarts at once; "busy" while Mac OS restarts
    var how = "now";
    var ask = document.createElement("dialog"), text = null;
    ask.className = "ask";
    document.body.appendChild(ask);

    // The action is the default button, except one that can't be undone: then Cancel is.
    // text() is asked again if what Restart does changes while it's open.
    function confirm(text_, yes, then, risky) {
      text = text_;
      ask.innerHTML = "<p>" + esc(glue(text())) + '</p><div class="acts"><button class="no' + (risky ? ' dflt" autofocus' : '"') +
        ' type="button">Cancel</button><button class="yes' + (risky ? '"' : ' dflt" autofocus') + ' type="button">' + esc(yes) + "</button></div>";
      ask.querySelector(".no").onclick = function () { ask.close(); };
      ask.querySelector(".yes").onclick = function () { ask.close(); then(); };
      ask.showModal();
    }
    // What a restart does to what's open on the Mac, as on the settings page's Restart
    function unsaved() {
      return how === "asks" ? "Open applications will quit first and ask you to save any changes." :
        "Anything not saved will be lost.";
    }

    document.addEventListener("minirestart", function (e) {
      how = e.detail;
      if (ask.open && text) ask.querySelector("p").textContent = glue(text());
      if (!restarting) return;
      if (how === "busy") sawBusy = true;
      // Mac OS stopped restarting, and the Mini never went: a "Save changes?" was cancelled
      else if (sawBusy && !wentDown) { restarting = false; mode = "list"; refresh(); }
    });

    function poll(soon) {
      clearTimeout(timer);
      timer = setTimeout(refresh, soon ? 2000 : 15000);
    }

    function refresh() {
      list().then(function (j) {
        // Restarting: the Mini answers until it goes; wait until it's back, or Mac OS
        // stops restarting. Neither in 15 s: nothing started, so show the disks again.
        if (restarting && !wentDown && (sawBusy || Date.now() - restartAt < 15000)) { poll(true); return; }
        data = j;
        if (restarting) { restarting = false; mode = "list"; added = null; }
        var job = j.job;
        if (watching === -1 && job.id > watchFrom) watching = job.id;
        if (watching > 0 && job.id === watching && job.state !== "running") {
          watching = 0;
          if (job.state === "failed") error = job.why;
          else if (job.kind === "l" || job.kind === "o") added = job.file;
        }
        draw();
        poll(job.state === "running");
      }, function () {
        if (restarting) wentDown = true;
        poll(true);
      });
    }

    // Follow the next job the Mini starts: the one this page is asking for
    function watch() {
      watching = -1;
      watchFrom = data ? data.job.id : 0;
    }

    function find(file) {
      for (var i = 0; data && i < data.disks.length; i++) if (data.disks[i].file === file) return data.disks[i];
      return null;
    }

    function failed() { error = "The Mini didn’t answer. Try again."; draw(); }

    function restart(file) {
      post("/disks/restart", file ? { file: file } : {}).then(function (j) {
        if (j.error) { error = j.error; draw(); return; }
        going();
      }, failed);
    }

    // While Mac OS restarts, applications can ask to save on the Mac's screen
    function going() {
      restarting = true;
      wentDown = false;
      sawBusy = how === "busy";	// a restart already under way
      restartAt = Date.now();
      closeMenu();
      body.innerHTML = "<p>Your Mac is restarting…</p>";
      poll(true);
    }

    function jobBlock(job) {
      var f = job.total ? job.done / job.total : 0, pct = Math.floor(f * 100) + "%";
      if (job.kind === "c")
        return "<p>Sending <b>" + esc(job.name) + "</b> to this browser…</p>" + bar(f) +
          '<p class="small">' + pct + " · your Mac carries on when it’s done</p>";
      if (job.kind === "o")
        return "<p>Getting Mac OS 8.1…</p>" + bar(f) + '<p class="small">' + pct + "</p>";
      if (job.kind === "l")
        return "<p>Downloading <b>" + esc(job.name) + "</b>…</p>" + bar(f) +
          '<p class="small">' + (job.total ? pct + " · " + size(job.done) + " of " + size(job.total) : size(job.done)) + "</p>";
      return "<p>A disk is coming in from another browser…</p>" + bar(f);
    }

    function closeMenu() {
      if (menu) { menu.remove(); menu = null; }
    }

    function openMenu(row, d) {
      closeMenu();
      // Another disk that can start up the Mac, and isn't being deleted
      var others = data.disks.filter(function (x) { return x !== d && x.boots && x.mounted; }).length;
      var spare = !d.mounted || !d.boots || others > 0;	// the Mac can still start up without it
      var items = [
        d.mounted ? ["start", "Use as Startup Disk", d.boots && !d.startup] : null,
        d.marked ? null : d.mounted ? ["unmount", "Unmount", spare] : ["mount", "Mount", true],
        ["copy", "Download", true],
        d.marked ? ["undo", "Undo Delete", true] : ["delete", "Delete…", spare]
      ].filter(Boolean);
      menu = document.createElement("div");
      menu.className = "menu";
      menu.setAttribute("role", "menu");
      menu.innerHTML = items.map(function (it) {
        return '<button type="button" role="menuitem" data-act="' + it[0] + '"' + (it[2] ? "" : " disabled") + ">" + it[1] + "</button>";
      }).join("");
      menu.querySelectorAll("button").forEach(function (b) {
        b.onclick = function (e) { e.stopPropagation(); closeMenu(); act(b.getAttribute("data-act"), d); };
      });
      row.appendChild(menu);
      var first = menu.querySelector("button:not([disabled])");
      if (first) first.focus();
    }
    document.addEventListener("click", function (e) { if (menu && !menu.contains(e.target)) closeMenu(); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") closeMenu(); });

    function draw() {
      if (mode === "add" || mode === "uploading" || restarting) return;
      closeMenu();
      if (!data) { body.innerHTML = '<p class="small">Looking at the SD card…</p>'; return; }
      var job = data.job, busy = job.state === "running", h = "";
      if (error) h += '<div class="err">' + esc(error) + "</div>";
      // Every change waits for a restart, so one restart does any number of them
      var waiting = data.mac && data.disks.filter(function (d) { return d.marked || d.pending; });
      if (waiting && waiting.length) h += '<div class="note"><span>Restart to apply changes</span>' +
        '<button class="drestart" type="button">Restart now</button></div>';
      if (busy) h += jobBlock(job);
      h += '<div class="well dl">';
      data.disks.forEach(function (d, i) {
        // What it is to the Mac, then whether that waits for a restart
        var tag = d.marked ? "" : d.startup ? '<span class="tag">Startup</span>' :
          d.mounted ? "" : '<span class="tag off">Not mounted</span>';
        if (d.marked || (d.pending && data.mac)) tag += '<span class="tag del">Restart required</span>';
        h += '<div class="dr' + (d.marked ? " gone" : "") + '">' + ICON + '<span class="nm"><span class="nl"><span class="n">' +
          esc(d.name) + "</span>" + tag + '</span><span class="z">' + size(d.size) + "</span></span>" +
          (busy ? "" : '<button class="dots" type="button" data-i="' + i + '" aria-haspopup="menu" aria-label="' +
            esc("What to do with " + d.name) + '">' + DOTS + "</button>") + "</div>";
      });
      if (!data.disks.length) h += '<p class="small" style="margin:0;padding:10px">No disks on the SD card.</p>';
      h += '</div><div class="foot"><span class="muted">' + size(data.free) + " free on the SD card</span>" +
        (busy ? "" : '<button id="daddb" type="button">Add a Disk…</button>') + "</div>";
      if (!busy) h += '<div id="dadd">' + (data.ours ? "" : '<p class="or"><a href="#" id="dours">Get Mac OS 8.1 again</a></p>') + "</div>";
      body.innerHTML = h;
      body.querySelectorAll(".dots").forEach(function (b) {
        b.onclick = function (e) {
          e.stopPropagation();
          var d = data.disks[+b.getAttribute("data-i")];
          if (menu && menu.parentNode === b.parentNode) closeMenu();
          else openMenu(b.parentNode, d);
        };
      });
      body.querySelectorAll(".drestart").forEach(function (b) { b.onclick = function () { restart(""); }; });
      var addb = body.querySelector("#daddb");
      if (addb) addb.onclick = function () {
        error = "";
        mode = "add";
        addb.hidden = true;
        var box = body.querySelector("#dadd");
        box.className = "rule";
        addForm(box, {
          cancel: function () { mode = "list"; draw(); },
          busy: function (on) { mode = on ? "uploading" : "add"; },
          done: function (file) { added = file; mode = "list"; refresh(); },
          linked: function () { mode = "list"; watch(); refresh(); }
        });
      };
      var ours = body.querySelector("#dours");
      if (ours) ours.onclick = function (e) {
        e.preventDefault();
        watch();
        post("/disks/ours").then(function (j) {
          if (j.error) { error = j.error; watching = 0; }
          refresh();
        });
      };
    }

    function act(what, d) {
      error = "";
      if (what === "start")
        confirm(function () { return "Start up from " + quoted(d.name) + "? Your Mac restarts. " + unsaved(); }, "Restart",
          function () { restart(d.file); });
      else if (what === "copy")
        confirm(function () {
          return "Download a copy of " + quoted(d.name) + " (" + size(d.size) + ")? Your Mac pauses while it downloads and " +
            "carries on when it’s done.";
        }, "Download", function () {
          watch();
          var a = document.createElement("a");
          a.href = "/disks/copy?file=" + encodeURIComponent(d.file) + "&key=" + encodeURIComponent(data.key || "");
          a.download = d.file;
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(refresh, 1500);
        });
      else if (what === "delete")	// marked now, deleted when the Mac restarts
        confirm(function () { return "Delete " + quoted(d.name) + " from the SD card? This can’t be undone."; }, "Delete",
          function () {
            post("/disks/delete", { file: d.file }).then(function (j) {
              if (j.error) error = j.error;
              refresh();
            }, failed);
          }, true);
      else if (what === "mount" || what === "unmount")	// the Mac sees it at its next restart
        post("/disks/mount", { file: d.file, on: what === "mount" ? 1 : 0 }).then(function (j) {
          if (j.error) error = j.error;
          refresh();
        }, failed);
      else if (what === "undo")	// at once: nothing is lost by it
        post("/disks/delete", { file: d.file, undo: 1 }).then(function (j) {
          if (j.error) error = j.error;
          refresh();
        }, failed);
    }

    refresh();
  }

  return { addForm: addForm, setupAdd: setupAdd, window: window_ };
})();
