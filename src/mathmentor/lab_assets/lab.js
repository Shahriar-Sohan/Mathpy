// Shared front-end logic for the beginner Python labs.
//
// Everything on this page is driven by the ACTUAL trace returned by the
// backend (POST /api/labs/python/{skill_id}/run). Nothing on the page is a
// canned result: the visual, the per-event trace table, the meta line and the
// output box are all renders of the run's `steps` payload.
//
// Step-through contract
// ---------------------
// The page offers three honest paths, all driven by the same trace:
//
//   * Run  — executes the program and reveals EVERY event (full run).
//   * Step — starts the program from the beginning (when nothing is run),
//     reveals one event per press, and replays a finished run from the
//     beginning (press Step again after a full run).
//   * Replay — the replay path is just Step pressed again after a finished run.
//
// Every prefix of the trace renders honestly: the visual, the meta line, the
// trace table and the output box describe the events that have been revealed
// — never the final answer that lies ahead. Edits and Reset invalidate
// in-flight runs and clear stale visuals.
(function () {
  "use strict";

  var main = document.getElementById("lab");
  if (!main) return;

  var skillId = main.getAttribute("data-skill");
  var slug = main.getAttribute("data-slug");

  var code = document.getElementById("code");
  var starter = code ? code.value : "";
  var runBtn = document.getElementById("runBtn");
  var stepBtn = document.getElementById("stepBtn");
  var resetBtn = document.getElementById("resetBtn");
  var checkBtn = document.getElementById("checkBtn");
  var predictionInput = document.getElementById("predictInput");
  var predictionNote = document.getElementById("predictionNote");
  var banner = document.getElementById("banner");
  var visual = document.getElementById("visual");
  var meta = document.getElementById("meta");
  var trace = document.getElementById("trace");
  var outputBox = document.getElementById("outputBox");
  var stepCounter = document.getElementById("stepCounter");

  var state = {
    result: null,   // last run payload
    revealed: 0,    // how many trace events to show
    running: false,
    generation: 0,  // bumped on every edit/reset so stale in-flight results are dropped
  };

  function totalSteps() {
    return state.result && state.result.steps ? state.result.steps.length : 0;
  }

  function revealedSteps() {
    if (!state.result || !state.result.steps) return [];
    return state.result.steps.slice(0, Math.max(0, Math.min(state.revealed, state.result.steps.length)));
  }

  // Prefix view: position, iterations, variables and printed lines after the
  // revealed events — never the final answer that lies ahead.
  function prefixView() {
    var shown = revealedSteps();
    var position = shown.length
      ? (shown[shown.length - 1].position != null ? shown[shown.length - 1].position : 0)
      : 0;
    var iterations = 0;
    var variables = {};
    var output = [];
    shown.forEach(function (evt) {
      if (evt.kind === "loop") iterations += 1;
      if (evt.variables) variables = evt.variables;
      if (evt.kind === "print" && evt.output_line != null) output.push(evt.output_line);
    });
    return { position: position, iterations: iterations, variables: variables, output: output };
  }

  function escapeHtml(value) {
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function signed(value) {
    var n = Number(value);
    if (!Number.isFinite(n)) return String(value);
    return n > 0 ? "+" + n : String(n);
  }

  function isReducedMotion() {
    return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  function setBanner(kind, message) {
    if (!banner) return;
    banner.className = "banner " + kind;
    banner.textContent = message;
    banner.hidden = false;
  }

  function clearBanner() {
    if (!banner) return;
    banner.hidden = true;
    banner.textContent = "";
  }

  function eventSummary(evt) {
    switch (evt.kind) {
      case "start":
        return "begin";
      case "assign": {
        var parts = [];
        var vars = evt.variables || {};
        Object.keys(vars).forEach(function (k) { parts.push(k + " = " + vars[k]); });
        return "variables: " + parts.join(", ");
      }
      case "loop":
        return "i = " + evt.iteration;
      case "move":
        return signed(evt.move_delta) + " → position " + evt.position;
      case "print":
        return "print " + JSON.stringify(evt.output_line);
      default:
        return evt.kind;
    }
  }

  function renderTrace(result, revealed) {
    if (!trace) return;
    var steps = result && result.steps ? result.steps : [];
    if (!steps.length) {
      trace.innerHTML = '<div class="empty-state">Nothing to show yet.</div>';
      return;
    }
    var rows = steps.slice(0, revealed).map(function (evt) {
      var cls = "trace-row";
      return '<tr class="' + cls + '">' +
        '<td>' + escapeHtml(String(evt.tick)) + '</td>' +
        '<td>L' + escapeHtml(String(evt.line ?? "?")) + '</td>' +
        '<td>' + escapeHtml(evt.kind) + '</td>' +
        '<td>' + escapeHtml(eventSummary(evt)) + '</td>' +
        '</tr>';
    });
    var hidden = Math.max(0, steps.length - revealed);
    trace.innerHTML =
      '<table><thead><tr><th>#</th><th>line</th><th>event</th><th>detail</th></tr></thead>' +
      '<tbody>' + rows.join("") + '</tbody></table>' +
      (hidden > 0 ? '<p class="empty-state">' + hidden + ' event(s) hidden — press Step to reveal them.</p>' : '');
  }

  function renderMeta() {
    if (!meta) return;
    if (!state.result) { meta.innerHTML = ""; return; }
    var view = prefixView();
    var keys = Object.keys(view.variables);
    meta.innerHTML =
      '<span><strong>position</strong> ' + escapeHtml(String(view.position)) + '</span>' +
      '<span><strong>iterations</strong> ' + escapeHtml(String(view.iterations)) + '</span>' +
      '<span><strong>variables</strong> ' + escapeHtml(
        keys.map(function (k) { return k + "=" + view.variables[k]; }).join(", ") || "—"
      ) + '</span>';
  }

  function renderOutput() {
    if (!outputBox) return;
    if (!state.result) {
      outputBox.textContent = "— nothing printed yet —";
      outputBox.className = "output-box empty-state";
      return;
    }
    var lines = prefixView().output;
    if (!lines.length) {
      outputBox.textContent = "— nothing printed yet —";
      outputBox.className = "output-box empty-state";
      return;
    }
    outputBox.textContent = lines.join("\n");
    outputBox.className = "output-box";
  }

  function renderVisual() {
    if (typeof window.LabsVisuals === "undefined" || !window.LabsVisuals) return;
    var renderFn = window.LabsVisuals[slug];
    if (renderFn) renderFn(state.result, state.revealed, visual, state);
  }

  function renderStepCounter() {
    if (!stepCounter) return;
    var total = totalSteps();
    if (!state.result) { stepCounter.textContent = "No run yet."; return; }
    if (!total) { stepCounter.textContent = "Nothing to step through."; return; }
    stepCounter.textContent = "Events shown: " + state.revealed + " of " + total;
  }

  // Run/Step stay focusable and keyboard-reachable while a run is pending:
  // a natively `disabled` button drops keyboard focus to <body>, which is the
  // exact bug this page must not have. Instead the pending state is communicated
  // accessibly with aria-busy/aria-disabled (and the banner), never silently.
  function setBusy(btn, pending) {
    if (!btn) return;
    btn.disabled = false;
    if (pending) {
      btn.setAttribute("aria-busy", "true");
      btn.setAttribute("aria-disabled", "true");
    } else {
      btn.removeAttribute("aria-busy");
      btn.removeAttribute("aria-disabled");
    }
  }

  function updateButtons() {
    var total = totalSteps();
    var fullRun = !!state.result && total > 0 && state.revealed >= total;
    setBusy(runBtn, state.running);
    // Step is always available: it starts the program from the beginning,
    // single-steps one event at a time, and replays a finished run.
    setBusy(stepBtn, state.running);
    // Check reveals the final answer — only once the whole trace is on screen.
    if (checkBtn) checkBtn.disabled = state.running || !state.result || !fullRun;
    if (resetBtn) resetBtn.disabled = false; // always available: resets and cancels in-flight runs
  }

  function renderAll() {
    renderVisual();
    renderTrace(state.result, state.revealed);
    renderMeta();
    renderOutput();
    renderStepCounter();
    updateButtons();
  }

  // Clears the result state and drops any in-flight run. Never touches the
  // code editor itself.
  function clearResults() {
    state.generation += 1;
    state.result = null;
    state.revealed = 0;
    state.running = false;
    clearBanner();
    if (predictionNote) predictionNote.textContent = "";
    if (visual) visual.innerHTML = emptyHint();
    if (trace) trace.innerHTML = '<div class="empty-state">Nothing to show yet.</div>';
    if (meta) meta.innerHTML = "";
    if (outputBox) {
      outputBox.textContent = "— nothing printed yet —";
      outputBox.className = "output-box empty-state";
    }
    if (stepCounter) stepCounter.textContent = "No run yet.";
    updateButtons();
  }

  function renderReset() {
    if (code) code.value = starter;
    clearResults();
  }

  function emptyHint() {
    if (slug === "rover") {
      return '<p class="empty-state">The trail draws itself here once you press Run or Step.</p>';
    }
    return '<p class="empty-state">The rows draw themselves here once you press Run or Step.</p>';
  }

  function checkPrediction() {
    if (!state.result) {
      if (predictionNote) predictionNote.textContent = "Run or step through the program first.";
      return;
    }
    if (!state.result.ok) {
      if (predictionNote) predictionNote.textContent = "The program did not finish — fix it before checking a prediction.";
      return;
    }
    var actual = prefixView().position;
    var raw = predictionInput && predictionInput.value ? predictionInput.value.trim() : "";
    if (!raw) {
      if (predictionNote) predictionNote.textContent = "Type a number first — then press Check.";
      return;
    }
    // Safe whole-number validation: no truncation, no precision loss, no
    // scientific notation. Anything that is not a plain whole number is
    // rejected with a friendly message instead of being guessed at.
    if (!/^[+-]?\d+$/.test(raw)) {
      if (predictionNote) predictionNote.textContent = "Whole numbers only — the subset doesn't do decimals. Enter something like 12.";
      return;
    }
    var predicted = Number(raw);
    if (!Number.isSafeInteger(predicted)) {
      if (predictionNote) predictionNote.textContent = "That number is too big to check honestly — enter a whole number you can trust.";
      return;
    }
    if (predicted === actual) {
      if (predictionNote) predictionNote.textContent = "What a match — you predicted " + predicted + " and the program ended at " + actual + ".";
    } else {
      if (predictionNote) predictionNote.textContent = "You predicted " + predicted + " — the program ended at " + actual + ". Compare your code — prediction is a sketch, not a grade.";
    }
  }

  function run(mode) {
    if (state.running) return;
    var source = code ? code.value : "";
    var generation = ++state.generation;
    state.running = true;
    setBusy(runBtn, true);
    setBusy(stepBtn, true);
    if (checkBtn) checkBtn.disabled = true;
    clearBanner();
    setBanner("warn", "Running…");

    fetch("/api/labs/python/" + encodeURIComponent(skillId) + "/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source: source }),
      credentials: "same-origin",
    })
      .then(function (resp) {
        if (!resp.ok) {
          return resp.json().catch(function () { return {}; }).then(function (body) {
            throw new Error((body && body.detail) || ("request failed (" + resp.status + ")"));
          });
        }
        return resp.json();
      })
      .then(function (payload) {
        if (generation !== state.generation) return; // superseded by an edit or reset
        state.running = false;
        state.result = payload;
        var total = payload && payload.steps ? payload.steps.length : 0;
        if (mode === "full") {
          state.revealed = total;
        } else {
          // Step mode: start at the beginning, reveal one event at a time.
          state.revealed = total > 0 ? 1 : 0;
        }
        // Clear the busy state; success never steals focus from the user,
        // who may have moved on to another element mid-run.
        setBusy(runBtn, false);
        setBusy(stepBtn, false);
        if (!payload.ok) {
          var err = payload.error || {};
          var lineNote = err.line != null ? " (line " + err.line + ")" : "";
          setBanner("bad", "The program did not complete — " + (err.message || "unknown error") + lineNote + ". Nothing was printed beyond the error.");
        } else {
          setBanner(
            "ok",
            mode === "step"
              ? "Step mode — press Step to reveal the trace one event at a time."
              : "Done — every step below is from the actual trace."
          );
        }
        renderAll();
      })
      .catch(function (err) {
        if (generation !== state.generation) return; // superseded
        state.running = false;
        setBusy(runBtn, false);
        setBusy(stepBtn, false);
        setBanner("bad", "Could not run the program: " + err.message);
        state.result = null;
        state.revealed = 0;
        renderAll();
      });
  }

  function step() {
    if (state.running) return;
    if (!state.result) {
      // Nothing run yet: start the program and reveal the first event.
      run("step");
      return;
    }
    var total = totalSteps();
    if (state.revealed >= total) {
      // Replay a finished run from the beginning.
      state.revealed = total > 0 ? 1 : 0;
      renderAll();
      return;
    }
    state.revealed += 1;
    renderAll();
  }

  if (runBtn) runBtn.addEventListener("click", function () { run("full"); });
  if (stepBtn) stepBtn.addEventListener("click", step);
  if (resetBtn) resetBtn.addEventListener("click", renderReset);
  if (checkBtn) checkBtn.addEventListener("click", checkPrediction);

  // Edits invalidate any in-flight run and clear the rendered program —
  // the page never shows a stale result for different code.
  if (code) code.addEventListener("input", function () { clearResults(); });

  // load the default state with the starter program
  renderReset();

  // re-render on resize so the SVG scales its label cadence
  window.addEventListener("resize", function () {
    if (!isReducedMotion()) renderVisual();
  });
}());
