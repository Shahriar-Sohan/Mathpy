// Rover visualization: a number line the rover travels, step by step.
// Driven entirely by the actual trace from the run payload — nothing here
// is a canned result.
//
// Honesty rules this render upholds:
//   * The number line spans every position the rover reached (and the origin),
//     including negative positions and earlier high-water marks — a rover that
//     goes 0 -> 6 -> 2 -> -1 is fully drawn, never clipped to [0, 5].
//   * Tick marks are bounded: at most ~22 ticks, chosen from a nice interval
//     (1, 2, 5, 10 ...), so positions of thousands stay legible.
//   * Every drawn mark carries an exact numeric label — no rounding, no
//     scaling tricks that hide the true value.
(function () {
  "use strict";

  window.LabsVisuals = window.LabsVisuals || {};

  function esc(v) {
    return String(v)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function signed(value) {
    var n = Number(value);
    if (!Number.isFinite(n)) return String(value);
    return n > 0 ? "+" + n : String(n);
  }

  function tickIntervalFor(lo, hi) {
    var range = hi - lo;
    if (range <= 0) return 1;
    var target = range / 20; // aim for ~20 ticks
    var candidates = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000];
    for (var i = 0; i < candidates.length; i++) {
      if (candidates[i] >= target) return candidates[i];
    }
    return Math.ceil(target / 1000) * 1000;
  }

  function tickValuesFor(lo, hi) {
    var interval = tickIntervalFor(lo, hi);
    var start = Math.ceil(lo / interval) * interval;
    var ticks = [];
    for (var t = start; t <= hi; t += interval) ticks.push(t);
    return ticks;
  }

  function roverRender(result, revealed, el) {
    if (!el) return;
    if (!result || !result.ok) {
      el.innerHTML =
        '<p class="empty-state">' +
        (result && !result.ok
          ? "The rover stopped at an earlier step — grow the trail with Step, or fix the program."
          : "The trail draws itself here once you press Run or Step.") +
        "</p>";
      return;
    }
    var steps = result.steps || [];
    var revealedSteps = steps.slice(0, Math.max(0, revealed));
    var moves = revealedSteps.filter(function (s) { return s.kind === "move"; });
    var finalPos = moves.length ? moves[moves.length - 1].position : 0;

    // The range must cover the origin and every position reached — never just
    // the final one. Earlier high-water marks are as load-bearing as the end.
    var allPos = [0];
    moves.forEach(function (m) { allPos.push(m.position); });
    var minPos = Math.min.apply(null, allPos);
    var maxPos = Math.max.apply(null, allPos);
    var padding = Math.max(2, Math.round((maxPos - minPos) * 0.08));
    var lo = Math.floor(minPos - padding);
    var hi = Math.ceil(maxPos + padding);
    if (lo === hi) hi = lo + 5;

    var tickValues = tickValuesFor(lo, hi);
    var tickLo = Math.min.apply(null, [lo].concat(tickValues));
    var tickHi = Math.max.apply(null, [hi].concat(tickValues));

    // geometry
    var padL = 46, padR = 30, width = 1000, lineY = 96;
    var span = width - padL - padR;
    function x(pos) { return padL + ((pos - tickLo) / (tickHi - tickLo)) * span; }

    var tickMarks = [];
    tickValues.forEach(function (t) {
      var tx = x(t);
      tickMarks.push(
        '<line x1="' + tx + '" y1="' + lineY + '" x2="' + tx + '" y2="' + (lineY + 8) + '" stroke="#9aa7b4" stroke-width="1.5"/>' +
        '<text x="' + tx + '" y="' + (lineY + 26) + '" font-size="14" fill="#5b6b7f" text-anchor="middle">' + esc(String(t)) + '</text>'
      );
    });

    // The trail: one segment per move, always from the position the rover
    // actually was to the position it reached — including negative moves.
    var segments = [];
    var lastPos = 0;
    moves.forEach(function (m) {
      var fromX = x(lastPos);
      var toX = x(m.position);
      segments.push(
        '<line x1="' + fromX + '" y1="' + lineY + '" x2="' + toX + '" y2="' + lineY + '" stroke="#1b7f9b" stroke-width="6" stroke-linecap="round" opacity="0.85"/>'
      );
      segments.push(
        '<circle cx="' + toX + '" cy="' + lineY + '" r="7" fill="#1b7f9b" stroke="#fff" stroke-width="2.5"/>'
      );
      segments.push(
        '<text x="' + toX + '" y="' + (lineY - 30) + '" font-size="14" font-weight="700" fill="#0d5c73" text-anchor="middle">' + esc(signed(m.move_delta)) + '</text>'
      );
      lastPos = m.position;
    });

    var roverX = x(finalPos);
    var rover =
      '<g transform="translate(' + roverX + ', ' + (lineY - 16) + ')">' +
      '<circle r="12" fill="#1b7f9b" stroke="#fff" stroke-width="3"/>' +
      '<circle r="4" fill="#fff"/>' +
      '</g>';

    var iterations = [];
    revealedSteps.filter(function (s) { return s.kind === "loop"; }).forEach(function (s) {
      iterations.push(s.iteration);
    });

    var label = iterations.length
      ? "Rover trail: i = " + iterations.join(",") + " — ended at position " + finalPos + " after " + (result.final ? result.final.iterations : iterations.length) + " iterations"
      : "Rover trail — no loop iterations so far; ended at position " + finalPos;

    el.innerHTML =
      '<svg viewBox="0 0 ' + width + ' 150" role="img" aria-label="' + esc(label) + '">' +
      '<line x1="' + padL + '" y1="' + lineY + '" x2="' + (width - padR) + '" y2="' + lineY + '" stroke="#d9e0ea" stroke-width="2.5"/>' +
      tickMarks.join("") +
      segments.join("") +
      rover +
      '<text x="' + roverX + '" y="' + (lineY + 44) + '" font-size="12" fill="#5b6b7f" text-anchor="middle">rover</text>' +
      '</svg>';
  }

  window.LabsVisuals.rover = roverRender;
}());
