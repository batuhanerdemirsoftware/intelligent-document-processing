// Progressive enhancement only: every page works without this file.
(function () {
  "use strict";

  // Drop zone: drag files onto the slot, upload on drop, show an uploading state.
  var zone = document.querySelector("[data-dropzone]");
  if (zone) {
    var input = zone.querySelector("input[type=file]");
    var busy = zone.querySelector(".slot-busy");
    var send = function () { if (busy) { busy.hidden = false; } zone.submit(); };
    ["dragenter", "dragover"].forEach(function (t) {
      zone.addEventListener(t, function (e) { e.preventDefault(); zone.classList.add("drag"); });
    });
    ["dragleave", "drop"].forEach(function (t) {
      zone.addEventListener(t, function () { zone.classList.remove("drag"); });
    });
    zone.addEventListener("drop", function (e) {
      e.preventDefault();
      if (e.dataTransfer && e.dataTransfer.files.length) { input.files = e.dataTransfer.files; send(); }
    });
    // Choosing files with the keyboard does not submit by itself (no surprise context change).
    var chosen = zone.querySelector(".slot-chosen");
    input.addEventListener("change", function () {
      if (chosen) { chosen.textContent = input.files.length ? input.files.length + " file(s) chosen. Press Upload." : ""; }
    });
    zone.addEventListener("submit", function () { if (busy) { busy.hidden = false; } });
  }

  // While documents are being read, poll and reload when the queue changes.
  var poller = document.querySelector("[data-poll]");
  if (poller) {
    var last = null;
    var tick = function () {
      fetch(poller.getAttribute("data-poll"), { headers: { Accept: "application/json" }, credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (!d) { return; }
          var sig = JSON.stringify(d.counts);
          if (last !== null && sig !== last) { window.location.reload(); return; }
          last = sig;
          if (d.reading > 0) { window.setTimeout(tick, 1500); } else if (last !== null) { window.location.reload(); }
        })
        .catch(function () { window.setTimeout(tick, 4000); });
    };
    window.setTimeout(tick, 1200);
  }

  // Review: hovering or focusing a field lights up its source region on the page.
  var rects = {};
  document.querySelectorAll("rect.hl[data-field]").forEach(function (r) {
    (rects[r.getAttribute("data-field")] = rects[r.getAttribute("data-field")] || []).push(r);
  });
  var on = function (name, state, scroll) {
    (rects[name] || []).forEach(function (r, i) {
      r.classList.toggle("on", state);
      if (state && scroll && i === 0) {
        var fig = r.closest("figure"), box = r.getBBox(), svg = r.ownerSVGElement;
        var y = fig.offsetTop + box.y / 1000 * svg.clientHeight - 140;
        var pane = fig.closest(".lightbox");
        if (pane && (y < pane.scrollTop || y > pane.scrollTop + pane.clientHeight - 200)) {
          pane.scrollTo({ top: y, behavior: "smooth" });
        }
      }
    });
  };
  document.querySelectorAll("[data-field]").forEach(function (el) {
    if (el.tagName.toLowerCase() === "rect") { return; }
    var name = el.getAttribute("data-field");
    el.addEventListener("mouseenter", function () { el.classList.add("on"); on(name, true, false); });
    el.addEventListener("mouseleave", function () { el.classList.remove("on"); on(name, false, false); });
    el.addEventListener("focusin", function () { el.classList.add("on"); on(name, true, true); });
    el.addEventListener("focusout", function () { el.classList.remove("on"); on(name, false, false); });
  });

  // After saving a field, put the cursor back where the reviewer was.
  if (window.location.hash.indexOf("#f-") === 0) {
    var target = document.getElementById(window.location.hash.slice(1));
    var field = target && (target.matches("input") ? target : target.querySelector("input[name=value]"));
    if (field) { field.focus({ preventScroll: false }); }
  }
})();
