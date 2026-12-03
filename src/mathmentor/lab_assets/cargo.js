// Cargo rows visualization: groups of items, built up by repeated addition.
// Driven entirely by the actual trace from the run payload — nothing here is
// a canned result.
//
// Honesty rules this render upholds:
//   * The drawn rows are exactly the move events the program executed (no
//     fabricated rows); every row carries its exact delta and its running
//     total.
//   * Dots/ticks are BOUNDED: at most 18 dots per row (a rounded aggregate
//     badge shows the exact count when more exist), at most 30 rows drawn
//     (the rest are aggregated into one exact summary line). The numeric
//     answers, the per-row labels and the repeated-addition expression are
//     never rounded away.
//   * The "N rows × D" multiplication line appears ONLY when the rows are
//     genuinely equal (same delta, positive, more than one row). Unequal and
//     negative rows show the repeated-addition line only — that is what
//     repeated addition means.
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

  // Per-row dot cap and row cap keep the SVG bounded no matter how large the
  // program is; numeric labels stay exact.
  var MAX_DOTS_PER_ROW = 18;
  var MAX_ROWS_DRAWN = 30;

  function dotRowJustified(moves) {
    // Equal-row multiplication is justified only when the rows are genuinely
    // equal: one non-negative delta, more than one row.
    if (moves.length < 2) return false;
    var first = moves[0].move_delta;
    if (!Number.isFinite(first) || first <= 0) return false;
    for (var i = 1; i < moves.length; i++) {
      if (moves[i].move_delta !== first) return false;
    }
    return true;
  }

  function cargoRender(result, revealed, el) {
    if (!el) return;
    if (!result || !result.ok) {
      el.innerHTML =
        '<p class="empty-state">' +
        (result && !result.ok
          ? "Rows stop when the program stops — press Step or fix the program."
          : "The rows draw themselves here once you press Run or Step.") +
        "</p>";
      return;
    }
    var steps = result.steps || [];
    var revealedSteps = steps.slice(0, Math.max(0, revealed));
    var moves = revealedSteps.filter(function (s) { return s.kind === "move"; });

    if (!moves.length) {
      el.innerHTML =
        '<p class="empty-state">No rows yet. Press Run, or Step through the trace.</p>';
      return;
    }

    var rowHeight = 38, padL = 70, padTop = 26, dotR = 8, dotGap = dotR * 2 + 6;
    var width = 1000;
    var rowsToDraw = Math.min(moves.length, MAX_ROWS_DRAWN);
    var summaryLines = 3; // +1 for the aggregated row-summary line when present
    var height = padTop + rowsToDraw * rowHeight + 54 + (summaryLines - 2) * 22;

    var total = 0;
    moves.forEach(function (m) { total += m.move_delta; });

    var parts = [];
    parts.push('<svg viewBox="0 0 ' + width + ' ' + height + '" role="img" aria-label="Cargo rows: ' + esc(String(moves.length)) + ' row(s) — total ' + esc(String(total)) + '">');
    parts.push('<style>.dot{fill:#2f9e6d;stroke:#fff;stroke-width:1.5}.glabel{font-size:14px;fill:#5b6b7f;font-weight:600}.total{font-size:20px;font-weight:700;fill:#1a7f3c}.sum{font-size:14px;fill:#5b6b7f}.badge{fill:#e6f4ec;stroke:#bfe6cd;stroke-width:1;rx:9}.badge-text{font-size:13px;font-weight:700;fill:#1a7f3c}.warn-row{font-size:13px;fill:#b45309}</style>');

    for (var idx = 0; idx < rowsToDraw; idx++) {
      var m = moves[idx];
      var y = padTop + idx * rowHeight + rowHeight / 2;
      var count = m.move_delta;
      var positive = count > 0;
      var absCount = Math.abs(count);
      parts.push('<text x="8" y="' + (y + 5) + '" class="glabel">row ' + (idx + 1) + '</text>');

      var x = padL + 40;
      var running = 0;
      for (var r = 0; r <= idx; r++) running += moves[r].move_delta;
      if (positive) {
        var drawn = Math.min(absCount, MAX_DOTS_PER_ROW);
        for (var d = 0; d < drawn; d++) {
          parts.push('<circle cx="' + x + '" cy="' + y + '" r="' + dotR + '" class="dot"/>');
          x += dotGap;
        }
        if (absCount > MAX_DOTS_PER_ROW) {
          parts.push('<rect x="' + (x + 6) + '" y="' + (y - 12) + '" rx="9" width="118" height="24" class="badge"/>');
          parts.push('<text x="' + (x + 65) + '" y="' + (y + 5) + '" text-anchor="middle" class="badge-text">× ' + esc(String(absCount)) + '</text>');
          x = x + 6 + 118 + 12;
        }
        parts.push('<text x="' + (x + 14) + '" y="' + (y + 5) + '" class="sum">× ' + esc(String(count)) + ' = ' + esc(String(running)) + '</text>');
      } else if (count < 0) {
        // A negative row can't be drawn honestly — report it, don't invent dots.
        parts.push('<text x="' + x + '" y="' + (y + 5) + '" class="warn-row">' + esc(signed(count)) + ' (remove rows)</text>');
        parts.push('<text x="' + (x + 130) + '" y="' + (y + 5) + '" class="sum">' + esc(signed(count)) + ' = ' + esc(String(running)) + '</text>');
      } else {
        // Zero-delta row: no dots drawn, no multiplication — the honest form.
        parts.push('<text x="' + (padL + 40) + '" y="' + (y + 5) + '" class="sum">0 = ' + esc(String(running)) + '</text>');
      }
    }

    // Aggregate summary line for rows beyond the drawn cap.
    var summaryY = padTop + rowsToDraw * rowHeight + 12;
    var moreRows = moves.length - rowsToDraw;
    if (moreRows > 0) {
      var moreSum = 0;
      for (var k = rowsToDraw; k < moves.length; k++) moreSum += moves[k].move_delta;
      parts.push('<text x="8" y="' + (summaryY + 18) + '" class="sum">+ ' + esc(String(moreRows)) + ' more row(s) — their combined delta is ' + esc(signed(moreSum)) + '</text>');
      summaryY += 22;
    }

    // Repeated addition — exact, always shown. Wrapped onto as many lines as
    // it needs so no term is lost to a single overflowing line.
    var sumTerms = moves.map(function (m) { return String(m.move_delta); });
    var sumLine = "repeated addition: " + sumTerms.join(" + ") + " = " + total;
    var y = summaryY + 6;
    // Wrap the line greedily at ~96 characters so it never overflows.
    var tokens = sumLine.split(" ");
    var lines = [[]];
    var cur = "";
    tokens.forEach(function (tok) {
      var candidate = cur ? cur + " " + tok : tok;
      if (candidate.length <= 96) {
        cur = candidate;
      } else {
        lines[lines.length - 1].push(cur);
        lines.push([tok]);
        cur = tok;
      }
    });
    if (cur) lines[lines.length - 1].push(cur);
    lines.forEach(function (line) {
      parts.push('<text x="' + (padL + 40) + '" y="' + (y + 18) + '" class="sum">' + esc(line.join(" ")) + '</text>');
      y += 20;
    });

    // Multiplication line — only when the rows are genuinely equal.
    if (dotRowJustified(moves)) {
      var first = moves[0].move_delta;
      var eqLine = moves.length + " groups × " + first + " = " + total;
      parts.push('<text x="' + (padL + 40) + '" y="' + (y + 14) + '" class="total">' + esc(eqLine) + '</text>');
    } else if (moves.length > 1) {
      parts.push('<text x="' + (padL + 40) + '" y="' + (y + 14) + '" class="sum">rows are not equal in size — showing repeated addition only</text>');
    }

    parts.push('</svg>');
    el.innerHTML = parts.join("");
  }

  window.LabsVisuals.cargo = cargoRender;
}());
